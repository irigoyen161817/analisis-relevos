"""Desde dónde se graba, cuando se conoce el plano de la pista.

La forma de la pista no cambia: se busca la cámara de cada fotograma con la que las líneas que se
ven caen sobre las del plano. También cuentan los puntos del suelo y del fondo que se reconocen en
dos fotogramas. Los píxeles se pasan a una imagen de 1280 de ancho.
"""

from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import coo_matrix
from scipy.spatial.transform import Rotation, Slerp

from relevos.camara import ANCHO_ANALISIS, GiroCamara
from relevos.conocidas import PistaConocida
from relevos.geometria import Camara, rotacion_mirando
from relevos.lineas import PuntosLinea
from relevos.pista import (
    BRAZO_TIPICO,
    ERROR_PIXELES,
    ERROR_PULSO,
    ERRORES_MAXIMOS,
    PERALTE_TIPICO,
    PistaMedida,
    semillas,
)
from relevos.zona import Fotos

SALTOS = (1, 2, 4)
RASGOS_MAXIMOS, CONTRASTE_RASGOS, PARECIDO = 5000, 0.012, 0.7
PAREJAS_MINIMAS, PAREJAS_MAXIMAS = 8, 22
PUNTOS_POR_FOTOGRAMA = 90
# Componente vertical del rayo: por debajo es suelo cercano y por encima, fondo.
RAYO_SUELO, RAYO_FONDO, RAYO_LINEA = -0.12, 0.0, -0.045
MARGEN_SUELO, MARGEN_FONDO = 3.0, 2.5

ALCANCE_AJUSTE, ALCANCE_ACIERTO = 25.0, 20.0
ESCALAS_ALTURA = np.arange(0.84, 1.2, 0.01)
PIXELES_ENTRE_LINEAS = 7.0
ANGULO_MAXIMO = 0.35
VUELTAS_AJUSTE = 12
DUDA_SITIO = 3.0

# Incógnitas comunes; después van tres giros y dos desplazamientos por fotograma.
ALTURA, SEPARACION, SITIO, FOCAL, DISTORSION, BRAZO, PERALTE = range(7)
COMUNES, POR_FOTOGRAMA = 7, 5

PESO_FONDO, ERROR_FONDO = 0.6, 2.0
CAMBIO_GIRO, PESO_CAMBIO_GIRO = np.radians([0.5, 0.5, 1.0]), 0.3
CAMBIO_POSICION, POSICION_DUDA = 0.05, 0.3

# Con el doble de altura las líneas también encajan: por encima de esta se prueba la mitad.
ALTURA_DUDOSA = 2.4
RADIO_DE_RECTA = 90.0
# Sitios desde los que se empieza, en partes de la curva y de la recta.
EN_CURVA, EN_RECTA = (0.18, 0.5, 0.82), (0.05, 0.28, 0.5, 0.72, 0.94)
# Calles que pueden quedar entre el borde y la primera línea que se distingue.
CALLES_SIN_VER = (0, 2)
ELEGIDOS, ELEGIDOS_IGUALES = 10, 2
# Los que se ajustan hasta el final. Al medir se usan tres.
FINALISTAS = 4
PASO_FOTOGRAMAS = 3
# Con puntos al azar no pasa de 0,08; en los vídeos en los que se ven líneas, de 0,27 en adelante.
ACIERTO_INICIAL, ACIERTO_MINIMO = 0.15, 0.2
# Puntos que hacen falta para dar por vista una línea: un mínimo y parte de los de la mejor.
LINEA_MINIMA, PARTE_MINIMA = 12, 0.07


@dataclass
class _Lineas:
    px: np.ndarray
    direccion: np.ndarray
    fotograma: np.ndarray
    """Posición en `Datos.fotogramas`, como en las parejas."""


@dataclass
class Datos:
    fotogramas: np.ndarray
    rotaciones: np.ndarray
    """Las de `GiroCamara` en esos fotogramas."""
    focal: float
    tamano: tuple[float, float]
    lineas: _Lineas
    suelo: np.ndarray
    """Un punto del suelo por fila: x, y en un fotograma, x, y en otro y cuáles son los dos."""
    fondo: np.ndarray


@dataclass
class Encaje:
    """Cámara de cada fotograma sobre un plano.

    Los ejes locales tienen el origen en el suelo, en (s, v), con y hacia la pista y x a la derecha.
    """

    plano: PistaConocida
    lado: int
    """1 si se graba desde fuera de la pista y -1 desde dentro."""
    s: float
    v: float
    altura: float
    focal: float
    distorsion: float
    brazo: float
    peralte: float
    fotogramas: np.ndarray
    """Números de los fotogramas del vídeo, en orden; las dos listas siguientes van a la par."""
    rotaciones: np.ndarray
    """De los ejes locales a la cámara, una por fotograma."""
    movimientos: np.ndarray
    """Metros que se ha movido quien graba en cada fotograma."""
    acierto: float
    """Parte de los puntos que caen en una línea del plano, de 0 a 1."""
    centro: tuple[float, float] = (640.0, 360.0)

    def posiciones(self) -> np.ndarray:
        """Dónde está el móvil en cada fotograma, en ejes locales."""
        return self.brazo * _unitarios(self.rotaciones[:, 2, :2]) + self.movimientos

    def a_calles(self, fotograma, px: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(s, v) del suelo que se ve en cada píxel; NaN donde no se ve.

        `fotograma` es su número en el vídeo, uno para todos o uno por píxel. Los píxeles son de la
        imagen a 1280 de ancho.
        """
        numeros = np.broadcast_to(fotograma, len(px))
        ajenos = np.setdiff1d(numeros, self.fotogramas)
        if len(ajenos):
            raise ValueError(f"El encaje no tiene la cámara del fotograma {ajenos[0]}.")
        fotograma = np.searchsorted(self.fotogramas, numeros)
        x = _incognitas(self, 1.0)
        rayos = _rayos(px, self.rotaciones[fotograma], x, 1.0, self.centro)
        xy, baja = _al_suelo(
            rayos, self.rotaciones[fotograma], self.movimientos[fotograma], x, self
        )
        s, v = self.en_el_plano(xy)
        return np.where(baja, s, np.nan), np.where(baja, v, np.nan)

    def en_el_plano(self, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(s, v) de cada punto en ejes locales."""
        return self.plano.a_calles(_al_plano(xy, _ejes(_incognitas(self, 1.0), self)))

    def a_local(self, s, v) -> np.ndarray:
        """Ejes locales de un punto del plano."""
        origen, direcciones = _ejes(_incognitas(self, 1.0), self)
        return (self.plano.a_mundo(s, v) - origen) @ direcciones.T


def emparejar(fotos: Fotos, fotogramas: Sequence[int], saltos=SALTOS) -> np.ndarray:
    """Puntos que se reconocen en dos fotogramas cercanos.

    Cada fila lleva x, y en uno, x, y en otro (en píxeles del vídeo) y los números de los dos.
    """
    sift = cv2.SIFT_create(RASGOS_MAXIMOS, contrastThreshold=CONTRASTE_RASGOS)
    rasgos = []
    for i in fotogramas:
        gris = cv2.cvtColor(fotos.imagenes[i], cv2.COLOR_BGR2GRAY)
        escala = min(1.0, ANCHO_ANALISIS / gris.shape[1])
        if escala < 1:
            gris = cv2.resize(gris, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        puntos, descriptores = sift.detectAndCompute(gris, None)
        px = np.array([p.pt for p in puntos], float).reshape(-1, 2)
        rasgos.append(((px + 0.5) / (escala * fotos.escala) - 0.5, descriptores))

    buscador = cv2.BFMatcher()
    juntas = [np.zeros((0, 6))]
    for a in range(len(fotogramas)):
        for b in (a + salto for salto in saltos if a + salto < len(fotogramas)):
            (pa, da), (pb, db) = rasgos[a], rasgos[b]
            if da is None or db is None:
                continue
            vecinos = [n for n in buscador.knnMatch(da, db, k=2) if len(n) == 2]
            buenos = [m for m, otro in vecinos if m.distance < PARECIDO * otro.distance]
            if len(buenos) < PAREJAS_MINIMAS:
                continue
            uno, otro = pa[[m.queryIdx for m in buenos]], pb[[m.trainIdx for m in buenos]]
            numeros = np.tile([fotogramas[a], fotogramas[b]], (len(buenos), 1))
            juntas.append(np.column_stack([uno, otro, numeros]))
    return np.concatenate(juntas)


def _unitarios(vectores):
    return vectores / np.linalg.norm(vectores, axis=1, keepdims=True)


def _rayos(px, rotaciones, x, focal, centro) -> np.ndarray:
    """Dirección en ejes locales de cada píxel; `rotaciones` lleva una por píxel."""
    plano = (px - np.asarray(centro)) / (focal * x[FOCAL])
    plano = plano * (1 + x[DISTORSION] * np.sum(plano**2, axis=1, keepdims=True))
    return np.einsum("ni,nij->nj", np.column_stack([plano, np.ones(len(plano))]), rotaciones)


def _ejes(x, encaje: Encaje):
    """Origen y ejes locales, en el mundo del plano."""
    origen, hacia_fuera = encaje.plano.a_mundo(x[SITIO], x[SEPARACION] + np.array([0.0, 1.0]))
    frente = -encaje.lado * (hacia_fuera - origen)
    return origen, np.array([[frente[1], -frente[0]], frente])


def _al_plano(xy, ejes) -> np.ndarray:
    origen, direcciones = ejes
    return origen + xy @ direcciones


def _al_suelo(rayos, rotaciones, movimientos, x, encaje: Encaje):
    """Punto local en el que cada rayo toca la pista, con su caída lateral, y si mira al suelo."""
    plano = encaje.plano
    posicion = x[BRAZO] * _unitarios(rotaciones[:, 2, :2]) + movimientos
    # Los rayos casi horizontales no se usan: el tope solo evita dividir por cero.
    pendiente = rayos[:, :2] / np.maximum(-rayos[:, 2:], 0.02)
    xy = posicion + pendiente * x[ALTURA]
    ejes = _ejes(x, encaje)
    for _ in range(2):
        v = plano.separacion(_al_plano(xy, ejes))
        alto = x[PERALTE] * np.clip(v, 0, plano.calles * plano.ancho_calle)
        xy = posicion + pendiente * (x[ALTURA] - alto)[:, None]
    return xy, rayos[:, 2] < -0.03


def reunir(
    giro: GiroCamara,
    puntos: dict[int, PuntosLinea],
    parejas: np.ndarray,
    tamano: tuple[int, int],
    inicial: np.ndarray,
) -> Datos:
    """Prepara lo que usa el ajuste y separa el suelo del fondo.

    `inicial` es la orientación aproximada de cada fotograma con puntos y giro fiable, en orden.
    """
    fotogramas = np.array([i for i in sorted(puntos) if giro.fiable[i]], int)
    escala = ANCHO_ANALISIS / tamano[0]
    focal = float(np.median(giro.focales[fotogramas])) * escala
    centro = np.array(tamano) * escala / 2
    recta = np.array([0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0])
    rng = np.random.default_rng(0)

    px, direccion, numero = [np.zeros((0, 2))], [np.zeros((0, 2))], [np.zeros(0, int)]
    for k, i in enumerate(fotogramas):
        aqui = puntos[i].px * escala
        rayos = _rayos(aqui, np.repeat(inicial[k][None], len(aqui), axis=0), recta, focal, centro)
        bajos = np.flatnonzero(rayos[:, 2] < RAYO_LINEA)
        bajos = rng.permutation(bajos)[:PUNTOS_POR_FOTOGRAMA]
        px.append(aqui[bajos])
        direccion.append(puntos[i].direccion[bajos])
        numero.append(np.full(len(bajos), k))

    posicion = np.full(len(giro.fiable), -1)
    posicion[fotogramas] = np.arange(len(fotogramas))
    parejas = np.array(parejas, float)
    parejas[:, :4] *= escala
    parejas[:, 4:] = posicion[parejas[:, 4:].astype(int)]
    parejas = parejas[(parejas[:, 4:] >= 0).all(1)]
    uno, otro = (
        _rayos(parejas[:, c : c + 2], inicial[parejas[:, n].astype(int)], recta, focal, centro)[
            :, 2
        ]
        for c, n in ((0, 4), (2, 5))
    )
    abajo = (uno < RAYO_SUELO) & (otro < RAYO_SUELO)
    arriba = (uno > RAYO_FONDO) & (otro > RAYO_FONDO)
    return Datos(
        fotogramas=fotogramas,
        rotaciones=giro.rotaciones[fotogramas],
        focal=focal,
        tamano=(float(ANCHO_ANALISIS), tamano[1] * escala),
        lineas=_Lineas(np.concatenate(px), np.concatenate(direccion), np.concatenate(numero)),
        suelo=_coherentes(parejas[abajo], MARGEN_SUELO, rng),
        fondo=_coherentes(parejas[arriba], MARGEN_FONDO, rng),
    )


def _coherentes(parejas: np.ndarray, margen: float, rng) -> np.ndarray:
    """Parejas que siguen el mismo plano en cada dos fotogramas, sin atletas ni confusiones."""
    juntas = [np.zeros((0, 6))]
    for cuales in np.unique(parejas[:, 4:], axis=0):
        grupo = parejas[(parejas[:, 4:] == cuales).all(1)]
        if len(grupo) < PAREJAS_MINIMAS:
            continue
        _, dentro = cv2.findHomography(grupo[:, :2], grupo[:, 2:4], cv2.USAC_MAGSAC, margen)
        if dentro is None or dentro.sum() < PAREJAS_MINIMAS:
            continue
        juntas.append(rng.permutation(grupo[dentro.ravel() > 0])[:PAREJAS_MAXIMAS])
    return np.concatenate(juntas)


@dataclass
class _Lectura:
    """Cada punto de línea, medido con una cámara."""

    v: np.ndarray
    linea: np.ndarray
    vale: np.ndarray
    distancia: np.ndarray
    margen: np.ndarray
    """Metros que se espera que falle cada punto."""

    @property
    def fallo(self) -> np.ndarray:
        return abs(self.v - self.linea)


def _leer_lineas(
    x, rotaciones, movimientos, lineas: _Lineas, focal, centro, encaje, solo_del_plano=True
) -> _Lectura:
    r, m = rotaciones[lineas.fotograma], movimientos[lineas.fotograma]

    ejes = _ejes(x, encaje)

    def medir(px):
        xy, baja = _al_suelo(_rayos(px, r, x, focal, centro), r, m, x, encaje)
        return xy, encaje.plano.separacion(_al_plano(xy, ejes)), baja

    xy, v, baja = medir(lineas.px)
    ancho = encaje.plano.ancho_calle
    normal = np.column_stack([-lineas.direccion[:, 1], lineas.direccion[:, 0]])
    por_pixel = abs(medir(lineas.px + normal)[1] - v)
    a_lo_largo = abs(medir(lineas.px + 3 * lineas.direccion)[1] - v)
    linea = np.round(v / ancho)
    vale = baja & (a_lo_largo < 3 * ANGULO_MAXIMO * por_pixel + 0.03)
    vale &= por_pixel < ancho / PIXELES_ENTRE_LINEAS
    if solo_del_plano:
        vale &= (linea >= 0) & (linea <= encaje.plano.calles)
    margen = np.hypot(por_pixel * ERROR_PIXELES, ERROR_PULSO)
    return _Lectura(v, linea * ancho, vale, np.linalg.norm(xy, axis=1), margen)


def _incognitas(encaje: Encaje, focal: float) -> np.ndarray:
    return np.array(
        [
            encaje.altura,
            encaje.v,
            encaje.s,
            encaje.focal / focal,
            encaje.distorsion,
            encaje.brazo,
            encaje.peralte,
        ]
    )


def _tantear_altura(x, rotaciones, movimientos, lineas, focal, centro, encaje) -> np.ndarray:
    """Altura y separación con las que los puntos quedan a múltiplos del ancho de calle.

    Con la altura algo equivocada, las líneas lejanas caerían en la de al lado.
    """
    mejor, acuerdo = x, -np.inf
    for escala in ESCALAS_ALTURA:
        prueba = x.copy()
        prueba[ALTURA] *= escala
        lectura = _leer_lineas(prueba, rotaciones, movimientos, lineas, focal, centro, encaje)
        cerca = lectura.vale & (lectura.distancia < ALCANCE_ACIERTO)
        fase = np.sum(np.exp(2j * np.pi * lectura.v[cerca] / encaje.plano.ancho_calle))
        if abs(fase) > acuerdo:
            prueba[SEPARACION] -= np.angle(fase) / (2 * np.pi) * encaje.plano.ancho_calle
            mejor, acuerdo = prueba, abs(fase)
    return mejor


def _saturar(error):
    return error / np.sqrt(1 + error**2)


def _patron(m, suelo, fondo, n, linea_en) -> coo_matrix:
    """Qué incógnitas mueven cada residuo, en el orden en que los devuelve el ajuste."""
    filas, columnas = [], []

    def unir(fila, columna):
        fila, columna = np.broadcast_arrays(fila, columna)
        filas.append(fila.ravel())
        columnas.append(columna.ravel())

    propias = COMUNES + np.arange(POR_FOTOGRAMA)
    unir(np.arange(m)[:, None], propias + POR_FOTOGRAMA * linea_en[:, None])
    total = m
    for pares, ejes in ((suelo, 2), (fondo, 3)):
        fila = total + np.arange(ejes * len(pares)).reshape(-1, ejes, 1)
        for extremo in pares.T:
            unir(fila, propias + POR_FOTOGRAMA * extremo[:, None, None])
        total += ejes * len(pares)
    unir(np.arange(total)[:, None], np.arange(COMUNES))
    for primera, ejes in ((0, 3), (3, 2)):
        for k in (0, 1):
            fila = total + np.arange(ejes * (n - 1)).reshape(-1, ejes)
            donde = POR_FOTOGRAMA * (np.arange(n - 1)[:, None] + k)
            unir(fila, COMUNES + donde + primera + np.arange(ejes))
        total += ejes * (n - 1)
    unir(
        total + np.arange(2 * n).reshape(-1, 2),
        COMUNES + POR_FOTOGRAMA * np.arange(n)[:, None] + np.array([3, 4]),
    )
    total += 2 * n
    unir(total + np.arange(COMUNES), np.arange(COMUNES))
    total += COMUNES
    filas, columnas = np.concatenate(filas), np.concatenate(columnas)
    return coo_matrix((np.ones(len(filas)), (filas, columnas)), (total, COMUNES + 5 * n))


def ajustar(
    encaje: Encaje,
    datos: Datos,
    usados: Sequence[int],
    topes: Sequence[float],
    final: bool = False,
    vueltas: int = VUELTAS_AJUSTE,
    duda_sitio: float = DUDA_SITIO,
) -> Encaje:
    """Afina la cámara con los fotogramas `usados`, sin mover los demás.

    Repite el ajuste con cada tope: los metros a los que un punto deja de contar para su línea.
    `final` supone ya la focal y la distorsión habituales en un móvil. `duda_sitio` son los metros
    que puede cambiar `s`: las líneas casi no la fijan, y con las marcas casadas no se suelta.
    """
    usados = np.array(usados)
    n = len(usados)
    orden = np.full(len(datos.fotogramas), -1)
    orden[usados] = np.arange(n)
    centro = np.array(datos.tamano) / 2
    cuales = orden[datos.lineas.fotograma] >= 0
    lineas = _Lineas(
        datos.lineas.px[cuales],
        datos.lineas.direccion[cuales],
        orden[datos.lineas.fotograma[cuales]],
    )

    def solo_usados(parejas):
        numeros = orden[parejas[:, 4:].astype(int)]
        dentro = (numeros >= 0).all(1)
        return parejas[dentro, :4], numeros[dentro]

    suelo, en_suelo = solo_usados(datos.suelo)
    fondo, en_fondo = solo_usados(datos.fondo)
    patron = _patron(len(lineas.px), en_suelo, en_fondo, n, lineas.fotograma)
    tipicos = (
        np.array([[1.6, 0.4], [0, 1.0], [0, 3.0], [1.05, 0.06], [-0.04, 0.02]])
        if final
        else np.array([[1.6, 0.4], [0, 1.0], [0, 3.0], [1.0, 0.25], [0.0, 0.2]])
    )
    tipicos = np.vstack([tipicos, [0.4, 0.2], [0.007, 0.003]])
    tipicos[SITIO, 1] = duda_sitio

    x = _incognitas(encaje, datos.focal)
    rotaciones, movimientos = encaje.rotaciones[usados], encaje.movimientos[usados]
    if len(topes) > 1:
        x = _tantear_altura(x, rotaciones, movimientos, lineas, datos.focal, centro, encaje)
    for tope in topes:
        lectura = _leer_lineas(x, rotaciones, movimientos, lineas, datos.focal, centro, encaje)
        cuentan = lectura.vale & (lectura.distancia < ALCANCE_AJUSTE) & (lectura.fallo < tope)
        tipicos[[SEPARACION, SITIO], 0] = x[[SEPARACION, SITIO]]

        def mover(y, rotaciones=rotaciones, movimientos=movimientos):
            propias = y[COMUNES:].reshape(n, POR_FOTOGRAMA)
            giros = Rotation.from_rotvec(propias[:, :3]).as_matrix()
            return rotaciones @ giros, movimientos + propias[:, 3:], propias[:, :3]

        def residuos(y, mover=mover, lectura=lectura, cuentan=cuentan):
            r, m, giros = mover(y)

            def pisar(px, numero):
                rayos = _rayos(px, r[numero], y, datos.focal, centro)
                return _al_suelo(rayos, r[numero], m[numero], y, encaje)[0]

            def mirar(px, numero):
                return _unitarios(_rayos(px, r[numero], y, datos.focal, centro))

            en_plano = _al_plano(pisar(lineas.px, lineas.fotograma), _ejes(y, encaje))
            v = encaje.plano.separacion(en_plano)
            de_linea = np.where(cuentan, (v - lectura.linea) / lectura.margen / 1.5, 0.0)
            a, b = pisar(suelo[:, :2], en_suelo[:, 0]), pisar(suelo[:, 2:], en_suelo[:, 1])
            lejos = np.minimum(np.sum(a**2, axis=1, keepdims=True), 400)
            de_suelo = (a - b) / (2 * (0.03 + 0.0012 * lejos))
            c, d = mirar(fondo[:, :2], en_fondo[:, 0]), mirar(fondo[:, 2:], en_fondo[:, 1])
            de_fondo = (c - d) * datos.focal / ERROR_FONDO
            return np.concatenate(
                [
                    _saturar(de_linea),
                    _saturar(de_suelo).ravel(),
                    PESO_FONDO * _saturar(de_fondo).ravel(),
                    (np.diff(giros, axis=0) / CAMBIO_GIRO * PESO_CAMBIO_GIRO).ravel(),
                    (np.diff(m, axis=0) / CAMBIO_POSICION).ravel(),
                    (m / POSICION_DUDA).ravel(),
                    (y[:COMUNES] - tipicos[:, 0]) / tipicos[:, 1],
                ]
            )

        inicio = np.concatenate([x, np.zeros(POR_FOTOGRAMA * n)])
        solucion = least_squares(
            residuos, inicio, jac_sparsity=patron, x_scale="jac", max_nfev=vueltas, ftol=1e-4
        )
        rotaciones, movimientos, _ = mover(solucion.x)
        x = solucion.x[:COMUNES]

    todas, todos = encaje.rotaciones.copy(), encaje.movimientos.copy()
    todas[usados], todos[usados] = rotaciones, movimientos
    lectura = _leer_lineas(x, rotaciones, movimientos, lineas, datos.focal, centro, encaje)
    cerca = lectura.vale & (lectura.distancia < ALCANCE_ACIERTO)
    error = np.minimum(lectura.fallo / lectura.margen / ERRORES_MAXIMOS, 1)
    return replace(
        encaje,
        altura=float(x[ALTURA]),
        v=float(x[SEPARACION]),
        s=float(x[SITIO]) % encaje.plano.vuelta,
        focal=float(x[FOCAL]) * datos.focal,
        distorsion=float(x[DISTORSION]),
        brazo=float(x[BRAZO]),
        peralte=float(x[PERALTE]),
        rotaciones=todas,
        movimientos=todos,
        acierto=float(np.sum(np.where(cerca, 1 - error**2, 0)) / max(len(error), 1)),
        centro=tuple(centro),
    )


def lineas_vistas(encaje: Encaje, datos: Datos, usados: Sequence[int] | None = None):
    """Primera y última línea de calle que se ven, con la cuenta del encaje.

    Pueden salir de las del plano: entonces la cuenta está corrida. Se admite un hueco de una línea,
    que puede quedar tapada.
    """
    cuales = np.isin(
        datos.lineas.fotograma, range(len(datos.fotogramas)) if usados is None else usados
    )
    lineas = _Lineas(
        datos.lineas.px[cuales], datos.lineas.direccion[cuales], datos.lineas.fotograma[cuales]
    )
    lectura = _leer_lineas(
        _incognitas(encaje, datos.focal),
        encaje.rotaciones,
        encaje.movimientos,
        lineas,
        datos.focal,
        np.array(datos.tamano) / 2,
        encaje,
        solo_del_plano=False,
    )
    encima = lectura.vale & (lectura.distancia < ALCANCE_ACIERTO)
    encima &= lectura.fallo < 2 * lectura.margen
    numeros = np.round(lectura.linea[encima] / encaje.plano.ancho_calle).astype(int)
    if len(numeros) == 0:
        return 0, 0
    cuales, cuantos = np.unique(numeros, return_counts=True)
    vistas = set(cuales[cuantos >= max(LINEA_MINIMA, PARTE_MINIMA * cuantos.max())].tolist())
    desde = hasta = int(cuales[np.argmax(cuantos)])
    while salto := next((k for k in (1, 2) if desde - k in vistas), 0):
        desde -= salto
    while salto := next((k for k in (1, 2) if hasta + k in vistas), 0):
        hasta += salto
    return desde, hasta


def cuentas_posibles(encaje: Encaje, vistas: tuple[int, int]) -> list[int]:
    """Calles que se puede correr la cuenta sin sacar del plano las líneas que se ven."""
    calles, ancho = encaje.plano.calles, encaje.plano.ancho_calle
    posibles = []
    for corre in range(-vistas[0], calles - vistas[1] + 1):
        v = encaje.v + corre * ancho
        # Quien graba está fuera de la pista, o pisando la primera calle.
        if v > (calles - 1) * ancho if encaje.lado > 0 else v < ancho:
            posibles.append(corre)
    return posibles


def _recontar(encaje: Encaje, datos: Datos, usados: Sequence[int]) -> Encaje:
    """Corre la cuenta de calles hasta la que mejor explica las líneas.

    Con otra cuenta cambia el radio de cada línea, y con él las distancias en la curva.
    """
    pruebas = [encaje]
    for corre in cuentas_posibles(encaje, lineas_vistas(encaje, datos, usados)):
        if corre:
            movido = replace(encaje, v=encaje.v + corre * encaje.plano.ancho_calle)
            pruebas.append(ajustar(movido, datos, usados, (0.35,), vueltas=6))
    return max(pruebas, key=lambda e: e.acierto)


@dataclass
class _Arranque:
    """Un punto de partida: la cámara de una semilla en un sitio del plano."""

    semilla: int
    encaje: Encaje
    limites: tuple[float, float]
    """Rumbos, en los ejes del primer fotograma, en los que vale la semilla."""

    @property
    def tipo(self) -> tuple[int, int, bool]:
        return self.semilla, self.encaje.lado, _en_curva(self.encaje)


def _en_curva(encaje: Encaje) -> bool:
    return bool(encaje.plano.en_curva(encaje.s))


def _arranques(plano, fotogramas, rotaciones, focal, encontradas) -> list[_Arranque]:
    curva = np.pi * plano.radio
    en_curva = [parte * curva for parte in EN_CURVA]
    en_recta = [en_curva[1], *(curva + parte * plano.recta for parte in EN_RECTA)]
    arranques = []
    for n, (_, x, limites) in enumerate(encontradas):
        # Las semillas llevan altura en x[3], distancia en x[4] y curvatura en x[8].
        recta = abs(x[8]) < 1 / RADIO_DE_RECTA
        lados = (1, -1) if recta else (int(np.sign(x[8])),)
        orientadas = rotaciones @ rotacion_mirando(*x[:3])
        for parte in (1.0, 0.5) if x[3] > ALTURA_DUDOSA else (1.0,):
            for lado in lados:
                for ocultas in CALLES_SIN_VER:
                    linea = plano.calles - ocultas if lado > 0 else ocultas
                    for s in en_recta if recta else en_curva:
                        encaje = Encaje(
                            plano=plano,
                            lado=lado,
                            s=s,
                            v=linea * plano.ancho_calle + lado * x[4] * parte,
                            altura=x[3] * parte,
                            focal=focal,
                            distorsion=0.0,
                            brazo=BRAZO_TIPICO,
                            peralte=PERALTE_TIPICO,
                            fotogramas=fotogramas,
                            rotaciones=orientadas,
                            movimientos=np.zeros((len(rotaciones), 2)),
                            acierto=0.0,
                        )
                        arranques.append(_Arranque(n, encaje, limites))
    return arranques


def _rumbos(rotaciones) -> np.ndarray:
    return np.arctan2(rotaciones[:, 2, 0], rotaciones[:, 2, 2])


def _probar(arranque: _Arranque, datos: Datos) -> _Arranque:
    """Ajuste corto con los fotogramas de la semilla, para saber si merece seguir."""
    rumbos = _rumbos(datos.rotaciones)
    desde, hasta = arranque.limites
    dentro = np.flatnonzero((rumbos >= desde - 0.1) & (rumbos <= hasta + 0.1))[:16]
    if len(dentro) < 4:
        dentro = np.sort(np.argsort(abs(rumbos - (desde + hasta) / 2))[:5])
    encaje = ajustar(arranque.encaje, datos, dentro, (0.45,), vueltas=6)
    # Se vuelve a empezar desde la semilla: aquí solo interesa el acierto.
    return replace(arranque, encaje=replace(arranque.encaje, acierto=encaje.acierto))


def _crecer(arranque: _Arranque, datos: Datos) -> Encaje:
    """Ajusta los fotogramas de la semilla y va añadiendo los de los lados.

    Lo deja en cuanto baja del acierto mínimo: esos son los más lentos y no se recuperan.
    """
    giros, ultimo = datos.rotaciones, len(datos.fotogramas) - 1
    rumbos = _rumbos(giros)
    desde, hasta = arranque.limites
    dentro = np.flatnonzero((rumbos >= desde) & (rumbos <= hasta))
    if len(dentro) < 4:
        dentro = np.argsort(abs(rumbos - (desde + hasta) / 2))[:5]
    a, b = int(dentro.min()), int(dentro.max())
    if b - a > 14:
        medio = (a + b) // 2
        a, b = medio - 7, medio + 7
    encaje = ajustar(arranque.encaje, datos, range(a, b + 1), (0.45, 0.3), vueltas=10)
    encaje = _recontar(encaje, datos, range(a, b + 1))
    while (a > 0 or b < ultimo) and encaje.acierto >= ACIERTO_MINIMO:
        rotaciones, movimientos = encaje.rotaciones.copy(), encaje.movimientos.copy()
        nuevo_a, nuevo_b = max(a - PASO_FOTOGRAMAS, 0), min(b + PASO_FOTOGRAMAS, ultimo)
        for vecino, nuevos in ((a, range(nuevo_a, a)), (b, range(b + 1, nuevo_b + 1))):
            for k in nuevos:
                rotaciones[k] = giros[k] @ giros[vecino].T @ encaje.rotaciones[vecino]
                movimientos[k] = encaje.movimientos[vecino]
        a, b = nuevo_a, nuevo_b
        encaje = replace(encaje, rotaciones=rotaciones, movimientos=movimientos)
        encaje = ajustar(encaje, datos, range(a, b + 1), (0.35,), vueltas=6)
    return encaje


def _rematar(encaje: Encaje, datos: Datos) -> Encaje:
    """Último ajuste, con todos los fotogramas."""
    todos = range(len(datos.fotogramas))
    encaje = _recontar(encaje, datos, todos)
    return ajustar(encaje, datos, todos, (0.35, 0.2, 0.12), final=True)


def _iguales(uno: Encaje, otro: Encaje) -> bool:
    return (
        uno.lado == otro.lado
        and _en_curva(uno) == _en_curva(otro)
        and abs(uno.altura - otro.altura) < 0.05
        and abs(uno.v - otro.v) < 0.3
    )


def _distintos(encajes: Sequence[Encaje]) -> list[Encaje]:
    """Los que llegan al acierto mínimo, de mejor a peor y sin repetidos."""
    distintos: list[Encaje] = []
    for encaje in sorted(encajes, key=lambda e: -e.acierto):
        if encaje.acierto >= ACIERTO_MINIMO and not any(_iguales(encaje, d) for d in distintos):
            distintos.append(encaje)
    return distintos


def encajar(
    plano: PistaConocida,
    giro: GiroCamara,
    puntos: dict[int, PuntosLinea],
    parejas: np.ndarray,
    tamano: tuple[int, int],
    procesos: int = 1,
) -> list[Encaje]:
    """Cámaras con las que las líneas caen sobre el plano, de mejor a peor y sin repetidas.

    Las líneas no dicen en qué punto de la curva o de la recta se graba, ni qué número tiene cada
    calle: eso lo fijan las marcas. La lista sale vacía si ninguna encaja.
    """
    encontradas = semillas(giro, puntos, tamano)
    if not encontradas:
        return []
    fotogramas = [i for i in sorted(puntos) if giro.fiable[i]]
    rotaciones = giro.rotaciones[fotogramas]
    datos = [
        reunir(giro, puntos, parejas, tamano, rotaciones @ rotacion_mirando(*x[:3]))
        for _, x, _ in encontradas
    ]
    arranques = _arranques(plano, datos[0].fotogramas, rotaciones, datos[0].focal, encontradas)

    def buscar(mapa):
        elegidos: list[_Arranque] = []
        probados = [
            a
            for a in mapa(_probar, arranques, [datos[a.semilla] for a in arranques])
            if a.encaje.acierto >= ACIERTO_INICIAL
        ]
        for a in sorted(probados, key=lambda a: -a.encaje.acierto):
            repetidos = sum(a.tipo == otro.tipo for otro in elegidos)
            if len(elegidos) < ELEGIDOS and repetidos < ELEGIDOS_IGUALES:
                elegidos.append(a)
        suyos = [datos[a.semilla] for a in elegidos]
        crecidos = list(mapa(_crecer, elegidos, suyos))
        finalistas = _distintos(crecidos)[:FINALISTAS]
        de_cada = {id(e): d for e, d in zip(crecidos, suyos, strict=True)}
        return list(mapa(_rematar, finalistas, [de_cada[id(e)] for e in finalistas]))

    if procesos > 1:
        with ProcessPoolExecutor(procesos) as grupo:
            return _distintos(buscar(grupo.map))
    return _distintos(buscar(map))


def residuo_de_lineas(encaje: Encaje, datos: Datos) -> float:
    """Mediana de la distancia, en metros, de los puntos cercanos a su línea del plano."""
    lectura = _leer_lineas(
        _incognitas(encaje, datos.focal),
        encaje.rotaciones,
        encaje.movimientos,
        datos.lineas,
        datos.focal,
        np.array(datos.tamano) / 2,
        encaje,
    )
    cerca = lectura.vale & (lectura.distancia < ALCANCE_ACIERTO)
    return float(np.median(lectura.fallo[cerca])) if cerca.any() else np.inf


def como_pista(
    encaje: Encaje,
    giro: GiroCamara,
    tiempos: np.ndarray,
    tamano: tuple[int, int],
    residuo: float,
) -> PistaMedida:
    """El encaje en las coordenadas `u` y `v` del resto del programa, con una cámara por fotograma.

    Entre dos fotogramas ajustados se reparte la corrección del giro y del sitio según el tiempo.
    """
    plano, claves = encaje.plano, encaje.fotogramas
    borde = plano.calles * plano.ancho_calle if encaje.lado > 0 else 0.0
    forma = plano.forma_desde(encaje.s, encaje.lado, encaje.lado * (encaje.v - borde))
    # La altura se mide desde el borde de fuera, que está más alto, y la pista baja al alejarse.
    altura = encaje.altura - encaje.peralte * borde
    forma = replace(forma, peralte=-encaje.lado * encaje.peralte)

    marcas = tiempos[claves]
    dentro = np.clip(tiempos, marcas[0], marcas[-1])
    correccion = np.swapaxes(giro.rotaciones[claves], 1, 2) @ encaje.rotaciones
    if len(claves) > 1:
        correccion = Slerp(marcas, Rotation.from_matrix(correccion))(dentro).as_matrix()
    rotaciones = giro.rotaciones @ correccion
    movido = np.column_stack([np.interp(dentro, marcas, m) for m in encaje.movimientos.T])
    posiciones = encaje.brazo * _unitarios(rotaciones[:, 2, :2]) + movido
    escala = tamano[0] / ANCHO_ANALISIS
    centro = (tamano[0] / 2, tamano[1] / 2)
    camaras = [
        Camara(altura, r, encaje.focal * escala, centro, tuple(p), encaje.distorsion)
        for r, p in zip(rotaciones, posiciones, strict=True)
    ]
    return PistaMedida(forma, camaras, giro.fiable, residuo, plano.calles, np.zeros(0))
