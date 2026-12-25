"""Qué posta es y qué número tiene cada calle, según las marcas que se ven.

Con la cámara ya encajada, cada marca tiene una posición en el plano. Falta saber qué marca es: se
prueban todas las postas y cuentas de calles, y gana lo que explica más marcas.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import cv2
import numpy as np

from relevos.conocidas import AMARILLO, BLANCO, PistaConocida
from relevos.encaje import (
    Datos,
    Encaje,
    ajustar,
    como_pista,
    emparejar,
    encajar,
    lineas_vistas,
    residuo_de_lineas,
    reunir,
)
from relevos.geometria import ANCHO_CALLE
from relevos.zona import (
    CALLES_MINIMAS,
    ERROR_ADMISIBLE,
    FUERZA_ZONA,
    Marca,
    Medida,
    Ortofoto,
    PlanoUsado,
    Toma,
    Zona,
    buscar_marcas,
    crear_ortofoto,
)

POSTAS = (1, 2, 3)
# Lo que sube la b de Lab de la raya respecto a los lados, de más sobre una raya blanca.
SUBE_AMARILLO, SUBE_BLANCO = 5.0, 2.0
# Luminosidad de la pintura blanca nueva, para saber cuánto tapa la raya.
LUZ_BLANCA = 95.0
# Una sombra también cambia la b, pero oscurece.
OSCURECE = -4.0
# Metros que puede apartarse una marca de su sitio; antes de afinar la cámara, algo más.
TOLERANCIA, TOLERANCIA_INICIAL = 0.35, 0.6
# Dos marcas casan casi siempre con algún sitio.
MARCAS_MINIMAS = 3
# Metros a cada lado de la cámara en los que se compara la forma de la pista, y los que pueden
# cambiar de curva a recta.
ALCANCE_FORMA, CAMBIO_DE_FORMA = 15.0, 10.0
# Al comprobar se admite algo más que el error admisible, para que una marca apartada cuente como
# fallo de su calle y no como una mancha.
TOLERANCIA_CONTROL = 0.45
# Una marca nítida que no casa, pero a menos de estos metros de un sitio, contradice a su calle.
ALCANCE_CONTRADICE = 1.5
ENCAJES, REFINADAS, VUELTAS = 3, 4, 3
# Metros que puede moverse la zona al afinar, y lo que ya no merece otra vuelta.
ALCANCE_AFINAR, QUIETA = 8.0, 0.05
DUDA_CON_MARCAS = 0.05
# Un punto de acierto en las líneas vale lo que veinte marcas nítidas.
PESO_ACIERTO = 20.0
# Dos soluciones con notas más juntas que esto no se distinguen.
EMPATE = 0.5
# Metros que pueden separarse las zonas de dos soluciones para que sean la misma.
MISMA_ZONA = 0.5
ALCANCE_ZONA = 60.0


@dataclass(frozen=True)
class MarcaVista:
    calle: int
    """Contada desde dentro, la primera es la 1, con la cuenta que se prueba."""
    s: float
    fuerza: float
    color: str | None
    """"amarillo", "blanco" o None si no está claro."""

    @property
    def peso(self) -> float:
        """Las nítidas pesan más, sin que una sola decida."""
        return min(max(self.fuerza / 10, 0.3), 1.0)


@dataclass
class Hipotesis:
    posta: int
    corre: int
    """Calles que se corre la cuenta del encaje."""
    desplazamiento: float
    """Metros de `s` entre lo visto y lo previsto, comunes a todas las marcas."""
    pares: list[tuple[MarcaVista, int]]
    """Cada marca que casa y su límite: inicio (0), centro (1) o fin (2)."""
    sueltas: list[MarcaVista]

    @property
    def peso(self) -> float:
        return sum(marca.peso for marca, _ in self.pares)


def color_de_marca(orto: Ortofoto, marca: Marca) -> str | None:
    """Color de la pintura, comparada con la pista que tiene a los lados."""
    columna, filas = orto.columnas(marca.u), orto.franja(marca.calle)

    def tono(*tramos):
        columnas = np.concatenate([np.arange(a, b) for a, b in tramos])
        columnas = columnas[(columnas >= 0) & (columnas < orto.imagen.shape[1])]
        visto = orto.vista[filas][:, columnas]
        if not visto.any():
            return None
        trozo = orto.imagen[filas][:, columnas].astype(np.float32) / 255
        return np.median(cv2.cvtColor(trozo, cv2.COLOR_BGR2Lab)[visto], axis=0)

    raya = tono((columna - 1, columna + 2))
    lados = tono((columna - 14, columna - 5), (columna + 6, columna + 15))
    if raya is None or lados is None or raya[0] - lados[0] < OSCURECE:
        return None
    # El blanco también acerca la b a 0, y en una pista azul eso ya es subir.
    tapa = np.clip((raya[0] - lados[0]) / max(LUZ_BLANCA - lados[0], 1.0), 0, 1)
    sube = raya[2] - (1 - tapa) * lados[2]
    if sube > SUBE_AMARILLO:
        return AMARILLO
    if sube < SUBE_BLANCO and marca.fuerza > FUERZA_ZONA:
        return BLANCO
    return None


def casar(
    marcas: list[MarcaVista],
    plano: PistaConocida,
    posta: int,
    corre: int,
    tolerancia: float = TOLERANCIA,
    alcance: float | None = None,
) -> Hipotesis:
    """Desplazamiento común con el que más marcas caen en un sitio de esa posta.

    `alcance` limita lo que puede valer. Cada sitio se queda solo con su marca más cercana.
    """
    movidas = [replace(m, calle=m.calle + corre) for m in marcas]
    posibles = [
        (n, m.calle, limite, m.s - plano.marca(m.calle, posta, limite))
        for n, m in enumerate(movidas)
        if 1 <= m.calle <= plano.calles
        for limite in range(3)
        if plano.colores is None or m.color in (None, plano.colores[limite])
    ]
    media = plano.vuelta / 2
    saltos = np.array([(p[3] + media) % plano.vuelta - media for p in posibles])
    mejor, peso_mejor = {}, 0.0
    for salto in saltos:
        if alcance is not None and abs(salto) > alcance:
            continue
        # Restar en círculo: la zona puede quedar a los dos lados del origen de s.
        restos = (saltos - salto + media) % plano.vuelta - media
        elegidas: dict[int, tuple[int, float]] = {}
        ocupados = set()
        for k in np.argsort(abs(restos), kind="stable"):
            n, calle, limite, _ = posibles[k]
            if abs(restos[k]) >= tolerancia:
                break
            if n not in elegidas and (calle, limite) not in ocupados:
                elegidas[n] = (limite, salto + restos[k])
                ocupados.add((calle, limite))
        peso = sum(movidas[n].peso for n in elegidas)
        if peso > peso_mejor + 1e-9:
            mejor, peso_mejor = elegidas, peso
    return Hipotesis(
        posta=posta,
        corre=corre,
        desplazamiento=float(np.median([s for _, s in mejor.values()])) if mejor else 0.0,
        pares=[(movidas[n], mejor[n][0]) for n in sorted(mejor)],
        sueltas=[m for n, m in enumerate(movidas) if n not in mejor],
    )


def _misma_forma(plano: PistaConocida, s: float, otra: float) -> bool:
    """Si alrededor de los dos sitios la pista es curva y recta en los mismos tramos."""
    alrededor = np.arange(-ALCANCE_FORMA, ALCANCE_FORMA, 0.5)
    distintos = plano.en_curva(s + alrededor) != plano.en_curva(otra + alrededor)
    return bool(distintos.sum() * 0.5 <= CAMBIO_DE_FORMA)


def ordenar_hipotesis(
    marcas: list[MarcaVista],
    plano: PistaConocida,
    lineas: tuple[int, int],
    s: float | None = None,
) -> list[Hipotesis]:
    """Postas y cuentas de calles que explican las marcas, de la que explica más a la que menos.

    `lineas` son la primera y la última que se ven, con la cuenta del encaje: todas tienen que caber
    en el plano. No cuentan las marcas de calles sin línea a los dos lados. Si dos
    explican lo mismo, va antes la que no lleva la cámara de una curva a una recta, y luego la que
    menos cambia la cuenta. `s` es dónde la deja el encaje, que en plena curva puede fallar por
    decenas de metros.
    """
    desde, hasta = lineas
    dentro = [m for m in marcas if desde < m.calle <= hasta]
    hipotesis = [
        casar(dentro, plano, posta, corre, TOLERANCIA_INICIAL)
        for corre in range(-desde, plano.calles - hasta + 1)
        for posta in POSTAS
    ]
    hipotesis = [h for h in hipotesis if len(h.pares) >= MARCAS_MINIMAS]

    def orden(h: Hipotesis):
        cambia = s is not None and not _misma_forma(plano, s, s - h.desplazamiento)
        return -round(h.peso, 6), cambia, abs(h.corre)

    return sorted(hipotesis, key=orden)


def _apartadas(hipotesis: Hipotesis, plano: PistaConocida) -> list[tuple[MarcaVista, float]]:
    """Cada marca que casa y los metros de `s` que se aparta de su sitio."""
    media = plano.vuelta / 2
    return [
        (m, (m.s - plano.marca(m.calle, hipotesis.posta, n) + media) % plano.vuelta - media)
        for m, n in hipotesis.pares
    ]


def acuerdo(hipotesis: Hipotesis, plano: PistaConocida) -> float:
    """Peso de las marcas que casan; una en el límite de la tolerancia cuenta la mitad."""
    return sum(
        m.peso * (1 - 0.5 * min(abs(r - hipotesis.desplazamiento) / TOLERANCIA_CONTROL, 1) ** 2)
        for m, r in _apartadas(hipotesis, plano)
    )


def errores_por_calle(hipotesis: Hipotesis, plano: PistaConocida) -> dict[int, float]:
    """Lo que más se apartan de su sitio las marcas nítidas de cada calle, situada con las demás.

    En metros por la propia calle. Si ninguna nítida casa pero hay una cerca de su sitio, cuenta lo
    que se aparta esa. Faltan las calles sin marcas nítidas y la que esté sola.
    """
    apartadas = _apartadas(hipotesis, plano)
    errores = {}
    for calle in sorted({m.calle for m, _ in apartadas if m.fuerza > FUERZA_ZONA}):
        otras = [r for m, r in apartadas if m.calle != calle]
        if not otras:
            continue
        comun = np.median(otras)
        errores[calle] = max(
            abs(r - comun) * plano.metros_por_s(calle, m.s)
            for m, r in apartadas
            if m.calle == calle and m.fuerza > FUERZA_ZONA
        )
    for calle in {m.calle for m in hipotesis.sueltas if m.fuerza > FUERZA_ZONA} - set(errores):
        otras = [r for m, r in apartadas if m.calle != calle]
        if not otras or not 1 <= calle <= plano.calles:
            continue
        lejos = [
            _lo_que_se_aparta(m, plano, hipotesis.posta, np.median(otras))
            for m in hipotesis.sueltas
            if m.calle == calle and m.fuerza > FUERZA_ZONA
        ]
        if min(lejos) < ALCANCE_CONTRADICE:
            errores[calle] = min(lejos)
    return {calle: float(error) for calle, error in errores.items()}


def _lo_que_se_aparta(marca: MarcaVista, plano: PistaConocida, posta: int, comun: float) -> float:
    """Metros hasta el sitio más cercano de su calle que puede ser de su color."""
    media = plano.vuelta / 2
    restos = [
        (marca.s - plano.marca(marca.calle, posta, n) - comun + media) % plano.vuelta - media
        for n in range(3)
        if plano.colores is None or marca.color in (None, plano.colores[n])
    ]
    return min(map(abs, restos), default=np.inf) * plano.metros_por_s(marca.calle, marca.s)


def cumple(hipotesis: Hipotesis, errores: dict[int, float]) -> bool:
    """Si las marcas confirman que la pista es la del plano."""
    return not _por_que_no(hipotesis, errores)


def _por_que_no(hipotesis: Hipotesis, errores: dict[int, float]) -> str:
    buenas = sum(error <= ERROR_ADMISIBLE for error in errores.values())
    if len(errores) < CALLES_MINIMAS:
        return f"solo se pueden comprobar {len(errores)} calles y hacen falta {CALLES_MINIMAS}"
    if 2 * buenas <= len(errores):
        return f"las marcas solo están en su sitio en {buenas} de {len(errores)} calles"
    if len(hipotesis.pares) <= len(hipotesis.sueltas):
        dentro, fuera = len(hipotesis.pares), len(hipotesis.sueltas)
        return f"hay {fuera} marcas que no están en el plano y {dentro} que sí"
    return ""


@dataclass
class _Solucion:
    encaje: Encaje
    datos: Datos
    hipotesis: Hipotesis
    orto: Ortofoto
    lineas: tuple[int, int]

    @property
    def nota(self) -> float:
        return acuerdo(self.hipotesis, self.encaje.plano) + PESO_ACIERTO * self.encaje.acierto

    @property
    def cuenta(self) -> tuple[int, int]:
        """Posta y calle por la que está la cámara: distingue dos cuentas de calles."""
        return self.hipotesis.posta, round(self.encaje.v / self.encaje.plano.ancho_calle)


def _numero_de_calle(encaje: Encaje, calle: int) -> int:
    """Pasa de la cuenta interna, desde la cámara y con el 0, a la de la pista, y al revés."""
    return encaje.plano.calles - calle if encaje.lado > 0 else calle + 1


def _calle_interna(encaje: Encaje, numero: int) -> int:
    return encaje.plano.calles - numero if encaje.lado > 0 else numero - 1


def _ver_marcas(encaje: Encaje, toma: Toma) -> tuple[Ortofoto, list[MarcaVista]]:
    """Vista cenital y marcas que se ven en ella, con su sitio en el plano."""
    pista = como_pista(encaje, toma.giro, toma.info.timestamps, toma.tamano, 0.0)
    orto = crear_ortofoto(toma.fotos, pista, calles_de_mas=0)
    vistas = []
    for marca in buscar_marcas(orto):
        if marca.calle < encaje.plano.calles:
            local = pista.forma.a_mundo(np.array([marca.u, (marca.calle + 0.5) * ANCHO_CALLE]))
            s, _ = encaje.en_el_plano(local[None])
            color = color_de_marca(orto, marca)
            numero = _numero_de_calle(encaje, marca.calle)
            vistas.append(MarcaVista(numero, float(s[0]), marca.fuerza, color))
    return orto, vistas


def _mover(encaje: Encaje, hipotesis: Hipotesis) -> Encaje:
    """La cámara donde dice la hipótesis."""
    plano = encaje.plano
    return replace(
        encaje,
        s=(encaje.s - hipotesis.desplazamiento) % plano.vuelta,
        v=encaje.v + hipotesis.corre * plano.ancho_calle,
    )


def _afinar(encaje: Encaje, hipotesis: Hipotesis, toma: Toma, datos: Datos) -> _Solucion:
    """Repite el ajuste con la cámara en el sitio que dan las marcas, hasta que no se mueva."""
    todos = range(len(datos.fotogramas))
    posta = hipotesis.posta
    for vuelta in range(VUELTAS):
        encaje = _mover(encaje, hipotesis)
        topes = (0.15,) if vuelta else (0.35, 0.15)
        encaje = ajustar(
            encaje, datos, todos, topes, final=True, vueltas=8, duda_sitio=DUDA_CON_MARCAS
        )
        orto, marcas = _ver_marcas(encaje, toma)
        lineas = lineas_vistas(encaje, datos)
        marcas = [m for m in marcas if lineas[0] < m.calle <= lineas[1]]
        hipotesis = casar(marcas, encaje.plano, posta, 0, TOLERANCIA_CONTROL, ALCANCE_AFINAR)
        # Con la zona ya cerca de su sitio, si sobran más marcas de las que casan no es esta posta.
        sobran = len(hipotesis.sueltas) > len(hipotesis.pares)
        if sobran or abs(hipotesis.desplazamiento) < QUIETA:
            break
    return _Solucion(encaje, datos, hipotesis, orto, lineas)


def _misma_zona(una: _Solucion, otra: _Solucion) -> bool:
    """Si las dos ponen la zona en el mismo sitio de la imagen, aunque numeren distinto."""
    plano = una.encaje.plano
    marcas = [(m.calle, n) for m, n in una.hipotesis.pares if m.fuerza > FUERZA_ZONA] or [
        (m.calle, n) for m, n in una.hipotesis.pares
    ]
    corre = round((otra.encaje.v - una.encaje.v) / plano.ancho_calle)
    saltos = []
    for calle, limite in marcas:
        if not 1 <= calle + corre <= plano.calles:
            continue
        sitios = [
            solucion.encaje.a_local(
                plano.marca(numero, solucion.hipotesis.posta, limite),
                (numero - 0.5) * plano.ancho_calle,
            )
            for solucion, numero in ((una, calle), (otra, calle + corre))
        ]
        saltos.append(np.linalg.norm(sitios[0] - sitios[1]))
    return bool(saltos) and una.encaje.lado == otra.encaje.lado and np.median(saltos) < MISMA_ZONA


def _zonas(solucion: _Solucion, forma) -> list[Zona]:
    """Zona de cada calle a la vista según el plano, aunque sus marcas no se distingan."""
    encaje, plano = solucion.encaje, solucion.encaje.plano
    zonas = []
    for numero in range(max(solucion.lineas[0], 0) + 1, min(solucion.lineas[1], plano.calles) + 1):
        s = np.array([plano.marca(numero, solucion.hipotesis.posta, n) for n in range(3)])
        us = forma.a_pista(encaje.a_local(s, (numero - 0.5) * plano.ancho_calle))[:, 0]
        limites = [float(u) if abs(u) < ALCANCE_ZONA else None for u in us]
        zonas.append(Zona(_calle_interna(encaje, numero), *limites))
    return sorted(zonas, key=lambda z: z.calle)


def medir_con_plano(
    plano: PistaConocida, toma: Toma, procesos: int = 1
) -> tuple[Medida | None, str]:
    """Zona de entrega según el plano, o por qué no se puede usar."""
    if abs(plano.ancho_calle - ANCHO_CALLE) > 0.01:
        return None, f"solo se miden calles de {ANCHO_CALLE} m de ancho"
    fotogramas = [i for i in sorted(toma.puntos) if toma.giro.fiable[i]]
    parejas = emparejar(toma.fotos, fotogramas)
    encajes = encajar(plano, toma.giro, toma.puntos, parejas, toma.tamano, procesos)
    if not encajes:
        return None, "las líneas que se ven no encajan con el plano"

    # Hilos y no procesos: comparten los fotogramas, que ocupan cientos de megas.
    with ThreadPoolExecutor(procesos) as grupo:
        vistas = list(grupo.map(lambda e: _ver_marcas(e, toma)[1], encajes[:ENCAJES]))
    candidatas = {}
    for encaje, marcas in zip(encajes, vistas, strict=False):
        datos = reunir(toma.giro, toma.puntos, parejas, toma.tamano, encaje.rotaciones)
        for h in ordenar_hipotesis(marcas, plano, lineas_vistas(encaje, datos), encaje.s):
            nota = h.peso + PESO_ACIERTO * encaje.acierto
            movido = _mover(encaje, h)
            clave = h.posta, encaje.lado, round(movido.v / plano.ancho_calle)
            if clave not in candidatas or nota > candidatas[clave][0]:
                candidatas[clave] = nota, encaje, h, datos
    if not candidatas:
        return None, "no se ven marcas suficientes de la zona de entrega"
    mejores = sorted(candidatas.values(), key=lambda c: -c[0])[:REFINADAS]
    with ThreadPoolExecutor(procesos) as grupo:
        soluciones = list(grupo.map(lambda c: _afinar(c[1], c[2], toma, c[3]), mejores))
    mejor = max(soluciones, key=lambda s: s.nota)
    errores = errores_por_calle(mejor.hipotesis, plano)
    motivo = _por_que_no(mejor.hipotesis, errores)
    if motivo:
        return None, motivo
    empatadas = [s for s in soluciones if s.cuenta != mejor.cuenta and s.nota > mejor.nota - EMPATE]
    if not all(_misma_zona(mejor, otra) for otra in empatadas):
        return None, "las marcas valen para más de un sitio de la pista"

    encaje = mejor.encaje
    pista = como_pista(
        encaje, toma.giro, toma.info.timestamps, toma.tamano, residuo_de_lineas(encaje, mejor.datos)
    )
    zonas = _zonas(mejor, pista.forma)
    numeros = {z.calle: _numero_de_calle(encaje, z.calle) for z in zonas}
    medida = Medida(
        pista=pista,
        zonas=zonas,
        sentido=encaje.lado,
        errores={_calle_interna(encaje, numero): e for numero, e in errores.items()},
        ortofoto=mejor.orto,
        plano=PlanoUsado(plano.alias, mejor.hipotesis.posta, None if empatadas else numeros),
    )
    return medida, ""
