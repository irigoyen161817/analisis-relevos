"""Pista en metros a partir de las líneas de calle de todo el vídeo.

Como la cámara solo gira, los puntos de todos los fotogramas se juntan como si fueran de
una sola imagen panorámica y se ajusta una única pista. La escala sale del ancho de calle.
"""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

from relevos.camara import GiroCamara
from relevos.geometria import ANCHO_CALLE, Camara, FormaPista, rotacion_mirando
from relevos.lineas import PuntosLinea

LINEAS_MINIMAS = 3
RESIDUO_MAXIMO = 0.15
RADIO_MINIMO, RADIO_MAXIMO = 25.0, 60.0
ALTURAS = np.arange(1.0, 8.0, 0.02)
# Más lejos, las líneas quedan tan juntas que no se sabe cuál es cuál.
PIXELES_ENTRE_LINEAS = 8.0
PUNTOS_BUSQUEDA = 3000
PUNTOS_AJUSTE = 20000
# Una recta sola no fija el horizonte: se parte de que el móvil va casi derecho.
ALABEO_TIPICO = np.radians(3)
# Mejora mínima del ajuste para aceptar una forma más compleja.
MEJORA_MINIMA = 0.05


class ErrorPista(Exception):
    """No se puede medir la pista con las líneas que se ven."""


@dataclass
class PistaMedida:
    forma: FormaPista
    camaras: list[Camara]
    """Una por fotograma."""
    fiable: np.ndarray
    residuo_m: float
    """Mediana de la distancia a la línea más cercana en fotogramas que no se usan al ajustar."""

    def a_pista(self, fotograma: int, px: np.ndarray) -> np.ndarray:
        """(u, v) del punto del suelo que se ve en cada píxel."""
        return self.forma.a_pista(self.camaras[fotograma].al_suelo(px))


@dataclass
class _Rayos:
    """Puntos de línea como direcciones desde la cámara, en los ejes del fotograma 0."""

    rayo: np.ndarray
    plano: np.ndarray
    """Normal del plano que forman la cámara y el trozo de línea."""
    focal: np.ndarray

    def __getitem__(self, i) -> "_Rayos":
        return _Rayos(self.rayo[i], self.plano[i], self.focal[i])


def _juntar(giro, puntos, fotogramas, tamano) -> _Rayos:
    centro = np.array(tamano) / 2
    escala = 1280 / tamano[0]
    rayos, planos, focales = [np.zeros((0, 3))], [np.zeros((0, 3))], [np.zeros(0)]
    for i in fotogramas:
        p = puntos[i]
        if len(p.px) == 0:
            continue
        plano = np.column_stack([(p.px - centro) / giro.focales[i], np.ones(len(p.px))])
        rayo = plano @ giro.rotaciones[i]
        largo = np.column_stack([p.direccion, np.zeros(len(p.px))]) @ giro.rotaciones[i]
        normal = np.cross(rayo, largo)
        rayos.append(rayo / np.linalg.norm(rayo, axis=1, keepdims=True))
        planos.append(normal / np.linalg.norm(normal, axis=1, keepdims=True))
        focales.append(np.full(len(p.px), giro.focales[i] * escala))
    return _Rayos(np.concatenate(rayos), np.concatenate(planos), np.concatenate(focales))


def _repartir(rayos: _Rayos, maximo: int) -> _Rayos:
    """Muestra repartida por la panorámica, para que un plano quieto no pese de más."""
    rng = np.random.default_rng(0)
    orden = rng.permutation(len(rayos.rayo))
    rumbo = np.arctan2(rayos.rayo[orden, 0], rayos.rayo[orden, 2])
    altura = np.arcsin(rayos.rayo[orden, 1])
    celda = np.round(rumbo / 0.01).astype(np.int64) * 100_000 + np.round(altura / 0.002).astype(int)
    _, inversa, cuantos = np.unique(celda, return_inverse=True, return_counts=True)
    peso = 1 / cuantos[inversa]
    if len(orden) > maximo:
        orden = rng.choice(orden, maximo, replace=False, p=peso / peso.sum())
    return rayos[orden]


def _suelo_unidad(rotacion, rayos: _Rayos):
    """Puntos del suelo con la cámara a 1 m de altura, y cuáles miran al suelo."""
    mundo = rayos.rayo @ rotacion
    baja = mundo[:, 2] < -0.015
    return mundo[:, :2] / np.where(baja, -mundo[:, 2], 1.0)[:, None], baja


def _error_direccion(rotacion, centro_inv, rumbo_centro, rayos: _Rayos):
    """Ángulo entre cada trozo de línea y la tangente de un arco con ese centro.

    `centro_inv` es la inversa de la distancia al centro, con la cámara a 1 m: 0 es una recta.
    """
    xy, baja = _suelo_unidad(rotacion, rayos)
    hacia = np.array([np.sin(rumbo_centro), np.cos(rumbo_centro)])
    radial = hacia - centro_inv * xy
    tangente = np.column_stack([-radial[:, 1], radial[:, 0], np.zeros(len(xy))])
    tangente = tangente @ rotacion.T
    visible = tangente - np.sum(tangente * rayos.rayo, 1, keepdims=True) * rayos.rayo
    seno = np.sum(tangente * rayos.plano, 1) / np.maximum(np.linalg.norm(visible, axis=1), 1e-9)
    return np.where(baja, seno, 1.0)


def _orientaciones(rayos: _Rayos) -> list[np.ndarray]:
    """Candidatas (inclinación, alabeo, inversa de la distancia al centro, rumbo del centro).

    Busca en toda la panorámica y en cada mitad, por si una parte es curva y otra recta.
    """
    rumbos = np.arctan2(rayos.rayo[:, 0], rayos.rayo[:, 2])
    medio = np.median(rumbos)
    zonas = [np.arange(len(rumbos)), np.nonzero(rumbos < medio)[0], np.nonzero(rumbos > medio)[0]]
    candidatas = []
    for zona in zonas:
        candidatas += _orientaciones_en(rayos[zona[:2000]])
    return candidatas


def _orientaciones_en(muestra: _Rayos) -> list[np.ndarray]:
    pruebas = []
    for inclinacion in np.radians(np.arange(-25, 16, 4)):
        rotacion = rotacion_mirando(0.0, inclinacion, 0.0)
        for centro_inv in (0.0, 0.02, 0.04, 0.07, 0.11, 0.17):
            for rumbo in np.radians(np.arange(0, 360, 10)):
                e = _error_direccion(rotacion, centro_inv, rumbo, muestra)
                pruebas.append((np.sum(np.exp(-((e / 0.08) ** 2))), inclinacion, centro_inv, rumbo))
    pruebas.sort(reverse=True)
    peso_previo = 0.1 * np.sqrt(len(muestra.rayo))

    def coste(x):
        e = _error_direccion(rotacion_mirando(0.0, x[0], x[1]), x[2], x[3], muestra) / 0.02
        return np.append(np.arctan(e), x[1] / ALABEO_TIPICO * peso_previo)

    limites = ([-0.6, -0.25, -0.3, -np.inf], [0.4, 0.25, 0.3, np.inf])
    refinadas = []
    for _, inclinacion, centro_inv, rumbo in pruebas[:8]:
        inicio = [inclinacion, 0.0, centro_inv, rumbo]
        s = least_squares(coste, inicio, x_scale=[0.02, 0.02, 0.01, 0.05], bounds=limites)
        if not any(np.allclose(s.x, otra, atol=5e-3) for _, otra in refinadas):
            refinadas.append((s.cost, s.x))
    refinadas.sort(key=lambda c: c[0])
    return [x for _, x in refinadas[:2]]


def _alturas(separacion: np.ndarray, peso: np.ndarray) -> list[float]:
    """Alturas con las que las líneas quedan a múltiplos del ancho de calle."""
    fase = np.exp(2j * np.pi * np.outer(ALTURAS, separacion) / ANCHO_CALLE)
    acuerdo = abs(fase @ peso) / peso.sum()
    picos = [
        i
        for i in range(1, len(acuerdo) - 1)
        if acuerdo[i] >= acuerdo[i - 1] and acuerdo[i] > acuerdo[i + 1]
    ]
    # Con el doble de altura las líneas también encajan: entre picos parecidos, el menor.
    fuertes = [i for i in picos if acuerdo[i] > 0.6 * acuerdo[picos].max()] if picos else []
    return [float(ALTURAS[i]) for i in fuertes[:3]]


def _desarmar(x, transicion_despues):
    rotacion = rotacion_mirando(x[0], x[1], x[2])
    transicion = float(x[6]) if transicion_despues is not None else None
    forma = FormaPista(float(x[4]), float(x[5]), transicion, transicion_despues is not False)
    return rotacion, x[3], forma


def _separaciones(x, despues, rayos: _Rayos):
    """v de cada punto, metros por píxel a lo ancho y si se puede usar."""
    rotacion, altura, forma = _desarmar(x, despues)
    xy, baja = _suelo_unidad(rotacion, rayos)
    xy = xy * altura
    u, v = forma.a_pista(xy).T
    r = np.hypot(xy[:, 0], xy[:, 1])
    angulo = np.arctan2(xy[:, 1], xy[:, 0]) - forma.rumbo(u)
    alcance = np.hypot(r, altura)
    # Metros de separación que corresponden a un píxel medido en perpendicular a la línea.
    escorzo = np.hypot(np.cos(angulo) * altura / alcance**2, np.sin(angulo) / alcance)
    huella = alcance**3 / (altura * rayos.focal) * escorzo
    return v, huella, baja & (r < 60)


def _a_linea(v):
    return v - np.round(v / ANCHO_CALLE) * ANCHO_CALLE


def _ajuste_completo(x0, despues, rayos: _Rayos):
    """Refina todas las incógnitas, primero con lo cercano y después con todo."""
    x = np.array(x0, float)
    escala = np.array([0.02, 0.01, 0.01, 0.05, 0.1, 0.002, 2.0])[: len(x)]
    libres = np.ones(len(x), bool)
    if despues is None and x[5] == 0:
        libres[5] = False
    mejor = _coste(x, despues, rayos)
    for minimo in (30.0, 15.0, PIXELES_ENTRE_LINEAS, PIXELES_ENTRE_LINEAS):
        v, huella, vale = _separaciones(x, despues, rayos)
        rumbo_ok = _paralelos(x, despues, rayos)
        usados = rayos[vale & rumbo_ok & (ANCHO_CALLE / huella > minimo) & (abs(v) < 15)]
        if len(usados.rayo) < 100:
            continue

        def residuos(y, usados=usados, base=x):
            completo = base.copy()
            completo[libres] = y
            v, huella, _ = _separaciones(completo, despues, usados)
            errores = _a_linea(v) / np.maximum(huella, 0.01) / 1.5
            previo = completo[2] / ALABEO_TIPICO
            return np.append(errores / np.sqrt(1 + errores**2), previo)

        s = least_squares(residuos, x[libres], x_scale=escala[libres], max_nfev=60)
        nuevo = x.copy()
        nuevo[libres] = s.x
        coste = _coste(nuevo, despues, rayos)
        # Lo cercano solo puede engañar: si con todos los puntos encaja peor, se descarta.
        if coste < mejor:
            x, mejor = nuevo, coste
    return x


def _paralelos(x, despues, rayos: _Rayos):
    """Puntos cuya dirección es la de una línea de calle; descarta las marcas transversales."""
    rotacion, altura, forma = _desarmar(x, despues)
    xy, baja = _suelo_unidad(rotacion, rayos)
    rumbo = forma.rumbo(forma.a_pista(xy * altura)[:, 0]) * np.ones(len(xy))
    tangente = np.column_stack([np.cos(rumbo), np.sin(rumbo), np.zeros(len(xy))]) @ rotacion.T
    visible = tangente - np.sum(tangente * rayos.rayo, 1, keepdims=True) * rayos.rayo
    seno = np.sum(tangente * rayos.plano, 1) / np.maximum(np.linalg.norm(visible, axis=1), 1e-9)
    return baja & (abs(seno) < 0.12)


def _coste(x, despues, rayos: _Rayos) -> float:
    """Coste medio por punto, contando igual los que quedan fuera del ajuste."""
    v, huella, vale = _separaciones(x, despues, rayos)
    e = np.where(
        vale & (ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS) & _paralelos(x, despues, rayos),
        abs(_a_linea(v)) / np.maximum(huella, 0.01),
        np.inf,
    )
    return float(np.mean(np.minimum(e / 3, 1.0) ** 2))


def _inicio(candidata, altura, separacion, peso):
    """Pasa de orientación y centro a las incógnitas del ajuste completo."""
    inclinacion, alabeo, centro_inv, rumbo = candidata
    fase = np.angle(np.sum(peso * np.exp(2j * np.pi * altura * separacion / ANCHO_CALLE)))
    base = fase / (2 * np.pi) * ANCHO_CALLE
    tipico = np.median(altura * separacion)
    linea = base + np.round((tipico - base) / ANCHO_CALLE) * ANCHO_CALLE
    # `separacion` crece hacia el centro de la curva; con linea < 0 la pista está al otro lado.
    signo = 1.0 if linea >= 0 else -1.0
    curvatura = 0.0
    if abs(centro_inv) > 1e-4:
        curvatura = signo / (altura / centro_inv - linea)
    giro = rumbo if signo > 0 else rumbo + np.pi
    # El eje +y del mundo pasa a apuntar a la pista: la cámara gira lo contrario.
    return [-giro, inclinacion, alabeo, altura, abs(linea), curvatura]


def _separacion_unidad(candidata, rayos: _Rayos):
    """Distancia a la cámara hacia el centro de la curva, con la cámara a 1 m."""
    inclinacion, alabeo, centro_inv, rumbo = candidata
    xy, baja = _suelo_unidad(rotacion_mirando(0.0, inclinacion, alabeo), rayos)
    hacia = np.array([np.sin(rumbo), np.cos(rumbo)])
    a, b = xy @ hacia, xy @ np.array([hacia[1], -hacia[0]])
    q = centro_inv
    v = (2 * a - q * (a**2 + b**2)) / (1 + np.hypot(1 - q * a, q * b))
    e = _error_direccion(rotacion_mirando(0.0, inclinacion, alabeo), centro_inv, rumbo, rayos)
    r = np.hypot(a, b)
    usar = baja & (abs(e) < 0.06) & (r < 15)
    return v[usar], 1 / (1 + (r[usar] / 5) ** 2)


def _desde_la_linea_cercana(forma: FormaPista, v0: float) -> FormaPista:
    """La misma pista, con la línea de separación v0 como referencia."""
    factor = 1 - forma.curvatura * v0
    en_curva = forma.transicion is None or (forma.transicion > 0) == forma.recta_despues
    transicion = forma.transicion
    if transicion is not None and en_curva:
        transicion = transicion * factor
    return FormaPista(
        forma.distancia + v0, forma.curvatura / factor, transicion, forma.recta_despues
    )


def _buscar_forma(rayos: _Rayos):
    """Mejor forma de pista: recta, arco o arco que pasa a recta."""
    inicios = []
    for candidata in _orientaciones(rayos):
        separacion, peso = _separacion_unidad(candidata, rayos)
        if len(separacion) < 50:
            continue
        for altura in _alturas(separacion, peso):
            x0 = np.array(_inicio(candidata, altura, separacion, peso))
            x0[0] = (x0[0] + np.pi) % (2 * np.pi) - np.pi
            for curvatura in (x0[5], 0.0):
                x = np.array([*x0[:5], curvatura])
                inicios.append((_coste(x, None, rayos), x))
    inicios.sort(key=lambda o: o[0])

    simples = []
    for _, x0 in inicios[:8]:
        x = _ajuste_completo(x0, None, rayos)
        if not any(np.allclose(x, otra, atol=0.02) for _, otra, _ in simples):
            simples.append((_coste(x, None, rayos), x, None))
    if not simples:
        return None, None
    # A igualdad de ajuste, mejor una recta que una curva muy abierta.
    simples.sort(key=lambda o: o[0] * (1 if o[1][5] == 0 else 1 + MEJORA_MINIMA))
    mejor = simples[0]

    mixtas = []
    for _, x, _ in simples[:2]:
        for curvatura in (x[5],) if x[5] else (1 / 37, -1 / 37):
            for transicion in (-12.0, -4.0, 4.0, 12.0):
                for despues in (True, False):
                    y = np.array([*x[:5], curvatura, transicion])
                    mixtas.append((_coste(y, despues, rayos), y, despues))
    mixtas.sort(key=lambda o: o[0])
    ajustadas = []
    for _, y, despues in mixtas[:6]:
        y = _ajuste_completo(y, despues, rayos)
        if abs(y[6]) < 40 and RADIO_MINIMO <= 1 / max(abs(y[5]), 1e-9) <= RADIO_MAXIMO:
            ajustadas.append((_coste(y, despues, rayos), y, despues))
    if ajustadas:
        mixta = min(ajustadas, key=lambda o: o[0])
        if mixta[0] < (1 - MEJORA_MINIMA) * mejor[0]:
            mejor = mixta
    return mejor[1], mejor[2]


def ajustar_pista(
    giro: GiroCamara, puntos: dict[int, PuntosLinea], tamano: tuple[int, int]
) -> PistaMedida:
    """Ajusta una sola pista a los puntos de línea de todo el vídeo."""
    utiles = [i for i in sorted(puntos) if giro.fiable[i]]
    reserva = utiles[2::5]
    todos = _juntar(giro, puntos, [i for i in utiles if i not in set(reserva)], tamano)
    pocas = ErrorPista(
        "No se ven suficientes líneas de calle para medir la pista: hacen falta al menos "
        f"{LINEAS_MINIMAS}."
    )
    if len(todos.rayo) < 200:
        raise pocas
    x, despues = _buscar_forma(_repartir(todos, PUNTOS_BUSQUEDA))
    if x is None:
        raise pocas
    rayos = _repartir(todos, PUNTOS_AJUSTE)
    x = _ajuste_completo(x, despues, rayos)
    v, huella, vale = _separaciones(x, despues, rayos)
    encaja = vale & _paralelos(x, despues, rayos) & (abs(_a_linea(v)) < 0.12) & (huella < 0.15)
    numeros, cuantos = np.unique(np.round(v[encaja] / ANCHO_CALLE), return_counts=True)
    lineas = numeros[cuantos >= max(20, 0.03 * encaja.sum())] if len(numeros) else numeros
    if len(lineas) < LINEAS_MINIMAS:
        raise pocas

    rotacion, altura, forma = _desarmar(x, despues)
    if forma.curvatura != 0:
        radio = 1 / abs(forma.curvatura)
        if radio < 200 and not RADIO_MINIMO <= radio <= RADIO_MAXIMO:
            raise ErrorPista(
                f"La curva medida tiene un radio de {radio:.0f} m, imposible en una pista de "
                "atletismo: las líneas no se han reconocido bien."
            )

    prueba = _juntar(giro, puntos, reserva, tamano)
    if len(prueba.rayo):
        v, huella, vale = _separaciones(x, despues, prueba)
        dentro = (v > (lineas.min() - 0.5) * ANCHO_CALLE) & (v < (lineas.max() + 0.5) * ANCHO_CALLE)
        cerca = ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS
        medidos = vale & dentro & cerca & _paralelos(x, despues, prueba)
        residuo = float(np.median(abs(_a_linea(v[medidos])))) if medidos.any() else np.inf
    else:
        residuo = np.inf
    if residuo > RESIDUO_MAXIMO:
        raise ErrorPista(
            "Las líneas de calle no encajan con una pista de atletismo: la medida no es fiable."
        )

    centro = (tamano[0] / 2, tamano[1] / 2)
    return PistaMedida(
        forma=_desde_la_linea_cercana(forma, float(lineas.min()) * ANCHO_CALLE),
        camaras=[
            Camara(altura, r @ rotacion, float(f), centro)
            for r, f in zip(giro.rotaciones, giro.focales, strict=True)
        ],
        fiable=giro.fiable,
        residuo_m=residuo,
    )
