"""Desde dónde se graba, cuando se conoce el plano de la pista.

La forma de la pista no cambia: se busca la cámara de cada fotograma con la que las líneas que se
ven caen sobre las del plano. También cuentan los puntos del suelo y del fondo que se reconocen en
dos fotogramas. Los píxeles se pasan a una imagen de 1280 de ancho.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import coo_matrix
from scipy.spatial.transform import Rotation

from relevos.camara import ANCHO_ANALISIS, GiroCamara
from relevos.conocidas import PistaConocida
from relevos.lineas import PuntosLinea
from relevos.pista import ERROR_PIXELES, ERROR_PULSO, ERRORES_MAXIMOS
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

# Incógnitas comunes; después van tres giros y dos desplazamientos por fotograma.
ALTURA, SEPARACION, SITIO, FOCAL, DISTORSION, BRAZO, PERALTE = range(7)
COMUNES, POR_FOTOGRAMA = 7, 5

PESO_FONDO, ERROR_FONDO = 0.6, 2.0
CAMBIO_GIRO, PESO_CAMBIO_GIRO = np.radians([0.5, 0.5, 1.0]), 0.3
CAMBIO_POSICION, POSICION_DUDA = 0.05, 0.3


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
        """(s, v) del suelo que se ve en cada píxel; NaN donde no se ve."""
        fotograma = np.broadcast_to(fotograma, len(px))
        x = _incognitas(self, 1.0)
        rayos = _rayos(px, self.rotaciones[fotograma], x, 1.0, self.centro)
        xy, baja = _al_suelo(
            rayos, self.rotaciones[fotograma], self.movimientos[fotograma], x, self
        )
        s, v = self.plano.a_calles(_al_plano(xy, x, self))
        return np.where(baja, s, np.nan), np.where(baja, v, np.nan)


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


def _al_plano(xy, x, encaje: Encaje) -> np.ndarray:
    origen = encaje.plano.a_mundo(x[SITIO], x[SEPARACION])
    frente = -encaje.lado * (encaje.plano.a_mundo(x[SITIO], x[SEPARACION] + 1.0) - origen)
    derecha = np.array([frente[1], -frente[0]])
    return origen + xy[:, :1] * derecha + xy[:, 1:] * frente


def _al_suelo(rayos, rotaciones, movimientos, x, encaje: Encaje):
    """Punto local en el que cada rayo toca la pista, con su caída lateral, y si mira al suelo."""
    plano = encaje.plano
    posicion = x[BRAZO] * _unitarios(rotaciones[:, 2, :2]) + movimientos
    # Los rayos casi horizontales no se usan: el tope solo evita dividir por cero.
    pendiente = rayos[:, :2] / np.maximum(-rayos[:, 2:], 0.02)
    xy = posicion + pendiente * x[ALTURA]
    for _ in range(2):
        _, v = plano.a_calles(_al_plano(xy, x, encaje))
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


def _leer_lineas(x, rotaciones, movimientos, lineas: _Lineas, focal, centro, encaje) -> _Lectura:
    r, m = rotaciones[lineas.fotograma], movimientos[lineas.fotograma]

    def medir(px):
        xy, baja = _al_suelo(_rayos(px, r, x, focal, centro), r, m, x, encaje)
        return xy, encaje.plano.a_calles(_al_plano(xy, x, encaje))[1], baja

    xy, v, baja = medir(lineas.px)
    ancho = encaje.plano.ancho_calle
    normal = np.column_stack([-lineas.direccion[:, 1], lineas.direccion[:, 0]])
    por_pixel = abs(medir(lineas.px + normal)[1] - v)
    a_lo_largo = abs(medir(lineas.px + 3 * lineas.direccion)[1] - v)
    linea = np.round(v / ancho)
    vale = baja & (a_lo_largo < 3 * ANGULO_MAXIMO * por_pixel + 0.03)
    vale &= (por_pixel < ancho / PIXELES_ENTRE_LINEAS) & (linea >= 0)
    vale &= linea <= encaje.plano.calles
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
    usados: range,
    topes: Sequence[float],
    final: bool = False,
    vueltas: int = VUELTAS_AJUSTE,
) -> Encaje:
    """Afina la cámara con los fotogramas `usados`, sin mover los demás.

    Repite el ajuste con cada tope: los metros a los que un punto deja de contar para su línea.
    `final` supone ya la focal y la distorsión habituales en un móvil.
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

            en_plano = _al_plano(pisar(lineas.px, lineas.fotograma), y, encaje)
            v = encaje.plano.a_calles(en_plano)[1]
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
