"""Vista cenital de la pista y límites de la zona de entrega de cada calle.

Por reglamento, la línea central de la zona está a 20 m del inicio y a 10 m del final. Esa
proporción identifica las marcas y el sentido de carrera sin suponer su color ni la posta.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations

import cv2
import numpy as np
from scipy.ndimage import median_filter, percentile_filter
from scipy.signal import find_peaks

from relevos.camara import GiroCamara, estimar_giro, fotogramas_clave, leer_fotogramas
from relevos.geometria import ANCHO_CALLE, FormaPista
from relevos.lineas import PuntosLinea, detectar_puntos
from relevos.pista import (
    RESIDUO_MAXIMO,
    ErrorPista,
    Observacion,
    PistaMedida,
    ajustar_con_marcas,
    ajustar_pista,
    errores_de_zona,
    separacion_de_medida,
)
from relevos.video import InfoVideo

ANCHO_FOTOS = 1920
SEPARACION_FOTOS = 1 / 6
# Resolución de la vista cenital, en metros por píxel, y tramo que cubre.
DETALLE = 0.03
ALCANCE = 45.0
# Las marcas no se miran junto a las líneas de calle, que son del mismo color.
MARGEN_CALLE = 0.18
CONTRASTE_MINIMO = 3.2
# Fuerza típica de las marcas de una zona real: por debajo son manchas que casan por azar.
FUERZA_ZONA = 5.0
MARCAS_POR_CALLE = 8
# En las partes borrosas casi todo destaca un poco: se compara con los metros de alrededor.
ALREDEDOR, VECES_ALREDEDOR = 6.0, 2.5
ANCHO_MARCA = 0.35
FOTOS_POR_MARCA = 3
VUELTAS = 4
CALLES_DE_MAS = 2
# Cada cuántos píxeles se mira la vista cenital para saber qué parte sale en un fotograma.
SALTO_REJILLA = 20
# Mayor que cualquier color: marca lo que un fotograma no ve.
SIN_VER = 256
# Cuánto puede cambiar el color del suelo (a y b de Lab) entre una calle y otra de la pista, y
# metros a cada lado de la marca en los que se mira.
CAMBIO_DE_SUELO = 3.0
TRAMO_DE_SUELO = 1.5
# La sombra y la bruma apagan el color sin cambiar el tono: hasta qué parte puede quedar.
COLOR_APAGADO = 0.6

A_CENTRO, A_FIN = 20.0, 10.0
CALLES_MINIMAS = 3
# Metros que puede fallar la zona para dar la medida por buena.
ERROR_ADMISIBLE = 0.3
# Si al imponer las marcas las líneas de calle encajan bastante peor, no eran las de la zona.
EMPEORA_MAXIMO, RESIDUO_TOLERADO = 1.8, 0.06
ESCALAS = np.arange(0.75, 1.36, 0.025)
# Lo que puede apartarse una marca de su sitio antes y después de afinar la hipótesis.
HOLGURA, HOLGURA_FINAL = 1.0, 0.6
ESCALON_MAXIMO = 9.0
# Lo que cuenta el giro del móvil al decidir el sentido, en marcas nítidas.
VENTAJA_GIRO = 1.5
GIRO_MINIMO = np.radians(20)
ACIERTOS_MINIMOS = 6


@dataclass(frozen=True)
class Marca:
    """Raya pintada de lado a lado de una calle."""

    calle: int
    """La calle k va de v = k · 1,22 a v = (k + 1) · 1,22."""
    u: float
    fuerza: float = 20.0
    """Cuánto destaca sobre la pista; la pintura gastada ronda 4 y la buena pasa de 10."""


@dataclass(frozen=True)
class Zona:
    """Límites de la zona de una calle, en u; None en los que no se ven."""

    calle: int
    inicio: float | None
    centro: float | None
    fin: float | None


def reconocer_zonas(marcas: list[Marca], forma: FormaPista, sentido: int = 0) -> list[Zona]:
    """Busca el reparto de marcas que cumple 20 + 10 m en más calles.

    `sentido` es hacia dónde parece que se corre (1 o -1 en u, 0 si no se sabe). Solo decide
    cuando las marcas encajan igual en los dos sentidos.

    Admite que las distancias medidas fallen todas en una misma proporción. Devuelve una
    lista vacía si no hay un reparto claro.
    """
    if len(marcas) < ACIERTOS_MINIMOS or len({m.calle for m in marcas}) < CALLES_MINIMAS:
        return []
    calles = np.array([m.calle for m in marcas], float)
    s = np.array([forma.longitud(0.0, m.u, separacion_de_medida(forma, m.calle)) for m in marcas])

    sin_giro = sentido == 0
    # Las marcas nítidas pesan más, sin que una sola decida.
    peso = np.clip([m.fuerza / 10 for m in marcas], 0.3, 1.0)
    mejor = {1: None, -1: None}
    puntos = {1: -np.inf, -1: -np.inf}
    for i in range(len(marcas)):
        for j in range(len(marcas)):
            salto = calles[j] - calles[i]
            if not 1 <= salto <= 3 or abs(s[j] - s[i]) > ESCALON_MAXIMO * salto:
                continue
            escalon = (s[j] - s[i]) / salto
            centros = s[i] + escalon * (calles - calles[i])
            for lado in (1, -1):
                relativo = (s - centros) * lado
                for escala in ESCALAS:
                    papel, resto = _papeles(relativo, escala)
                    nota = _nota(calles, papel, resto, peso)
                    if nota > puntos[lado]:
                        mejor[lado], puntos[lado] = (escala, centros), nota
    if max(puntos.values()) == -np.inf:
        return []
    dudoso = abs(puntos[1] - puntos[-1]) < VENTAJA_GIRO
    if not dudoso or sentido == 0:
        sentido = max(puntos, key=puntos.get)
    escala, centros = mejor[sentido]
    papel, resto = _papeles((s - centros) * sentido, escala)
    for _ in range(3):
        dentro = _unicas(calles, papel, resto, HOLGURA)
        if dentro.sum() < ACIERTOS_MINIMOS:
            return []
        # Escalonado suave entre calles: posición, paso, curvatura y escala.
        k = calles - calles.mean()
        base = np.column_stack([np.ones(len(k)), k, k**2, _SITIOS[papel] * sentido])
        datos, objetivo = base[dentro], s[dentro]
        previo = np.array([[0, 0, 3.0, 0], [0, 0, 0, 2.0]])
        coef = np.linalg.lstsq(
            np.vstack([datos, previo]), np.append(objetivo, [0.0, 2.0 * escala]), rcond=None
        )[0]
        escala = float(np.clip(coef[3], ESCALAS[0], ESCALAS[-1]))
        centros = base[:, :3] @ coef[:3]
        papel, resto = _papeles((s - centros) * sentido, escala)
    dentro = _unicas(calles, papel, resto, HOLGURA_FINAL)

    completas = 0
    zonas = []
    for calle in sorted({m.calle for m in marcas}):
        limites = [None, None, None]
        for n in np.nonzero(dentro & (calles == calle))[0]:
            limites[papel[n]] = marcas[n].u
        vistos = sum(u is not None for u in limites)
        completas += vistos >= 2
        if vistos:
            zonas.append(Zona(calle, *limites))
    if completas < CALLES_MINIMAS or dentro.sum() < ACIERTOS_MINIMOS:
        return []
    if np.median([marcas[n].fuerza for n in np.nonzero(dentro)[0]]) < FUERZA_ZONA:
        return []
    if dudoso and sin_giro:
        raise ErrorPista(
            "No se sabe hacia dónde se corre: las marcas de la zona valen para los dos sentidos y "
            "el móvil apenas gira."
        )
    return zonas


# Inicio, línea central y fin, respecto a la línea central.
_SITIOS = np.array([-A_CENTRO, 0.0, A_FIN])


def _papeles(relativo, escala):
    """Límite de zona más cercano a cada marca y a qué distancia le queda."""
    distancia = abs(relativo[:, None] - _SITIOS * escala)
    papel = np.argmin(distancia, axis=1)
    return papel, distancia[np.arange(len(papel)), papel]


def _unicas(calles, papel, resto, holgura) -> np.ndarray:
    """Como mucho una marca por calle y límite: la más cercana a su sitio."""
    elegidas = np.zeros(len(calles), bool)
    vistos = set()
    for n in np.argsort(resto):
        clave = (calles[n], papel[n])
        if resto[n] < holgura and clave not in vistos:
            vistos.add(clave)
            elegidas[n] = True
    return elegidas


def _nota(calles, papel, resto, peso) -> float:
    """Más alta cuantas más marcas encajan y más cerca quedan de su sitio."""
    dentro = resto < HOLGURA
    if dentro.sum() < ACIERTOS_MINIMOS - 1:
        return -np.inf
    dentro = _unicas(calles, papel, resto, HOLGURA)
    return float(np.sum(peso[dentro] * (1 - 0.5 * (resto[dentro] / HOLGURA) ** 2)))


@dataclass
class Fotos:
    """Fotogramas reducidos que se usan varias veces."""

    imagenes: dict[int, np.ndarray]
    escala: float


@dataclass
class Ortofoto:
    """La pista vista desde arriba: columnas en u y filas en v."""

    imagen: np.ndarray
    vista: np.ndarray
    """Píxeles que aparecen en algún fotograma."""
    u0: float
    v0: float
    calles: int
    distinguidas: int
    """Calles con las líneas claras; las demás pueden caer fuera de la pista."""

    def columnas(self, u: float) -> int:
        return int(round((u - self.u0) / DETALLE))

    def franja(self, calle: int) -> slice:
        """Filas de una calle, sin los bordes."""
        v = calle * ANCHO_CALLE - self.v0
        return slice(
            int((v + MARGEN_CALLE) / DETALLE), int((v + ANCHO_CALLE - MARGEN_CALLE) / DETALLE)
        )

    def se_ve(self, calle: int, u: float) -> bool:
        columna = self.columnas(u)
        if not 0 <= columna < self.vista.shape[1]:
            return False
        return bool(self.vista[self.franja(calle), columna].mean() > 0.9)


@dataclass
class Toma:
    """Lo que se saca de un vídeo antes de medir la pista."""

    info: InfoVideo
    giro: GiroCamara
    fotos: Fotos
    puntos: dict[int, PuntosLinea]
    tamano: tuple[int, int]


@dataclass(frozen=True)
class PlanoUsado:
    """Pista conocida con la que se ha medido un vídeo."""

    alias: str
    posta: int
    numeros: dict[int, int] | None
    """Número de cada calle, contado desde dentro; None si no es seguro."""


@dataclass
class Medida:
    """Pista medida en un vídeo, con la zona de entrega de cada calle."""

    pista: PistaMedida
    zonas: list[Zona]
    sentido: int
    """1 si se corre hacia u positivo, -1 si se corre hacia u negativo."""
    errores: dict[int, float]
    """Mayor fallo de los 20, 10 y 30 m en cada calle al apartarla del ajuste.

    Solo están las calles con dos límites a la vista. Mide si cada una coincide con las demás:
    no detecta un fallo común a todas. Con plano es lo que se apartan sus marcas nítidas de su
    sitio, situando el plano con las demás calles, y basta con una marca.
    """
    ortofoto: Ortofoto
    avisos: list[str] = field(default_factory=list)
    plano: PlanoUsado | None = None

    @property
    def zonas_fiables(self) -> list[Zona]:
        """Zonas que cumplen el control; las que no se pueden comprobar, solo si cumplen todas.

        Con plano, las que no se pueden comprobar valen siempre: su sitio lo fija el plano.
        """
        cumplen = {calle: error <= ERROR_ADMISIBLE for calle, error in self.errores.items()}
        sin_comprobar = bool(cumplen) and (self.plano is not None or all(cumplen.values()))
        return [z for z in self.zonas if cumplen.get(z.calle, sin_comprobar)]

    @property
    def fiable(self) -> bool:
        return bool(self.zonas_fiables)


def cargar_fotos(info: InfoVideo, indices: Iterable[int]) -> Fotos:
    escala = min(1.0, ANCHO_FOTOS / info.ancho)
    imagenes = {}
    for i, imagen in leer_fotogramas(info, np.array(list(indices))):
        if escala < 1:
            imagen = cv2.resize(imagen, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        imagenes[i] = imagen
    return Fotos(imagenes, escala)


def _recortar(fotos: Fotos, pista: PistaMedida, fotograma: int, xyz: np.ndarray):
    """Imagen de una rejilla de puntos vista en un fotograma, y cuáles caen dentro."""
    imagen = fotos.imagenes[fotograma]
    camara = pista.camaras[fotograma].a_escala(fotos.escala)
    mapa = camara.proyectar(xyz)
    alto, ancho = imagen.shape[:2]
    with np.errstate(invalid="ignore"):
        dentro = (mapa > 1).all(-1) & (mapa[..., 0] < ancho - 2) & (mapa[..., 1] < alto - 2)
    mapa = np.where(dentro[..., None], mapa, -10).astype(np.float32)
    return cv2.remap(imagen, mapa, None, cv2.INTER_LINEAR), dentro


def _rejilla(us, vs) -> np.ndarray:
    return np.stack(np.meshgrid(us, vs), axis=-1)


def _columnas_a_la_vista(fotos: Fotos, pista: PistaMedida, fotograma: int, xyz) -> slice:
    """Columnas de la rejilla que pueden salir en un fotograma, con algo de margen."""
    alto, ancho = xyz.shape[:2]
    filas = np.append(np.arange(0, alto - 1, SALTO_REJILLA // 2), alto - 1)
    columnas = np.append(np.arange(0, ancho - 1, SALTO_REJILLA), ancho - 1)
    tamano = np.array(fotos.imagenes[fotograma].shape[1::-1])
    camara = pista.camaras[fotograma].a_escala(fotos.escala)
    mapa = camara.proyectar(xyz[np.ix_(filas, columnas)])
    borde = 0.02 * tamano
    with np.errstate(invalid="ignore"):
        dentro = ((mapa > -borde) & (mapa < tamano + borde)).all(-1).any(axis=0)
    vistas = np.flatnonzero(dentro)
    if not len(vistas):
        return slice(0, 0)
    ultima = min(vistas[-1] + 1, len(columnas) - 1)
    return slice(int(columnas[max(vistas[0] - 1, 0)]), int(columnas[ultima]) + 1)


def crear_ortofoto(
    fotos: Fotos, pista: PistaMedida, calles_de_mas: int = CALLES_DE_MAS
) -> Ortofoto:
    """Mediana de los fotogramas proyectados sobre el suelo: así desaparecen los atletas."""
    us = np.arange(-ALCANCE, ALCANCE, DETALLE)
    # Las líneas más lejanas no siempre se distinguen, pero sus marcas pueden verse.
    calles = pista.calles + calles_de_mas
    vs = np.arange(-ANCHO_CALLE / 2, (calles + 0.5) * ANCHO_CALLE, DETALLE)
    uv = _rejilla(us, vs)
    imagen = np.zeros((*uv.shape[:2], 3), np.uint8)
    vista = np.zeros(uv.shape[:2], bool)
    xyz = pista.forma.a_mundo_con_altura(uv)
    capas = []
    for i in fotos.imagenes:
        if pista.fiable[i]:
            columnas = _columnas_a_la_vista(fotos, pista, i, xyz)
            if columnas.stop > columnas.start:
                foto, dentro = _recortar(fotos, pista, i, xyz[:, columnas])
                capas.append((columnas, foto, dentro))
                vista[:, columnas] |= dentro
    for a in range(0, len(us), 60):
        b = min(a + 60, len(us))
        visto = vista[:, a:b]
        if not visto.any():
            continue
        pila = []
        for columnas, foto, dentro in capas:
            desde, hasta = max(a, columnas.start), min(b, columnas.stop)
            parte = slice(desde - columnas.start, hasta - columnas.start)
            if desde < hasta and dentro[:, parte].any():
                capa = np.full((len(vs), b - a, 3), SIN_VER, np.int16)
                capa[:, desde - a : hasta - a][dentro[:, parte]] = foto[:, parte][dentro[:, parte]]
                pila.append(capa[visto])
        # Al ordenar, lo que no se ve queda al final. Con np.nanmedian se tarda el doble.
        pila = np.sort(np.stack(pila, axis=-1), axis=-1)
        cuantos = (pila < SIN_VER).sum(axis=-1, keepdims=True)
        medias = [np.take_along_axis(pila, k, -1) for k in ((cuantos - 1) // 2, cuantos // 2)]
        imagen[:, a:b][visto] = (sum(medias) // 2)[..., 0]
    return Ortofoto(
        imagen,
        vista,
        float(us[0]),
        float(vs[0]),
        calles=calles,
        distinguidas=pista.calles,
    )


def _perfil(franja: np.ndarray) -> np.ndarray:
    """Cuánto destaca cada columna en casi toda la anchura de la calle."""
    lab = cv2.cvtColor(franja.astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    fondo = median_filter(lab, size=(1, 41, 1), mode="nearest")
    luz, a, b = np.moveaxis(lab - fondo, -1, 0)
    # Una sombra oscurece sin cambiar de color; la pintura aclara o cambia de color.
    contraste = np.where(luz > -4, np.maximum(luz, 0) + np.hypot(a, b), 0)
    contraste = cv2.blur(contraste, (3, 5))
    return np.percentile(contraste, 25, axis=0)


def _tono_del_suelo(orto: Ortofoto, calle: int, u: float) -> np.ndarray | None:
    """Color del suelo de una calle cerca de u: a y b de Lab, sin la luminosidad."""
    desde, hasta = orto.columnas(u - TRAMO_DE_SUELO), orto.columnas(u + TRAMO_DE_SUELO)
    zona = orto.franja(calle), slice(max(desde, 0), max(hasta, 0))
    visto = orto.vista[zona]
    if not visto.any():
        return None
    lab = cv2.cvtColor(orto.imagen[zona].astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    return np.median(lab[visto][:, 1:], axis=0)


def _cambio_de_suelo(suelo: np.ndarray, tono: np.ndarray) -> float:
    """Diferencia entre dos colores si uno puede ser el otro más o menos apagado."""
    parte = suelo @ tono / max(tono @ tono, 1e-6)
    return float(np.linalg.norm(suelo - np.clip(parte, COLOR_APAGADO, 1 / COLOR_APAGADO) * tono))


def _en_la_pista(orto: Ortofoto, marca: Marca) -> bool:
    """Si el suelo de la marca es como el de alguna calle que se distingue bien."""
    if marca.calle < orto.distinguidas:
        return True
    suelo = _tono_del_suelo(orto, marca.calle, marca.u)
    tonos = [_tono_del_suelo(orto, calle, marca.u) for calle in range(orto.distinguidas)]
    cambios = [_cambio_de_suelo(suelo, tono) for tono in tonos if tono is not None]
    return bool(cambios) and min(cambios) < CAMBIO_DE_SUELO


def buscar_marcas(orto: Ortofoto) -> list[Marca]:
    """Rayas que cruzan una calle de lado a lado."""
    marcas = []
    for calle in range(orto.calles):
        filas = orto.franja(calle)
        visto = orto.vista[filas].mean(axis=0) > 0.9
        if visto.sum() < 60:
            continue
        columnas = np.nonzero(visto)[0]
        perfil = _perfil(orto.imagen[filas][:, columnas])
        ruido = np.median(abs(perfil - np.median(perfil)))
        entorno = percentile_filter(perfil, 80, size=int(ALREDEDOR / DETALLE), mode="nearest")
        minimo = np.maximum(entorno * VECES_ALREDEDOR, np.median(perfil) + 6 * ruido)
        minimo = np.maximum(minimo, CONTRASTE_MINIMO)
        picos, datos = find_peaks(
            perfil, height=minimo, distance=int(0.5 / DETALLE), width=(1, ANCHO_MARCA / DETALLE)
        )
        alturas = datos["peak_heights"]
        for n in np.argsort(-alturas)[:MARCAS_POR_CALLE]:
            pico = picos[n]
            limites = datos["left_ips"][n] + datos["right_ips"][n]
            # Pegado al borde de lo visible no se distingue una raya de un corte.
            if columnas[pico] - columnas[0] < 10 or columnas[-1] - columnas[pico] < 10:
                continue
            centro = np.interp(limites / 2, np.arange(len(columnas)), columnas)
            marcas.append(Marca(calle, float(orto.u0 + centro * DETALLE), float(alturas[n])))
    return [m for m in marcas if _en_la_pista(orto, m)]


def localizar_marcas(
    fotos: Fotos, pista: PistaMedida, zonas: list[Zona], margen: float = 0.6
) -> list[Observacion]:
    """Píxel de cada límite de zona en varios fotogramas, lo más separados posible."""
    ancho = next(iter(fotos.imagenes.values())).shape[1]
    desvios = np.arange(-margen - 0.6, margen + 0.6, 0.015)
    alturas = np.linspace(MARGEN_CALLE, ANCHO_CALLE - MARGEN_CALLE, 30)
    observaciones = []
    for zona in zonas:
        medio = (zona.calle + 0.5) * ANCHO_CALLE
        for limite, u in enumerate((zona.inicio, zona.centro, zona.fin)):
            if u is None:
                continue
            candidatas = []
            for i in fotos.imagenes:
                if pista.fiable[i]:
                    camara = pista.camaras[i].a_escala(fotos.escala)
                    candidatas.append((camara.ver(pista.forma, np.array([[u, medio]]))[0, 0], i))
            uv = _rejilla(u + desvios, zona.calle * ANCHO_CALLE + alturas)
            xyz = pista.forma.a_mundo_con_altura(uv)
            usados: set[int] = set()
            for sitio in np.linspace(0.2, 0.8, FOTOS_POR_MARCA) * ancho:
                cerca = sorted(
                    (abs(x - sitio), i) for x, i in candidatas if abs(x - sitio) < 0.15 * ancho
                )
                for _, i in cerca[:3]:
                    if i in usados:
                        continue
                    franja, dentro = _recortar(fotos, pista, i, xyz)
                    if not dentro.all():
                        continue
                    perfil = _perfil(franja)
                    centrales = abs(desvios) <= margen
                    pico = int(np.argmax(np.where(centrales, perfil, 0)))
                    if perfil[pico] < max(CONTRASTE_MINIMO, 4 * np.median(perfil)):
                        continue
                    alrededor = slice(max(pico - 6, 0), pico + 7)
                    peso = np.maximum(perfil[alrededor] - perfil[pico] / 2, 0)
                    hallado = u + np.sum(peso * desvios[alrededor]) / peso.sum()
                    px = pista.camaras[i].ver(pista.forma, np.array([[hallado, medio]]))[0]
                    observaciones.append(Observacion(zona.calle, limite, i, tuple(px)))
                    usados.add(i)
                    break
    return observaciones


def exigir_calles(observaciones: list[Observacion]) -> None:
    """Comprueba que se han localizado marcas suficientes para ajustar y para comprobar."""
    limites: dict[int, set[int]] = {}
    for o in observaciones:
        limites.setdefault(o.calle, set()).add(o.limite)
    if sum(len(v) >= 2 for v in limites.values()) < CALLES_MINIMAS:
        raise ErrorPista(
            "Las marcas de la zona de entrega no se ven con claridad en al menos "
            f"{CALLES_MINIMAS} calles: no se puede medir en metros."
        )


def _exigir_encaje(pista: PistaMedida, inicial: PistaMedida) -> None:
    """Rechaza marcas que obligan a separar la pista de sus líneas de calle.

    Que las calles coincidan entre sí no basta: todas pueden llevar la misma distancia falsa.
    """
    limite = min(RESIDUO_MAXIMO, max(RESIDUO_TOLERADO, EMPEORA_MAXIMO * inicial.residuo_m))
    if pista.residuo_m > limite:
        raise ErrorPista(
            "Las marcas encontradas no encajan con las líneas de calle: no parecen las de la zona "
            "de entrega."
        )


def sentido_del_giro(pista: PistaMedida) -> int:
    """Quien graba sigue a los atletas: si gira a la derecha, corren hacia u positivo."""
    frentes = np.array([c.rotacion[2] for c in pista.camaras])
    rumbos = np.unwrap(np.arctan2(frentes[:, 0], frentes[:, 1]))
    giro = rumbos[-1] - rumbos[0]
    return int(np.sign(giro)) if abs(giro) > GIRO_MINIMO else 0


def decidir_sentido(
    marcas: list[Marca], forma: FormaPista, zonas: list[Zona], giro: int
) -> tuple[int, list[str]]:
    """Sentido de carrera y avisos, tras contrastar las marcas con el giro del móvil.

    Hasta 2018 la zona empezaba a 10 m de la línea central. Si esas marcas siguen pintadas y la
    línea central no se ve, también hay 20 y 10 m, pero al revés.
    """
    sentido = _sentido_de(zonas)
    if giro == 0:
        return sentido, [
            "El móvil apenas gira: el sentido de carrera sale solo de las marcas de la zona."
        ]
    if sentido != giro:
        raise ErrorPista(
            "Las marcas de la zona indican un sentido de carrera y el giro del móvil, el "
            "contrario. Quizá queden marcas de la zona antigua o no se vea la línea central."
        )
    if _sentido_de(reconocer_zonas(marcas, forma, -giro)) != sentido:
        return sentido, [
            "El sentido de carrera se ha deducido del giro del móvil, porque las marcas de la zona "
            "valen para los dos."
        ]
    return sentido, []


def error_de_zona(zona: Zona, forma: FormaPista) -> float | None:
    """Lo que más falla una distancia de 20, 10 o 30 m en una calle; None si no hay dos límites."""
    v = separacion_de_medida(forma, zona.calle)
    vistos = [
        (sitio, u)
        for sitio, u in zip(_SITIOS, (zona.inicio, zona.centro, zona.fin), strict=True)
        if u is not None
    ]
    fallos = [
        abs(abs(forma.longitud(u, w, v)) - (b - a)) for (a, u), (b, w) in combinations(vistos, 2)
    ]
    return float(max(fallos)) if fallos else None


def _separar_dudosas(zonas: list[Zona], forma: FormaPista) -> tuple[list[Zona], list[str]]:
    """Zonas que cumplen las distancias o no se pueden comprobar, y un aviso por cada una que no."""
    buenas, avisos = [], []
    for zona in zonas:
        error = error_de_zona(zona, forma)
        if error is not None and error > ERROR_ADMISIBLE:
            avisos.append(
                f"No se da la zona de la calle {zona.calle + 1}: sus marcas se apartan "
                f"{error:.1f} m de las distancias reglamentarias."
            )
        else:
            buenas.append(zona)
    return buenas, avisos


def _comprobar(pista, inicial, giro, puntos, tamano, observaciones) -> dict[int, float]:
    """Error de cada calle con dos límites a la vista, al repetir el ajuste sin ella.

    Parte de la medida inicial, hecha solo con las líneas, para que no conozca la apartada.
    """
    comprobables = sorted(
        {calle for calle, _, _ in errores_de_zona(pista, giro, tamano, observaciones)}
    )
    errores = {}
    for calle in comprobables:
        ajuste = [o for o in observaciones if o.calle != calle]
        prueba = [o for o in observaciones if o.calle == calle]
        medida = ajustar_con_marcas(inicial, giro, puntos, tamano, ajuste)
        fallos = errores_de_zona(medida, giro, tamano, prueba).values()
        errores[calle] = float(max(abs(f) for f in fallos))
    return errores


def preparar(info: InfoVideo) -> Toma:
    """Giro de la cámara, fotogramas reducidos y puntos de línea, en píxeles del vídeo."""
    giro = estimar_giro(info)
    fotos = cargar_fotos(info, fotogramas_clave(info.timestamps, SEPARACION_FOTOS))
    puntos = {}
    for i, imagen in fotos.imagenes.items():
        p = detectar_puntos(imagen)
        p.px = (p.px + 0.5) / fotos.escala - 0.5
        puntos[i] = p
    return Toma(info, giro, fotos, puntos, (info.ancho, info.alto))


def medir_sin_plano(toma: Toma) -> Medida:
    """Pista en metros y zona de entrega, deducidas de las líneas y las marcas."""
    giro, fotos, puntos, tamano = toma.giro, toma.fotos, toma.puntos, toma.tamano
    pista = inicial = ajustar_pista(giro, puntos, tamano)

    observaciones: list[Observacion] = []
    for vuelta in range(VUELTAS + 1):
        orto = crear_ortofoto(fotos, pista)
        marcas = buscar_marcas(orto)
        giro_movil = sentido_del_giro(pista)
        zonas = reconocer_zonas(marcas, pista.forma, giro_movil)
        if not zonas:
            raise ErrorPista(
                "No se reconocen las marcas de la zona de entrega en al menos "
                f"{CALLES_MINIMAS} calles: sin ellas no se puede medir en metros."
            )
        # La última vuelta solo pone al día la vista y las zonas con la pista definitiva.
        if vuelta == VUELTAS:
            break
        antes = {(o.calle, o.limite) for o in observaciones}
        observaciones = localizar_marcas(fotos, pista, zonas)
        exigir_calles(observaciones)
        if vuelta and {(o.calle, o.limite) for o in observaciones} == antes:
            break
        pista = ajustar_con_marcas(pista, giro, puntos, tamano, observaciones)
    _exigir_encaje(pista, inicial)

    sentido, avisos = decidir_sentido(marcas, pista.forma, zonas, giro_movil)
    zonas, dudosas = _separar_dudosas(zonas, pista.forma)
    return Medida(
        pista=pista,
        zonas=zonas,
        sentido=sentido,
        errores=_comprobar(pista, inicial, giro, puntos, tamano, observaciones),
        ortofoto=orto,
        avisos=avisos + dudosas,
    )


def _sentido_de(zonas: list[Zona]) -> int:
    return int(np.sign(sum(np.sign(b - a) for z in zonas for a, b in _seguidos(z))))


def _seguidos(zona: Zona) -> list[tuple[float, float]]:
    limites = [u for u in (zona.inicio, zona.centro, zona.fin) if u is not None]
    return list(zip(limites[:-1], limites[1:], strict=True))
