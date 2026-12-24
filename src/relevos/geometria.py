"""Pista y cámara ideales: de metros a píxel y al revés.

El origen del mundo es el suelo bajo la cámara, con z hacia arriba e y hacia el punto más
cercano de la línea de referencia. Sobre la pista, `u` es la longitud de arco de esa línea
(0 en el punto más cercano) y `v` la separación lateral, positiva al alejarse de la cámara.
"""

from dataclasses import dataclass, replace

import numpy as np

ANCHO_CALLE = 1.22
# Con distorsión, un rayo que se abre más de estas focales no puede caer en la imagen.
APERTURA_MAXIMA = 1.5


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
    """Tramos seguidos de curvatura constante: rectas, arcos y sus combinaciones."""

    distancia: float
    """Metros del origen a la línea de referencia."""
    curvaturas: tuple[float, ...] = (0.0,)
    """Una por tramo, en 1/m; positiva si el centro está al otro lado de la línea."""
    cortes: tuple[float, ...] = ()
    """`u` donde cambia la curvatura, en orden creciente."""
    peralte: float = 0.0
    """Metros que sube el suelo por cada metro de `v`; las pistas caen hacia dentro."""

    def __post_init__(self):
        if len(self.curvaturas) != len(self.cortes) + 1:
            raise ValueError("Hace falta una curvatura más que cortes.")

    def _tramos(self) -> list[_Tramo]:
        central = int(np.searchsorted(self.cortes, 0.0))
        tramos: list[_Tramo] = [None] * len(self.curvaturas)
        tramos[central] = _Tramo((0.0, self.distancia), 0.0, 0.0, self.curvaturas[central])
        for i in range(central + 1, len(tramos)):
            tramos[i] = self._seguir(tramos[i - 1], self.cortes[i - 1], self.curvaturas[i])
        for i in range(central - 1, -1, -1):
            tramos[i] = self._seguir(tramos[i + 1], self.cortes[i], self.curvaturas[i])
        return tramos

    @staticmethod
    def _seguir(tramo: _Tramo, corte: float, curvatura: float) -> _Tramo:
        return _Tramo(tuple(tramo.punto(corte, 0.0)), tramo.rumbo_en(corte), corte, curvatura)

    def a_mundo(self, uv: np.ndarray) -> np.ndarray:
        uv = np.asarray(uv, float)
        u, v = uv[..., 0], uv[..., 1]
        cual = np.searchsorted(self.cortes, u, side="right")
        xy = np.empty(uv.shape)
        for i, tramo in enumerate(self._tramos()):
            aqui = cual == i
            xy[aqui] = tramo.punto(u[aqui], v[aqui])
        return xy

    def a_mundo_con_altura(self, uv: np.ndarray) -> np.ndarray:
        """Los tres ejes: cada punto a la altura que le da el peralte."""
        uv = np.asarray(uv, float)
        return np.concatenate([self.a_mundo(uv), self.peralte * uv[..., 1:]], axis=-1)

    def a_pista(self, xy: np.ndarray) -> np.ndarray:
        xy = np.asarray(xy, float)
        mejor = np.full(xy.shape, np.nan)
        cercania = np.full(xy.shape[:-1], np.inf)
        bordes = [-np.inf, *self.cortes, np.inf]
        for i, tramo in enumerate(self._tramos()):
            u, v = tramo.inversa(xy)
            fuera = np.maximum(bordes[i] - u, 0) + np.maximum(u - bordes[i + 1], 0)
            # Lejos de la pista pueden valer varios tramos: gana el más cercano.
            coste = abs(v) + 1e3 * fuera
            gana = coste < cercania
            mejor[gana] = np.stack([u, v], axis=-1)[gana]
            cercania = np.where(gana, coste, cercania)
        return mejor

    def rumbo(self, u: np.ndarray) -> np.ndarray:
        """Ángulo de la tangente de la pista respecto al eje x."""
        u = np.asarray(u, float)
        cual = np.searchsorted(self.cortes, u, side="right")
        return np.choose(cual, [t.rumbo_en(u) for t in self._tramos()])

    def longitud(self, u0: float, u1: float, v: float) -> float:
        """Metros recorridos de u0 a u1 a una separación v constante."""
        return float((u1 - u0) - v * (self.rumbo(u1) - self.rumbo(u0)))

    def lado_interior(self) -> int:
        """1 si el interior de la curva queda hacia v positivo, -1 si hacia v negativo."""
        return 1 if sum(self.curvaturas) > 0 else -1

    def desplazar(self, v0: float) -> "FormaPista":
        """La misma pista, medida desde la línea de separación v0."""
        # u también cambia de escala: cada tramo se acorta o se alarga según su curvatura.
        cortes = tuple(self.longitud(0.0, c, v0) for c in self.cortes)
        curvaturas = tuple(k / (1 - k * v0) for k in self.curvaturas)
        return FormaPista(self.distancia + v0, curvaturas, cortes, self.peralte)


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
    posicion: tuple[float, float] = (0.0, 0.0)
    distorsion: float = 0.0
    """Lo que se ve a r focales del centro está en la dirección r * (1 + distorsion * r²)."""

    def a_escala(self, escala: float) -> "Camara":
        """La misma cámara para una imagen reducida."""
        centro = tuple((c + 0.5) * escala - 0.5 for c in self.centro)
        return replace(self, focal=self.focal * escala, centro=centro)

    def proyectar(self, xyz: np.ndarray) -> np.ndarray:
        """Píxel de cada punto del mundo; NaN detrás de la cámara o, con distorsión, muy fuera."""
        p = (np.asarray(xyz, float) - [*self.posicion, self.altura]) @ self.rotacion.T
        z = np.where(p[..., 2:] > 1e-6, p[..., 2:], np.nan)
        plano = p[..., :2] / z
        if self.distorsion:
            plano = self._distorsionar(plano)
        return self.focal * plano + np.asarray(self.centro)

    def _distorsionar(self, plano: np.ndarray) -> np.ndarray:
        apertura = np.linalg.norm(plano, axis=-1, keepdims=True)
        maxima = APERTURA_MAXIMA
        if self.distorsion < 0:
            # Más allá, r * (1 + distorsion * r²) deja de crecer y no tiene inversa.
            maxima = min(maxima, 2 / 3 / np.sqrt(-3 * self.distorsion))
        # La vista cenital proyecta millones de puntos y casi todos caen fuera.
        dentro = apertura[..., 0] < maxima
        apertura = apertura[dentro]
        r = apertura
        for _ in range(8):
            fallo = r * (1 + self.distorsion * r**2) - apertura
            paso = fallo / (1 + 3 * self.distorsion * r**2)
            r = r - paso
            if np.all(abs(paso) < 1e-12):
                break
        corregido = np.full(plano.shape, np.nan)
        corregido[dentro] = plano[dentro] / (1 + self.distorsion * r**2)
        return corregido

    def al_suelo(self, px: np.ndarray) -> np.ndarray:
        """Punto del suelo que se ve en cada píxel; NaN en el horizonte y por encima."""
        px = np.asarray(px, float)
        plano = (px - np.asarray(self.centro)) / self.focal
        if self.distorsion:
            plano = plano * (1 + self.distorsion * np.sum(plano**2, axis=-1, keepdims=True))
        rayo = np.concatenate([plano, np.ones_like(plano[..., :1])], axis=-1) @ self.rotacion
        z = np.where(rayo[..., 2:] < -1e-9, rayo[..., 2:], np.nan)
        return np.asarray(self.posicion) - self.altura * rayo[..., :2] / z

    def ver(self, forma: FormaPista, uv: np.ndarray) -> np.ndarray:
        """Píxel en el que se ve cada punto (u, v) de la pista."""
        return self.proyectar(forma.a_mundo_con_altura(uv))

    def a_pista(self, forma: FormaPista, px: np.ndarray) -> np.ndarray:
        """Punto (u, v) de la pista que se ve en cada píxel."""
        posicion = np.asarray(self.posicion)
        return cortar_pista(forma, self.al_suelo(px) - posicion, self.altura, posicion)


def cortar_pista(forma: FormaPista, llano, altura, posicion) -> np.ndarray:
    """(u, v) donde cada rayo toca una pista con peralte.

    `llano` es el punto, respecto a la cámara, donde el rayo tocaría un suelo horizontal.
    """
    uv = forma.a_pista(llano + posicion)
    if forma.peralte == 0:
        return uv
    # Secante sobre la parte del rayo recorrida al tocar el suelo inclinado: 1 si fuera llano.
    antes, pendiente = 1.0, forma.peralte / altura
    fallo_antes = pendiente * uv[..., 1:]
    ahora = np.clip(1 - fallo_antes, 0.2, 3.0)
    for _ in range(2):
        uv = forma.a_pista(llano * ahora + posicion)
        fallo = ahora - 1 + pendiente * uv[..., 1:]
        cambio = fallo - fallo_antes
        paso = np.where(abs(cambio) > 1e-12, fallo * (ahora - antes) / (cambio + 1e-300), 0.0)
        antes, fallo_antes = ahora, fallo
        ahora = np.clip(ahora - paso, 0.2, 3.0)
    return forma.a_pista(llano * ahora + posicion)
