"""Lo que un vídeo daría al encajar un plano, calculado sin dibujar ni leer imágenes."""

from dataclasses import dataclass

import numpy as np
from scipy.spatial.transform import Rotation

from relevos.camara import GiroCamara
from relevos.conocidas import PistaConocida
from relevos.geometria import Camara, rotacion_mirando
from relevos.lineas import PuntosLinea

TAMANO = (1280, 720)
FOCAL = 1150.0
RUIDO = 0.4
PERALTE = 0.007
# Fotogramas de vídeo entre dos de los que se usan.
CADA = 3
SALTOS = (1, 2, 4)
LINEAS_POR_FOTOGRAMA = 400
AZAR_POR_FOTOGRAMA = 60
PISTA, CESPED, CIELO = (142, 128, 122), (60, 110, 80), (230, 190, 150)
TINTAS = {"amarillo": (40, 200, 235), "blanco": (235, 235, 235)}


@dataclass
class Toma:
    plano: PistaConocida
    s: float
    v: float
    giro: GiroCamara
    puntos: dict[int, PuntosLinea]
    parejas: np.ndarray
    camaras: list[Camara]
    """Las verdaderas, una por fotograma de vídeo, en los ejes de quien graba."""
    tamano: tuple[int, int]

    def a_local(self, xy) -> np.ndarray:
        """Del mundo del plano al de quien graba: x a la derecha e y hacia la pista."""
        origen, derecha, frente = _ejes(self.plano, self.s, self.v)
        salto = np.asarray(xy) - origen
        return np.stack([salto @ derecha, salto @ frente], axis=-1)

    def ver(self, fotograma: int, s, v) -> np.ndarray:
        """Píxel en el que se ve un punto del plano; NaN fuera de la imagen."""
        s, v = np.broadcast_arrays(np.asarray(s, float), np.asarray(v, float))
        xy = self.a_local(self.plano.a_mundo(s, v))
        return _ver(self.camaras[fotograma], xy, _alto(self.plano, v), self.tamano)


def _ejes(plano, s, v):
    origen = plano.a_mundo(s, v)
    fuera = plano.a_mundo(s, v + 1.0) - origen
    frente = -fuera if v > 0 else fuera
    return origen, np.array([frente[1], -frente[0]]), frente


def _alto(plano, v):
    return PERALTE * np.clip(v, 0, plano.calles * plano.ancho_calle)


def _ver(camara, xy, alto, tamano):
    px = camara.proyectar(np.concatenate([xy, np.asarray(alto)[..., None]], axis=-1))
    with np.errstate(invalid="ignore"):
        dentro = ((px > 1) & (px < np.array(tamano) - 2)).all(-1)
    return np.where(dentro[..., None], px, np.nan)


def _puntos_de_linea(toma: Toma, fotograma: int, rng) -> PuntosLinea:
    s = toma.s + np.arange(-40, 40, 0.05)
    px, direccion = [], []
    for linea in range(toma.plano.calles + 1):
        v = linea * toma.plano.ancho_calle
        aqui, delante = toma.ver(fotograma, s, v), toma.ver(fotograma, s + 0.02, v)
        lejos = np.linalg.norm(toma.a_local(toma.plano.a_mundo(s, np.full(len(s), v))), axis=1)
        vale = np.isfinite(aqui).all(1) & np.isfinite(delante).all(1) & (lejos < 35)
        aqui, delante = aqui[vale], delante[vale]
        # Un punto por celda de la imagen, como el detector.
        _, unicos = np.unique((aqui // 8).astype(int), axis=0, return_index=True)
        paso = (delante - aqui)[unicos]
        px.append(aqui[unicos])
        direccion.append(paso / np.linalg.norm(paso, axis=1, keepdims=True))
    px, direccion = np.concatenate(px), np.concatenate(direccion)
    elegidos = rng.permutation(len(px))[:LINEAS_POR_FOTOGRAMA]
    px, direccion = px[elegidos] + rng.normal(0, RUIDO, (len(elegidos), 2)), direccion[elegidos]
    angulo = rng.uniform(0, np.pi, AZAR_POR_FOTOGRAMA)
    return PuntosLinea(
        np.concatenate([px, rng.uniform((0, 0), toma.tamano, (AZAR_POR_FOTOGRAMA, 2))]),
        np.concatenate([direccion, np.column_stack([np.cos(angulo), np.sin(angulo)])]),
    )


def _parejas(toma: Toma, fotogramas, rng) -> np.ndarray:
    angulo = rng.uniform(-np.pi, np.pi, 6000)
    lejos = np.append(rng.uniform(2, 12, 3000), np.full(3000, 80.0))
    xy = np.column_stack([lejos * np.sin(angulo), lejos * np.cos(angulo)])
    origen, derecha, frente = _ejes(toma.plano, toma.s, toma.v)
    _, v = toma.plano.a_calles(origen + xy[:, :1] * derecha + xy[:, 1:] * frente)
    alto = np.where(lejos < 80, _alto(toma.plano, v), rng.uniform(0, 25, 6000))
    vistos = [_ver(toma.camaras[i], xy, alto, toma.tamano) for i in fotogramas]
    juntas = []
    for a in range(len(fotogramas)):
        for b in (a + salto for salto in SALTOS if a + salto < len(fotogramas)):
            los_dos = np.column_stack([vistos[a], vistos[b]])
            los_dos = los_dos[np.isfinite(los_dos).all(1)]
            los_dos += rng.normal(0, RUIDO, los_dos.shape)
            numeros = np.tile([fotogramas[a], fotogramas[b]], (len(los_dos), 1))
            juntas.append(np.column_stack([los_dos, numeros]))
    return np.concatenate(juntas)


def toma_plano(
    plano: PistaConocida,
    s: float,
    v: float,
    *,
    giro=100,
    n=30,
    altura=1.65,
    distorsion=0.0,
    brazo=0.3,
    camina=0.0,
    torcido=0.0,
    semilla=3,
) -> Toma:
    """Toma de `n` fotogramas desde el punto (s, v), girando `giro` grados con los atletas.

    `camina` son los metros que se desplaza quien graba y `torcido`, los grados que se desvía el
    giro calculado con el fondo.
    """
    rng = np.random.default_rng(semilla)
    t = np.linspace(0, 1, CADA * (n - 1) + 1)
    lado = 1 if v > 0 else -1
    rumbos = np.radians(giro) * (t - 0.5) * lado
    inclinaciones = np.radians(-5 + 0.5 * np.sin(9 * t))
    alabeos = np.radians(0.5 + 0.4 * np.sin(7 * t + 1))
    centro = (TAMANO[0] / 2, TAMANO[1] / 2)
    camaras = []
    for k, angulos in enumerate(zip(rumbos, inclinaciones, alabeos, strict=True)):
        frente = np.array([np.sin(rumbos[k]), np.cos(rumbos[k])])
        posicion = brazo * frente + camina * (t[k] - 0.5) * np.array([0.8, 0.6])
        camaras.append(
            Camara(altura, rotacion_mirando(*angulos), FOCAL, centro, tuple(posicion), distorsion)
        )
    desvio = np.radians(torcido) * np.column_stack([0.3 * np.sin(4 * t), 0.3 * t, t])
    rotaciones = np.array([c.rotacion for c in camaras])
    rotaciones = rotaciones @ Rotation.from_rotvec(desvio).as_matrix()
    calculado = GiroCamara(
        rotaciones=rotaciones @ rotaciones[0].T,
        focales=np.full(len(t), FOCAL),
        residuos=np.zeros(len(t)),
        fiable=np.ones(len(t), bool),
    )
    toma = Toma(plano, s, v, calculado, {}, np.zeros((0, 6)), camaras, TAMANO)
    fotogramas = np.arange(0, len(t), CADA)
    toma.puntos = {int(i): _puntos_de_linea(toma, i, rng) for i in fotogramas}
    toma.parejas = _parejas(toma, fotogramas, rng)
    return toma


def pintar(toma: Toma, posta: int, colores=("amarillo", "blanco", "amarillo"), plano=None):
    """Fotogramas de la toma con la pista, sus líneas y las marcas de una posta.

    `plano` es el de las marcas, si no son las que tocan en la pista de la toma.
    """
    pista = toma.plano
    marcas = [
        (calle, (plano or pista).marca(calle, posta, n), TINTAS[color])
        for calle in range(1, pista.calles + 1)
        for n, color in enumerate(colores)
    ]
    ancho, alto = toma.tamano
    px = np.stack(np.meshgrid(np.arange(ancho), np.arange(alto)), axis=-1).astype(float)
    origen, derecha, frente = _ejes(pista, toma.s, toma.v)
    rng = np.random.default_rng(0)
    imagenes = {}
    for i in toma.puntos:
        camara = toma.camaras[i]
        imagen = np.full((alto, ancho, 3), CIELO, np.float32)
        llano = camara.al_suelo(px) - camara.posicion
        lejos = np.linalg.norm(llano, axis=-1)
        suelo = lejos < 60
        llano = llano[suelo]
        xy = llano
        for _ in range(3):
            v = pista.separacion(origen + (xy + camara.posicion) @ np.array([derecha, frente]))
            xy = llano * (1 - _alto(pista, v) / camara.altura)[:, None]
        s, v = pista.a_calles(origen + (xy + camara.posicion) @ np.array([derecha, frente]))
        # Tamaño de un píxel en el suelo: sin él, las líneas lejanas saldrían a trozos.
        huella = lejos[suelo] ** 2 / camara.altura / camara.focal
        color = np.empty((len(s), 3), np.float32)
        color[:] = CESPED
        color[(v > -0.3) & (v < pista.calles * pista.ancho_calle + 0.3)] = PISTA

        def raya(distancia, grueso, tinta, donde, huella=huella, color=color):
            parte = np.clip((grueso / 2 + huella / 2 - abs(distancia)) / huella, 0, 1) * donde
            color += parte[:, None] * (np.array(tinta) - color)

        for calle, sitio, tinta in marcas:
            fuera = abs(v - (calle - 0.5) * pista.ancho_calle)
            salto = (s - sitio + pista.vuelta / 2) % pista.vuelta - pista.vuelta / 2
            raya(salto, 0.06, tinta, (fuera < 0.55) & (abs(salto) < 1))
        for linea in range(pista.calles + 1):
            raya(v - linea * pista.ancho_calle, 0.05, TINTAS["blanco"], True)
        imagen[suelo] = color
        imagen += rng.normal(0, 3, imagen.shape)
        imagenes[i] = np.clip(imagen, 0, 255).astype(np.uint8)
    return imagenes
