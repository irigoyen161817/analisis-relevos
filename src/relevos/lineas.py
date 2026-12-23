"""Puntos de las líneas pintadas que se ven en un fotograma."""

from dataclasses import dataclass

import cv2
import numpy as np
from scipy.spatial import cKDTree

ANCHO_ANALISIS = 1920
ESCALAS = (1.0, 2.0, 4.0, 7.0)
CONTRASTE_MINIMO = 4.0
# Una línea separa dos trozos de la misma pista; un bordillo, pista y césped.
DIFERENCIA_LADOS = 15.0
SEPARACION = 8
PUNTOS_MAXIMOS = 1500
# Un punto suelto no es una línea: tiene que continuar por los dos lados.
ALCANCE_APOYO = 45
APOYOS_POR_LADO = 3


@dataclass
class PuntosLinea:
    px: np.ndarray
    """Centro de la línea, en píxeles de la imagen original."""
    direccion: np.ndarray
    """Vector unitario a lo largo de la línea."""


def _crestas(luz: np.ndarray, escala: float):
    """Centros de las franjas claras de ancho parecido a `escala` (método de Steger)."""
    suave = cv2.GaussianBlur(luz, (0, 0), escala)
    gx = cv2.Sobel(suave, cv2.CV_32F, 1, 0, ksize=3) / 8
    gy = cv2.Sobel(suave, cv2.CV_32F, 0, 1, ksize=3) / 8
    gxx = cv2.Sobel(suave, cv2.CV_32F, 2, 0, ksize=3) / 4
    gyy = cv2.Sobel(suave, cv2.CV_32F, 0, 2, ksize=3) / 4
    gxy = cv2.Sobel(suave, cv2.CV_32F, 1, 1, ksize=3) / 4
    media, mitad = (gxx + gyy) / 2, (gxx - gyy) / 2
    raiz = np.hypot(mitad, gxy)
    fuerza = -(media - raiz) * escala**2
    y, x = np.nonzero((fuerza > CONTRASTE_MINIMO) & (abs(media + raiz) < 0.4 * abs(media - raiz)))
    menor = (media - raiz)[y, x]
    angulo = 0.5 * np.arctan2(gxy[y, x], mitad[y, x]) + np.pi / 2
    normal = np.stack([np.cos(angulo), np.sin(angulo)], axis=-1)
    avance = -(gx[y, x] * normal[:, 0] + gy[y, x] * normal[:, 1]) / menor
    centrado = abs(avance) <= 0.6
    puntos = np.stack([x, y], axis=-1)[centrado] + (avance[:, None] * normal)[centrado]
    return puntos, normal[centrado], fuerza[y, x][centrado]


def _color_en(imagen: np.ndarray, puntos: np.ndarray) -> np.ndarray:
    alto, ancho = imagen.shape[:2]
    x = np.clip(np.round(puntos[:, 0]).astype(int), 0, ancho - 1)
    y = np.clip(np.round(puntos[:, 1]).astype(int), 0, alto - 1)
    return imagen[y, x]


def _con_continuidad(puntos: np.ndarray, normales: np.ndarray) -> np.ndarray:
    """Puntos que tienen otros alineados delante y detrás."""
    if len(puntos) == 0:
        return np.zeros(0, bool)
    pares = cKDTree(puntos).query_pairs(ALCANCE_APOYO, output_type="ndarray")
    i, j = np.concatenate([pares, pares[:, ::-1]]).T
    salto = puntos[j] - puntos[i]
    lejos = np.hypot(salto[:, 0], salto[:, 1])
    fuera = abs(np.sum(salto * normales[i], axis=1))
    paralelos = abs(np.sum(normales[i] * normales[j], axis=1)) > np.cos(np.radians(10))
    alineado = paralelos & (fuera < 0.8 + 0.03 * lejos)
    delante = salto[:, 0] * -normales[i, 1] + salto[:, 1] * normales[i, 0] > 0
    n = len(puntos)
    antes = np.bincount(i[alineado & ~delante], minlength=n)
    despues = np.bincount(i[alineado & delante], minlength=n)
    return (antes >= APOYOS_POR_LADO) & (despues >= APOYOS_POR_LADO)


def detectar_puntos(imagen: np.ndarray, ignorar: np.ndarray | None = None) -> PuntosLinea:
    """Busca franjas claras y finas con el mismo color a los dos lados.

    `ignorar` marca los píxeles que no se miran, por ejemplo los atletas.
    """
    reduccion = min(1.0, ANCHO_ANALISIS / imagen.shape[1])
    if reduccion < 1:
        imagen = cv2.resize(imagen, None, fx=reduccion, fy=reduccion, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(imagen.astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    luz = lab[..., 0] * 2.55
    lados = cv2.GaussianBlur(lab, (0, 0), 1.0)

    puntos, normales, fuerzas = [], [], []
    for escala in ESCALAS:
        p, n, f = _crestas(luz, escala)
        margen = (2.5 * escala + 1.5) * n
        centro, uno, otro = (_color_en(lados, q) for q in (p, p + margen, p - margen))
        parecidos = np.linalg.norm(uno - otro, axis=1) < DIFERENCIA_LADOS
        clara = centro[:, 0] > np.maximum(uno[:, 0], otro[:, 0]) + 1.0
        valido = parecidos & clara
        puntos.append(p[valido])
        normales.append(n[valido])
        fuerzas.append(f[valido])
    puntos, normales = np.concatenate(puntos), np.concatenate(normales)
    fuerzas = np.concatenate(fuerzas)

    if ignorar is not None and len(puntos):
        mascara = cv2.resize(
            ignorar.astype(np.uint8), lab.shape[1::-1], interpolation=cv2.INTER_NEAREST
        )
        mascara = cv2.dilate(mascara, np.ones((7, 7), np.uint8))
        libre = _color_en(mascara, puntos) == 0
        puntos, normales, fuerzas = puntos[libre], normales[libre], fuerzas[libre]

    # El punto más marcado de cada celda, para que las líneas gruesas no cuenten de más.
    orden = np.argsort(-fuerzas)
    celdas = (puntos[orden] // SEPARACION).astype(np.int64)
    _, primeros = np.unique(celdas[:, 1] * 100_000 + celdas[:, 0], return_index=True)
    elegidos = orden[primeros]
    elegidos = elegidos[_con_continuidad(puntos[elegidos], normales[elegidos])]
    if len(elegidos) > PUNTOS_MAXIMOS:
        elegidos = np.random.default_rng(0).choice(elegidos, PUNTOS_MAXIMOS, replace=False)
    normal = normales[elegidos]
    direccion = np.stack([-normal[:, 1], normal[:, 0]], axis=-1)
    # El centro del píxel (0, 0) de la imagen reducida no cae en el (0, 0) de la original.
    px = (puntos[elegidos] + 0.5) / reduccion - 0.5
    return PuntosLinea(px=px.reshape(-1, 2), direccion=direccion.reshape(-1, 2))
