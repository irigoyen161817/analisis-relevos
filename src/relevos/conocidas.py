"""Pistas de las que se conoce el plano: su forma y dónde está cada marca de la zona.

Una pista son dos rectas unidas por dos semicírculos. `s` son los metros por el borde interior,
en el sentido de carrera (antihorario) y desde el comienzo de la primera curva; `v`, los metros
hacia fuera desde ese borde.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from relevos.geometria import ANCHO_CALLE, FormaPista

CARPETA = "pistas"
# Una calle se mide a 30 cm del bordillo en la primera y a 20 cm de la línea en las demás.
MEDIDA_PRIMERA, MEDIDA_RESTO = 0.30, 0.20
VUELTA_OFICIAL, RELEVO = 400.0, 100.0
# Inicio y fin de la zona respecto a la línea central.
LIMITES = (-20.0, 0.0, 10.0)
ALCANCE_FORMA = 100.0
NUMERO_MAXIMO = 1e6
# Los que se saben reconocer en una marca.
AMARILLO, BLANCO = "amarillo", "blanco"


class ErrorPlano(Exception):
    """El archivo de una pista no se puede usar."""


@dataclass(frozen=True)
class PistaConocida:
    alias: str
    radio: float
    """Del borde interior."""
    recta: float
    calles: int = 8
    ancho_calle: float = ANCHO_CALLE
    meta: float = 0.0
    """Metros del comienzo de la primera curva a la línea de meta."""
    colores: tuple[str, str, str] | None = None
    """De las marcas de inicio, centro y fin."""

    @property
    def vuelta(self) -> float:
        return 2 * (math.pi * self.radio + self.recta)

    def _cortes(self, radio: float) -> np.ndarray:
        """Dónde empieza cada tramo (curva, recta, curva, recta) al correr a ese radio."""
        curva = math.pi * radio
        return np.array([0.0, curva, curva + self.recta, 2 * curva + self.recta])

    def _cambiar_radio(self, metros: float, de: float, a: float) -> float:
        """Metros desde la primera curva hasta el mismo sitio, corriendo a otro radio."""
        inicio = self._cortes(de)
        tramo = int(np.searchsorted(inicio, metros, side="right")) - 1
        escala = a / de if tramo % 2 == 0 else 1.0
        return float(self._cortes(a)[tramo] + (metros - inicio[tramo]) * escala)

    def en_curva(self, s) -> np.ndarray:
        return np.mod(s, self.vuelta / 2) < math.pi * self.radio

    def separacion(self, xy) -> np.ndarray:
        """Solo la v de `a_calles`, que cuesta bastante menos."""
        x, y = xy[..., 0], xy[..., 1]
        mitad = self.recta / 2
        return np.hypot(x - np.clip(x, -mitad, mitad), y) - self.radio

    def a_calles(self, xy) -> tuple[np.ndarray, np.ndarray]:
        """(s, v) de cada punto. El origen es el centro de la pista."""
        xy = np.asarray(xy, float)
        x, y = xy[..., 0], xy[..., 1]
        mitad = self.recta / 2
        saliente = x - np.clip(x, -mitad, mitad)
        v = self.separacion(xy)
        inicio = self._cortes(self.radio)
        tramos = [
            inicio[0] + self.radio * (np.arctan2(y, saliente) + np.pi / 2),
            inicio[1] + mitad - x,
            inicio[2] + self.radio * np.mod(np.arctan2(y, saliente) - np.pi / 2, 2 * np.pi),
        ]
        s = np.select(
            [x > mitad, (x >= -mitad) & (y >= 0), x < -mitad], tramos, inicio[3] + mitad + x
        )
        return s, v

    def a_mundo(self, s, v) -> np.ndarray:
        s, v = np.broadcast_arrays(np.mod(np.asarray(s, float), self.vuelta), np.asarray(v, float))
        inicio = self._cortes(self.radio)
        tramo = np.searchsorted(inicio, s, side="right") - 1
        avance = s - inicio[tramo]
        mitad = self.recta / 2
        # La segunda mitad de la vuelta es la primera girada 180° sobre el centro.
        signo = np.where(tramo < 2, 1.0, -1.0)
        en_curva = tramo % 2 == 0
        angulo = np.where(en_curva, avance / self.radio - np.pi / 2, np.pi / 2)
        x = np.where(en_curva, mitad, mitad - avance) + (self.radio + v) * np.cos(angulo)
        y = (self.radio + v) * np.sin(angulo)
        return np.stack([signo * x, signo * y], axis=-1)

    def marca(self, calle: int, posta: int, limite: int) -> float:
        """s del inicio (0), el centro (1) o el fin (2) de una zona; calle y posta desde 1."""
        radio = self._radio_de_medida(calle)
        vuelta = 2 * (math.pi * radio + self.recta)
        # La línea central queda a 300, 200 o 100 m de la meta, medidos por la propia calle.
        a_la_meta = VUELTA_OFICIAL - RELEVO * posta
        meta = self._cambiar_radio(self.meta % self.vuelta, self.radio, radio)
        metros = (meta + vuelta - a_la_meta + LIMITES[limite]) % vuelta
        return self._cambiar_radio(metros, radio, self.radio)

    def metros_por_s(self, calle: int, s: float) -> float:
        """Metros que se corren por una calle por cada metro de `s`: más que 1 en curva."""
        if not self.en_curva(s):
            return 1.0
        return self._radio_de_medida(calle) / self.radio

    def _radio_de_medida(self, calle: int) -> float:
        if calle == 1:
            return self.radio + MEDIDA_PRIMERA
        return self.radio + (calle - 1) * self.ancho_calle + MEDIDA_RESTO

    def forma_desde(self, s: float, lado: int, distancia: float = 5.0) -> FormaPista:
        """La pista vista por una cámara situada en `s`, a `distancia` del borde más cercano.

        `lado` es 1 si se graba desde fuera y -1 desde dentro.
        """
        borde = self.calles * self.ancho_calle if lado > 0 else 0.0
        radio = self.radio + borde
        inicio = np.append(self._cortes(self.radio), self.vuelta)
        s = float(np.mod(s, self.vuelta))
        actual = min(int(np.searchsorted(inicio, s, side="right")) - 1, 3)

        def largo(tramo, metros):
            return metros * radio / self.radio if tramo % 2 == 0 else metros

        def curvatura(tramo):
            return lado / radio if tramo % 2 == 0 else 0.0

        curvaturas, cortes = [curvatura(actual)], []
        for paso in (1, -1):
            hasta = inicio[actual + 1] - s if paso > 0 else s - inicio[actual]
            u, tramo = largo(actual, hasta), actual
            while u < ALCANCE_FORMA:
                tramo = (tramo + paso) % 4
                # Desde dentro, la derecha de la cámara queda contra el sentido de carrera.
                donde = len(cortes) if paso * lado > 0 else 0
                cortes.insert(donde, paso * lado * u)
                curvaturas.insert(donde + (paso * lado > 0), curvatura(tramo))
                u += largo(tramo, inicio[tramo + 1] - inicio[tramo])
        return FormaPista(distancia, tuple(curvaturas), tuple(cortes))


def _numero(datos: dict, clave: str, defecto: float | None = None, positivo: bool = True) -> float:
    valor = datos.get(clave, defecto)
    if valor is None:
        raise ValueError(f"falta «{clave}»")
    es_numero = isinstance(valor, int | float) and not isinstance(valor, bool)
    if not es_numero or not abs(valor) < NUMERO_MAXIMO:
        raise ValueError(f"«{clave}» tiene que ser un número razonable")
    if positivo and valor <= 0:
        raise ValueError(f"«{clave}» tiene que ser mayor que 0")
    return valor


def _colores(datos: dict) -> tuple[str, str, str] | None:
    colores = datos.get("colores")
    if colores is None:
        return None
    claves = ("inicio", "centro", "fin")
    if not isinstance(colores, dict) or not all(isinstance(colores.get(c), str) for c in claves):
        raise ValueError("«colores» tiene que llevar «inicio», «centro» y «fin»")
    leidos = tuple(colores[c].strip().lower() for c in claves)
    if not set(leidos) <= {AMARILLO, BLANCO}:
        raise ValueError(f"los «colores» solo pueden ser «{AMARILLO}» o «{BLANCO}»")
    return leidos


def leer_plano(ruta: Path) -> PistaConocida:
    ruta = Path(ruta)
    try:
        # El Bloc de notas puede añadir una marca BOM al principio.
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
        if not isinstance(datos, dict):
            raise ValueError("no es un objeto JSON")
        alias = datos.get("alias")
        if not isinstance(alias, str) or not alias.strip():
            raise ValueError("falta «alias»")
        calles = _numero(datos, "calles", PistaConocida.calles)
        if calles != int(calles):
            raise ValueError("«calles» tiene que ser un número entero")
        return PistaConocida(
            alias=alias,
            radio=_numero(datos, "radio"),
            recta=_numero(datos, "recta"),
            calles=int(calles),
            ancho_calle=_numero(datos, "ancho_calle", PistaConocida.ancho_calle),
            meta=_numero(datos, "meta", PistaConocida.meta, positivo=False),
            colores=_colores(datos),
        )
    except json.JSONDecodeError as error:
        raise ErrorPlano(
            f"No se puede usar el plano {ruta.name}: JSON mal escrito en la línea {error.lineno}."
        ) from error
    except UnicodeDecodeError as error:
        raise ErrorPlano(f"No se puede usar el plano {ruta.name}: no está en UTF-8.") from error
    except RecursionError as error:
        raise ErrorPlano(f"No se puede usar el plano {ruta.name}: JSON mal escrito.") from error
    except OSError as error:
        raise ErrorPlano(f"No se puede usar el plano {ruta.name}: no se puede abrir.") from error
    except ValueError as error:
        raise ErrorPlano(f"No se puede usar el plano {ruta.name}: {error}.") from error


def buscar_planos(video: Path) -> tuple[list[PistaConocida], list[str]]:
    """Planos de la carpeta `pistas/` más cercana al vídeo, y un aviso por cada uno que falla."""
    for carpeta in Path(video).resolve().parents:
        if (carpeta / CARPETA).is_dir():
            break
    else:
        return [], []
    planos, avisos = [], []
    for ruta in sorted((carpeta / CARPETA).glob("*.json")):
        try:
            planos.append(leer_plano(ruta))
        except ErrorPlano as error:
            avisos.append(str(error))
    return planos, avisos
