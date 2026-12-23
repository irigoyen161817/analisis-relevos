"""Pista y cámara ideales: de metros a píxel y al revés.

El origen del mundo es el suelo bajo la cámara, con z hacia arriba e y hacia el punto más
cercano de la línea de referencia. Sobre la pista, `u` es la longitud de arco de esa línea
(0 en el punto más cercano) y `v` la separación lateral, positiva al alejarse de la cámara.
"""

from dataclasses import dataclass

import numpy as np

ANCHO_CALLE = 1.22


@dataclass(frozen=True)
class _Tramo:
    """Arco de curvatura constante que arranca en `origen` con rumbo `rumbo` cuando u = u0."""

    origen: tuple[float, float]
    rumbo: float
    u0: float
    curvatura: float

    def rumbo_en(self, u):
        return self.rumbo + self.curvatura * (u - self.u0)

    def punto(self, u, v) -> np.ndarray:
        largo = u - self.u0
        mitad = self.curvatura * largo / 2
        cuerda = largo * np.sinc(mitad / np.pi)
        direccion = self.rumbo + mitad
        fin = self.rumbo_en(u)
        x = self.origen[0] + cuerda * np.cos(direccion) - v * np.sin(fin)
        y = self.origen[1] + cuerda * np.sin(direccion) + v * np.cos(fin)
        return np.stack([x, y], axis=-1)

    def inversa(self, xy) -> tuple[np.ndarray, np.ndarray]:
        dx, dy = xy[..., 0] - self.origen[0], xy[..., 1] - self.origen[1]
        coseno, seno = np.cos(self.rumbo), np.sin(self.rumbo)
        a, b = dx * coseno + dy * seno, -dx * seno + dy * coseno
        k = self.curvatura
        # Fórmula sin dividir por la curvatura, estable cuando el arco es casi una recta.
        p, q = k * a, 1 - k * b
        radio = np.hypot(p, q)
        v = (2 * b - k * (a**2 + b**2)) / (1 + radio)
        if abs(k) < 1e-9:
            return self.u0 + a, v
        return self.u0 + np.arctan2(p, q) / k, v


@dataclass(frozen=True)
class FormaPista:
    distancia: float
    """Metros de la cámara a la línea de referencia."""
    curvatura: float
    """En 1/m; positiva si el centro de la curva está al otro lado de la línea."""
    transicion: float | None = None
    """`u` donde se juntan curva y recta; None si toda la pista tiene la misma curvatura."""
    recta_despues: bool = True

    def _tramos(self) -> tuple[_Tramo, _Tramo | None]:
        """Tramo anterior y posterior a la transición."""
        base = (0.0, self.distancia)
        if self.transicion is None:
            return _Tramo(base, 0.0, 0.0, self.curvatura), None
        antes, despues = (self.curvatura, 0.0) if self.recta_despues else (0.0, self.curvatura)
        t = self.transicion
        central = _Tramo(base, 0.0, 0.0, antes if t > 0 else despues)
        union = tuple(central.punto(t, 0.0))
        otro = _Tramo(union, central.rumbo_en(t), t, despues if t > 0 else antes)
        return (central, otro) if t > 0 else (otro, central)

    def a_mundo(self, uv: np.ndarray) -> np.ndarray:
        uv = np.asarray(uv, float)
        u, v = uv[..., 0], uv[..., 1]
        antes, despues = self._tramos()
        if despues is None:
            return antes.punto(u, v)
        return np.where((u < self.transicion)[..., None], antes.punto(u, v), despues.punto(u, v))

    def a_pista(self, xy: np.ndarray) -> np.ndarray:
        xy = np.asarray(xy, float)
        antes, despues = self._tramos()
        ua, va = antes.inversa(xy)
        if despues is None:
            return np.stack([ua, va], axis=-1)
        ud, vd = despues.inversa(xy)
        # Lejos de la pista pueden valer los dos tramos: gana el más cercano.
        usar_antes = (ua < self.transicion) & ((ud < self.transicion) | (abs(va) < abs(vd)))
        return np.stack([np.where(usar_antes, ua, ud), np.where(usar_antes, va, vd)], axis=-1)

    def rumbo(self, u: np.ndarray) -> np.ndarray:
        """Ángulo de la tangente de la pista respecto al eje x."""
        antes, despues = self._tramos()
        if despues is None:
            return antes.rumbo_en(u)
        return np.where(u < self.transicion, antes.rumbo_en(u), despues.rumbo_en(u))

    def longitud(self, u0: float, u1: float, v: float) -> float:
        """Metros recorridos de u0 a u1 a una separación v constante."""
        return float((u1 - u0) - v * (self.rumbo(np.array(u1)) - self.rumbo(np.array(u0))))


def rotacion_mirando(rumbo: float, inclinacion: float, alabeo: float) -> np.ndarray:
    """Rotación mundo -> cámara, en radianes.

    Con todo a cero la cámara mira hacia +y. El rumbo positivo gira a la derecha y la
    inclinación positiva, hacia arriba.
    """
    frente = np.array(
        [
            np.sin(rumbo) * np.cos(inclinacion),
            np.cos(rumbo) * np.cos(inclinacion),
            np.sin(inclinacion),
        ]
    )
    derecha = np.array([np.cos(rumbo), -np.sin(rumbo), 0.0])
    abajo = np.cross(frente, derecha)
    c, s = np.cos(alabeo), np.sin(alabeo)
    return np.array([c * derecha + s * abajo, -s * derecha + c * abajo, frente])


@dataclass(frozen=True)
class Camara:
    altura: float
    rotacion: np.ndarray
    """Mundo -> cámara, con x a la derecha, y hacia abajo y z al frente."""
    focal: float
    centro: tuple[float, float]

    def proyectar(self, xyz: np.ndarray) -> np.ndarray:
        """Píxel de cada punto del mundo; NaN si queda detrás de la cámara."""
        p = (np.asarray(xyz, float) - [0.0, 0.0, self.altura]) @ self.rotacion.T
        z = np.where(p[..., 2:] > 1e-6, p[..., 2:], np.nan)
        return self.focal * p[..., :2] / z + np.asarray(self.centro)

    def al_suelo(self, px: np.ndarray) -> np.ndarray:
        """Punto del suelo que se ve en cada píxel; NaN en el horizonte y por encima."""
        px = np.asarray(px, float)
        plano = (px - np.asarray(self.centro)) / self.focal
        rayo = np.concatenate([plano, np.ones_like(plano[..., :1])], axis=-1) @ self.rotacion
        z = np.where(rayo[..., 2:] < -1e-9, rayo[..., 2:], np.nan)
        return -self.altura * rayo[..., :2] / z
