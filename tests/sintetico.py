"""Vídeos de una pista dibujada, vista por una cámara virtual de posición conocida."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import brentq

from relevos.geometria import ANCHO_CALLE, Camara, FormaPista, rotacion_mirando

ALTURA = 1.6
FOCAL = 1000.0
CALLES = 6
# El mapa de cada fotograma se calcula cada PASO píxeles y se interpola.
PASO = 8
AMPLIAR = np.float32([[PASO, 0, 0], [0, PASO, 0]])
ZONA = 30.0
RADIO_FONDO = 60.0
BLANCO = (235, 235, 235)
AMARILLO = (40, 200, 235)
CESPED = (60, 110, 80)
CIELO = (230, 190, 150)


@dataclass
class Escena:
    ruta: Path
    forma: FormaPista
    camaras: list[Camara]
    zonas: dict[int, tuple[float, float, float]]
    """Inicio, línea central y fin de la zona de cada calle, en u."""
    calle: int
    """Calle por la que corren los atletas."""


def mixta(distancia, curvatura, transicion=None, recta_despues=True) -> FormaPista:
    """Pista de una sola curvatura, o curva y recta que se juntan en `transicion`."""
    if transicion is None:
        return FormaPista(distancia, (curvatura,))
    orden = (curvatura, 0.0) if recta_despues else (0.0, curvatura)
    return FormaPista(distancia, orden, (transicion,))


def separacion_de_medida(forma: FormaPista, calle: int) -> float:
    """v a la que se mide la longitud de una calle: a 20 cm de su línea interior."""
    if forma.lado_interior() > 0:
        return (calle + 1) * ANCHO_CALLE - 0.20
    return calle * ANCHO_CALLE + 0.20


def avanzar(forma: FormaPista, u: float, metros: float, v: float) -> float:
    """u al que se llega recorriendo `metros` por la pista a una separación v."""
    lado = 2 * abs(metros) + 1
    return brentq(lambda w: forma.longitud(u, w, v) - metros, u - lado, u + lado)


def zonas_de(forma: FormaPista, centro=5.0, escalon=0.0, sentido=1, largos=(20.0, 10.0)):
    """Inicio, línea central y fin de la zona de cada calle, en u.

    `centro` es el de la calle 2 y `escalon`, lo que se adelanta cada calle.
    """
    zonas = {}
    for calle in range(CALLES):
        v = separacion_de_medida(forma, calle)
        medio = centro + escalon * (calle - 2)
        zonas[calle] = (
            avanzar(forma, medio, -largos[0] * sentido, v),
            medio,
            avanzar(forma, medio, largos[1] * sentido, v),
        )
    return zonas


def _ruido(rng, tamano: int) -> np.ndarray:
    """Textura periódica con detalle grueso y fino, de media 0."""
    total = np.zeros((tamano, tamano), np.float32)
    for paso in (32, 8, 2):
        base = rng.normal(size=(tamano // paso, tamano // paso)).astype(np.float32)
        total += cv2.resize(base, (tamano, tamano), interpolation=cv2.INTER_LINEAR)
    return total / total.std()


def _muestrear(textura, x, y, escala) -> np.ndarray:
    n = textura.shape[0]
    return textura[(y * escala).astype(np.int64) % n, (x * escala).astype(np.int64) % n]


class _Mundo:
    def __init__(self, forma, zonas, color_pista, lineas, color_zona, ajenas, semilla=0):
        rng = np.random.default_rng(semilla)
        self.forma, self.zonas = forma, zonas
        self.color_pista, self.lineas = color_pista, lineas
        self.marcas = [
            (calle, u, BLANCO if i == 1 else color_zona)
            for calle, limites in zonas.items()
            for i, u in enumerate(limites)
        ]
        self.marcas += [(calle, u, BLANCO) for calle, u in ajenas]
        self.ruido = _ruido(rng, 1024)
        self.fondo = np.repeat(rng.integers(40, 220, (64, 512, 3)), 1, axis=0).astype(np.float32)

    def color(self, rayos: np.ndarray, origen: tuple[float, float], px_rad: float) -> np.ndarray:
        """Color que se ve desde `origen` (a ALTURA del suelo) en cada dirección."""
        color = np.empty(rayos.shape, np.float32)
        color[:] = CIELO
        horizontal = np.hypot(rayos[..., 0], rayos[..., 1])
        dx, dy = rayos[..., 0] / horizontal, rayos[..., 1] / horizontal
        proy = origen[0] * dx + origen[1] * dy
        lejos = -proy + np.sqrt(proy**2 - (origen[0] ** 2 + origen[1] ** 2) + RADIO_FONDO**2)
        z = ALTURA + rayos[..., 2] / horizontal * lejos

        pared = (z >= 0) & (z < 14)
        angulo = np.arctan2(origen[0] + lejos * dx, origen[1] + lejos * dy)[pared] * RADIO_FONDO
        ladrillo = self.fondo[(z[pared] * 1.5).astype(int) % 64, (angulo * 0.8).astype(int) % 512]
        grano = _muestrear(self.ruido, angulo, z[pared], 6)[:, None]
        color[pared] = ladrillo + 12 * grano

        suelo = z < 0
        r = ALTURA * horizontal[suelo] / -rayos[..., 2][suelo]
        xy = np.stack([origen[0] + r * dx[suelo], origen[1] + r * dy[suelo]], axis=-1)
        color[suelo] = self._suelo(xy, r, np.arctan2(dy[suelo], dx[suelo]), px_rad)
        return np.clip(color, 0, 255)

    def _suelo(self, xy, r, direccion, px_rad) -> np.ndarray:
        uv = self.forma.a_pista(xy)
        u, v = uv[:, 0], uv[:, 1]
        color = np.empty((len(xy), 3), np.float32)
        color[:] = CESPED
        color[(v > -0.4) & (v < CALLES * ANCHO_CALLE + 0.4)] = self.color_pista
        color += 16 * _muestrear(self.ruido, xy[:, 0], xy[:, 1], 12)[:, None]
        if not self.lineas:
            return color
        # Tamaño en el suelo de un píxel, a lo largo y a lo ancho: sin él las líneas lejanas
        # saldrían a trozos.
        fondo, lado = r**2 / ALTURA / px_rad, r / px_rad
        angulo = direccion - self.forma.rumbo(u)
        huella_u = np.hypot(fondo * np.cos(angulo), lado * np.sin(angulo))
        huella_v = np.hypot(fondo * np.sin(angulo), lado * np.cos(angulo))

        def pintar(distancia, ancho, huella, tinta, donde):
            solape = np.minimum(distancia + huella / 2, ancho / 2) - np.maximum(
                distancia - huella / 2, -ancho / 2
            )
            parte = np.clip(solape / huella, 0, 1)[donde, None]
            color[donde] = color[donde] * (1 - parte) + np.array(tinta) * parte

        for calle, marca, tinta in self.marcas:
            en_calle = abs(v - (calle + 0.5) * ANCHO_CALLE) < 0.55
            pintar(u - marca, 0.06, huella_u, tinta, en_calle & (abs(u - marca) < 1))
        for k in range(CALLES + 1):
            cerca = abs(v - k * ANCHO_CALLE) < 0.6
            pintar(v - k * ANCHO_CALLE, 0.05, huella_v, BLANCO, cerca)
        return color


def _panorama(mundo: _Mundo, medio_giro: float, px_rad: float = 1100.0):
    """Todo lo que se ve desde el origen, en coordenadas (rumbo, inclinación)."""
    rumbos = np.arange(-medio_giro, medio_giro, 1 / px_rad)
    alturas = np.arange(0.45, -0.60, -1 / px_rad)
    imagen = np.empty((len(alturas), len(rumbos), 3), np.uint8)
    for i in range(0, len(alturas), 200):
        rumbo, altura = np.meshgrid(rumbos, alturas[i : i + 200])
        rayos = np.stack(
            [np.sin(rumbo) * np.cos(altura), np.cos(rumbo) * np.cos(altura), np.sin(altura)], -1
        )
        imagen[i : i + 200] = mundo.color(rayos, (0.0, 0.0), px_rad)
    return imagen, rumbos[0], alturas[0], px_rad


def _rayos(camara: Camara, tamano, paso: int = 1) -> np.ndarray:
    ancho, alto = tamano
    x, y = np.meshgrid(np.arange(0, ancho + paso, paso), np.arange(0, alto + paso, paso))
    plano = np.stack([x - camara.centro[0], y - camara.centro[1]], -1) / camara.focal
    rayos = np.concatenate([plano, np.ones_like(plano[..., :1])], -1) @ camara.rotacion
    return rayos / np.linalg.norm(rayos, axis=-1, keepdims=True)


def _dibujar_atleta(imagen, camara, forma, u, v, color):
    pie = forma.a_mundo(np.array([u, v]))
    franjas = np.linspace(0, 1.8, 7)
    lado = np.array([0.35, 0.0])
    for i, (z0, z1) in enumerate(zip(franjas[:-1], franjas[1:], strict=True)):
        a, b = pie - lado, pie + lado
        px = camara.proyectar(np.array([(*a, z0), (*b, z0), (*b, z1), (*a, z1)]))
        if np.isfinite(px).all():
            tono = tuple(int(c * (0.4 + 0.6 * (i % 2))) for c in color)
            cv2.fillConvexPoly(imagen, np.round(px).astype(np.int32), tono)


def crear_escena(
    ruta,
    *,
    curvatura=1 / 40,
    transicion=None,
    distancia=6.0,
    color_pista=(150, 110, 70),
    giro_grados=70,
    fps=60,
    segundos=2.0,
    tamano=(1280, 720),
    atletas=False,
    desplazamiento=0.0,
    camina_desde=0.0,
    lineas=True,
    zonas=True,
    escalon=0.0,
    centro=5.0,
    sentido=1,
    color_zona=AMARILLO,
    ajenas=(),
    recta_despues=True,
    largos=(20.0, 10.0),
    pintadas=None,
) -> Escena:
    """`pintadas` son las marcas que se dibujan en cada calle, si no son las de la zona real."""
    ruta = Path(ruta)
    rng = np.random.default_rng(1)
    forma = mixta(distancia, curvatura, transicion, recta_despues)
    limites = zonas_de(forma, centro, escalon, sentido, largos)
    dibujadas = (pintadas or limites) if zonas else {}
    mundo = _Mundo(forma, dibujadas, color_pista, lineas, color_zona, ajenas)
    n = round(fps * segundos)
    t = np.linspace(0, 1, n)
    suave = t * t * (3 - 2 * t)
    # Quien graba sigue a los atletas.
    rumbos = np.radians(giro_grados) * (suave - 0.5) * sentido
    inclinaciones = np.radians(-4 + 0.4 * np.sin(9 * t))
    alabeos = np.radians(0.5 + 0.4 * np.sin(7 * t + 1))
    centro = (tamano[0] / 2, tamano[1] / 2)
    camaras = [
        Camara(ALTURA, rotacion_mirando(*angulos), FOCAL * tamano[0] / 1280, centro)
        for angulos in zip(rumbos, inclinaciones, alabeos, strict=True)
    ]

    pano = None if desplazamiento else _panorama(mundo, np.radians(giro_grados / 2 + 42))
    ruidos = rng.normal(0, 2, (4, tamano[1], tamano[0], 1)).astype(np.float32)
    escritor = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), fps, tamano)
    assert escritor.isOpened()
    calle = 2
    for i, camara in enumerate(camaras):
        if pano is None:
            chico = (tamano[0] // 2, tamano[1] // 2)
            media = Camara(ALTURA, camara.rotacion, camara.focal / 2, (chico[0] / 2, chico[1] / 2))
            avance = max(t[i] - camina_desde, 0) / (1 - camina_desde)
            origen = (desplazamiento * (avance - 0.5), 0.0)
            rayos = _rayos(media, chico)[: chico[1], : chico[0]]
            imagen = mundo.color(rayos, origen, media.focal).astype(np.uint8)
            imagen = cv2.resize(imagen, tamano, interpolation=cv2.INTER_LINEAR)
        else:
            foto, rumbo0, altura0, px_rad = pano
            rayos = _rayos(camara, tamano, PASO)
            x = (np.arctan2(rayos[..., 0], rayos[..., 1]) - rumbo0) * px_rad
            y = (altura0 - np.arcsin(rayos[..., 2])) * px_rad
            mapa = np.stack([x, y], -1).astype(np.float32)
            mapa = cv2.warpAffine(mapa, AMPLIAR, tamano)
            imagen = cv2.remap(foto, mapa, None, cv2.INTER_LINEAR)
        if atletas:
            v = (calle + 0.5) * ANCHO_CALLE
            _dibujar_atleta(imagen, camara, forma, (-18 + 34 * t[i]) * sentido, v, (60, 60, 220))
            _dibujar_atleta(imagen, camara, forma, (-13 + 31 * t[i]) * sentido, v, (200, 80, 30))
        escritor.write(np.clip(imagen + ruidos[i % 4], 0, 255).astype(np.uint8))
    escritor.release()
    return Escena(ruta, forma, camaras, limites if zonas else {}, calle)
