"""Qué posta es y qué número tiene cada calle, según las marcas que se ven.

Con la cámara ya encajada, cada marca tiene una posición en el plano. Falta saber qué marca es: se
prueban todas las postas y cuentas de calles, y gana lo que explica más marcas.
"""

from dataclasses import dataclass, replace

import cv2
import numpy as np

from relevos.conocidas import AMARILLO, BLANCO, PistaConocida
from relevos.zona import FUERZA_ZONA, Marca, Ortofoto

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
    en el plano. No cuentan las marcas de calles sin línea a los dos lados. `s` es dónde está la
    cámara según el encaje: se descarta lo que la lleve de una curva a una recta o al revés. Si dos
    explican lo mismo, va antes la que menos cambia la cuenta, que ya es la que mejor encaja.
    """
    desde, hasta = lineas
    dentro = [m for m in marcas if desde < m.calle <= hasta]
    hipotesis = [
        casar(dentro, plano, posta, corre, TOLERANCIA_INICIAL)
        for corre in range(-desde, plano.calles - hasta + 1)
        for posta in POSTAS
    ]
    hipotesis = [h for h in hipotesis if len(h.pares) >= MARCAS_MINIMAS]
    if s is not None:
        hipotesis = [h for h in hipotesis if _misma_forma(plano, s, s - h.desplazamiento)]
    return sorted(hipotesis, key=lambda h: (-round(h.peso, 6), abs(h.corre)))
