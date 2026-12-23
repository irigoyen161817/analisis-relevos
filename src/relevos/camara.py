"""Hacia dónde apunta el móvil en cada fotograma, calculado con el fondo.

Se supone que quien graba gira desde un punto casi fijo: así el fondo se mueve igual a
cualquier distancia y basta una rotación por fotograma.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import coo_matrix
from scipy.spatial.transform import Rotation, Slerp

from relevos.video import InfoVideo

ANCHO_ANALISIS = 1280
SEPARACION_CLAVES = 1 / 15
SALTOS = (1, 2, 5)
PAREJAS_MINIMAS = 80
RESIDUO_MAXIMO = 2.0
# Parte de las parejas que tiene que seguir el giro; el resto son atletas y falsas parejas.
COINCIDENCIA_MINIMA = 0.5
# Si quien graba camina, el suelo cercano se mueve distinto que el fondo entre claves seguidas.
ERROR_SUELO = 4.0
PUNTOS_SUELO = 30
PUNTOS_POR_PAREJA = 60
# Focal habitual de la cámara principal de un móvil en vídeo, respecto al ancho.
FOCAL_TIPICA = 0.8


class ErrorCamara(Exception):
    """No se puede calcular el movimiento de la cámara."""


@dataclass
class GiroCamara:
    rotaciones: np.ndarray
    """De la cámara en el fotograma 0 a la de cada fotograma."""
    focales: np.ndarray
    """En píxeles del vídeo original."""
    residuos: np.ndarray
    """Mediana del error de las parejas, en píxeles con la imagen a 1280 de ancho."""
    fiable: np.ndarray


@dataclass
class _Pareja:
    i: int
    j: int
    todas: tuple[np.ndarray, np.ndarray]
    buenas: tuple[np.ndarray, np.ndarray]


def fotogramas_clave(tiempos: np.ndarray, separacion: float = SEPARACION_CLAVES) -> np.ndarray:
    """Índices de fotogramas separados al menos `separacion` segundos, más el último."""
    claves = [0]
    for i, t in enumerate(tiempos):
        if t - tiempos[claves[-1]] >= separacion - 1e-6:
            claves.append(i)
    ultimo = int(np.argmax(tiempos))
    if tiempos[ultimo] > tiempos[claves[-1]]:
        claves.append(ultimo)
    return np.array(claves)


def leer_fotogramas(info: InfoVideo, indices: np.ndarray) -> Iterator[tuple[int, np.ndarray]]:
    """Lee solo los fotogramas pedidos, en orden y sin saltos de posición."""
    pedidos = set(int(i) for i in indices)
    captura = cv2.VideoCapture(str(info.ruta))
    try:
        for i in range(max(pedidos) + 1):
            if not captura.grab():
                break
            if i in pedidos:
                correcto, imagen = captura.retrieve()
                if correcto:
                    yield i, imagen
    finally:
        captura.release()


def _emparejar(info, claves, mascaras, escala) -> list[_Pareja]:
    sift = cv2.SIFT_create(2000)
    buscador = cv2.BFMatcher()
    rasgos = {}
    for n, imagen in leer_fotogramas(info, claves):
        gris = cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)
        gris = cv2.resize(gris, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        visible = None
        if mascaras is not None:
            tapado = mascaras(n).astype(np.uint8)
            tapado = cv2.resize(tapado, gris.shape[::-1], interpolation=cv2.INTER_NEAREST)
            visible = np.where(tapado > 0, 0, 255).astype(np.uint8)
        puntos, descriptores = sift.detectAndCompute(gris, visible)
        rasgos[n] = (np.array([p.pt for p in puntos], float).reshape(-1, 2), descriptores)

    parejas = []
    for i in range(len(claves)):
        for salto in SALTOS:
            j = i + salto
            if j >= len(claves) or claves[i] not in rasgos or claves[j] not in rasgos:
                continue
            (pi, di), (pj, dj) = rasgos[claves[i]], rasgos[claves[j]]
            if len(pi) < PAREJAS_MINIMAS or len(pj) < PAREJAS_MINIMAS:
                continue
            vecinos = buscador.knnMatch(di, dj, k=2)
            validos = [a for a, b in vecinos if a.distance < 0.75 * b.distance]
            if len(validos) < PAREJAS_MINIMAS:
                continue
            a = pi[[m.queryIdx for m in validos]]
            b = pj[[m.trainIdx for m in validos]]
            _, dentro = cv2.findHomography(a, b, cv2.USAC_MAGSAC, 2.0)
            if dentro is None or dentro.sum() < PAREJAS_MINIMAS:
                continue
            dentro = dentro.ravel().astype(bool)
            parejas.append(_Pareja(i, j, (a, b), (a[dentro], b[dentro])))
    return parejas


def _rayos(puntos, focal, centro):
    plano = (puntos - centro) / np.reshape(focal, (-1, 1))
    rayos = np.column_stack([plano, np.ones(len(plano))])
    return rayos / np.linalg.norm(rayos, axis=1, keepdims=True)


def _error(a, b, rotacion, focal_a, focal_b, centro):
    """Diferencia en píxeles entre `b` y el punto `a` girado."""
    girado = np.einsum("...ij,...j->...i", rotacion, _rayos(a, focal_a, centro))
    z = np.maximum(girado[:, 2:], 1e-3)
    return np.reshape(focal_b, (-1, 1)) * girado[:, :2] / z + centro - b


def _girar(a, b, focal, centro) -> np.ndarray:
    return Rotation.align_vectors(_rayos(b, focal, centro), _rayos(a, focal, centro))[0].as_matrix()


def _focal_inicial(parejas, centro) -> float:
    """Focal con la que las parejas de más giro encajan mejor con una rotación pura."""
    giro = [np.median(np.linalg.norm(p.buenas[1] - p.buenas[0], axis=1)) for p in parejas]
    mejores = [parejas[k] for k in np.argsort(giro)[-20:]]
    tipica = FOCAL_TIPICA * ANCHO_ANALISIS
    if np.max(giro) < 0.03 * ANCHO_ANALISIS:
        return tipica

    def coste(focal):
        errores = []
        for p in mejores:
            a, b = p.buenas
            e = _error(a, b, _girar(a, b, focal, centro), focal, focal, centro)
            errores.append(np.median(np.linalg.norm(e, axis=1)))
        return np.mean(errores)

    focales = tipica * np.geomspace(0.5, 4, 40)
    return float(focales[np.argmin([coste(f) for f in focales])])


def _ajustar(parejas, n, centro):
    """Ajuste global de la rotación y la focal de cada clave."""
    focal = _focal_inicial(parejas, centro)
    contiguas = {p.i: p for p in parejas if p.j == p.i + 1}
    iniciales = [np.eye(3)]
    for i in range(n - 1):
        paso = _girar(*contiguas[i].buenas, focal, centro) if i in contiguas else np.eye(3)
        iniciales.append(paso @ iniciales[-1])
    iniciales = Rotation.from_matrix(np.array(iniciales))

    rng = np.random.default_rng(0)
    a, b, ia, ib = [], [], [], []
    for p in parejas:
        m = len(p.buenas[0])
        elegidos = rng.choice(m, min(m, PUNTOS_POR_PAREJA), replace=False)
        a.append(p.buenas[0][elegidos])
        b.append(p.buenas[1][elegidos])
        ia += [p.i] * len(elegidos)
        ib += [p.j] * len(elegidos)
    a, b, ia, ib = np.concatenate(a), np.concatenate(b), np.array(ia), np.array(ib)

    # Incógnitas de cada clave: corrección de la rotación (3) y logaritmo de la focal.
    def separar(x):
        x = x.reshape(n, 4)
        return (Rotation.from_rotvec(x[:, :3]) * iniciales), focal * np.exp(x[:, 3])

    def residuos(x):
        giros, focales = separar(x)
        relativo = (giros[ib] * giros[ia].inv()).as_matrix()
        errores = _error(a, b, relativo, focales[ia], focales[ib], centro)
        logs = x.reshape(n, 4)[:, 3]
        # El móvil casi no cambia de focal: solo se admiten variaciones pequeñas y suaves.
        fijos = [x[:3] * 1e4, (logs - logs.mean()) * 200, np.diff(logs) * 2000]
        return np.concatenate([errores.ravel(), *fijos])

    m = len(a)
    filas, columnas = [], []
    for claves in (ia, ib):
        for eje in range(2):
            for c in range(4):
                filas.append(np.arange(m) * 2 + eje)
                columnas.append(claves * 4 + c)
    base = 2 * m
    filas.append(base + np.arange(3))
    columnas.append(np.arange(3))
    filas.append(base + 3 + np.arange(n))
    columnas.append(np.arange(n) * 4 + 3)
    for d in (0, 1):
        filas.append(base + 3 + n + np.arange(n - 1))
        columnas.append((np.arange(n - 1) + d) * 4 + 3)
    filas, columnas = np.concatenate(filas), np.concatenate(columnas)
    patron = coo_matrix((np.ones(len(filas)), (filas, columnas)), (base + 2 * n + 2, 4 * n))
    solucion = least_squares(
        residuos, np.zeros(4 * n), jac_sparsity=patron, loss="soft_l1", x_scale="jac", max_nfev=30
    )
    return separar(solucion.x)


def estimar_giro(
    info: InfoVideo, mascaras: Callable[[int], np.ndarray] | None = None
) -> GiroCamara:
    """Rotación y focal de cada fotograma.

    `mascaras` devuelve, para un índice de fotograma, los píxeles que hay que ignorar.
    """
    claves = fotogramas_clave(info.timestamps)
    escala = ANCHO_ANALISIS / info.ancho
    centro = np.array([info.ancho, info.alto]) * escala / 2
    parejas = _emparejar(info, claves, mascaras, escala)
    n = len(claves)
    if n < 2 or len({p.i for p in parejas} | {p.j for p in parejas}) < n / 2:
        raise ErrorCamara(
            "No se puede seguir el movimiento de la cámara: el fondo no tiene detalle suficiente "
            "o la imagen sale movida."
        )
    giros, focales = _ajustar(parejas, n, centro)

    errores, coincidencia = [[] for _ in range(n)], [[] for _ in range(n)]
    camina = np.zeros(n, bool)
    for p in parejas:
        relativo = (giros[p.j] * giros[p.i].inv()).as_matrix()
        e = _error(*p.buenas, relativo, focales[p.i], focales[p.j], centro)
        e_todas = _error(*p.todas, relativo, focales[p.i], focales[p.j], centro)
        e_todas = np.linalg.norm(e_todas, axis=1)
        for k in (p.i, p.j):
            errores[k].append(np.median(np.linalg.norm(e, axis=1)))
            coincidencia[k].append(np.mean(e_todas < 3))
        suelo = p.todas[0][:, 1] > 1.1 * centro[1]
        if p.j == p.i + 1 and suelo.sum() >= PUNTOS_SUELO:
            if np.mean(e_todas[suelo] < ERROR_SUELO) < COINCIDENCIA_MINIMA:
                camina[[p.i, p.j]] = True
    residuo = np.array([np.median(e) if e else np.inf for e in errores])
    acuerdo = np.array([np.median(c) if c else 0.0 for c in coincidencia])
    buena = (residuo <= RESIDUO_MAXIMO) & (acuerdo >= COINCIDENCIA_MINIMA) & ~camina

    marcas = info.timestamps[claves]
    tiempos = np.clip(info.timestamps, marcas[0], marcas[-1])
    siguiente = np.clip(np.searchsorted(marcas, tiempos), 1, n - 1)
    fiable = buena[siguiente] & buena[siguiente - 1]
    if np.mean(fiable) < 0.5:
        raise ErrorCamara(
            "No se puede seguir el movimiento de la cámara en la mayor parte del vídeo: hay que "
            "grabar girando desde un punto fijo, sin caminar."
        )
    rotaciones = Slerp(marcas, giros)(tiempos)
    return GiroCamara(
        rotaciones=(rotaciones * rotaciones[0].inv()).as_matrix(),
        focales=np.interp(tiempos, marcas, focales) / escala,
        residuos=np.maximum(residuo[siguiente], residuo[siguiente - 1]),
        fiable=fiable,
    )
