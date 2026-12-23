"""Pista en metros a partir de las líneas de calle de todo el vídeo.

Como la cámara solo gira, los puntos de todos los fotogramas se juntan como si fueran de
una sola imagen panorámica y se ajusta una única pista. La escala sale del ancho de calle y, al
repetir el ajuste, también de las marcas de la zona.
"""

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

from relevos.camara import GiroCamara
from relevos.geometria import (
    ANCHO_CALLE,
    Camara,
    FormaPista,
    cortar_pista,
    rotacion_mirando,
)
from relevos.lineas import PuntosLinea

# Peso de las marcas de zona frente a las líneas, y error esperado al localizarlas.
PESO_MARCAS, ERROR_MARCA = 0.3, 0.05
# Lo que se sabe de antemano pesa en proporción a las líneas: solo decide si faltan marcas.
PESO_PREVIO, CURVATURA_DUDA = 0.003, 0.005
LINEAS_MINIMAS = 3
RESIDUO_MAXIMO = 0.15
RADIO_MINIMO, RADIO_MAXIMO = 22.0, 60.0
ALTURAS = np.arange(1.0, 8.0, 0.02)
# Más lejos, las líneas quedan tan juntas que no se sabe cuál es cuál.
PIXELES_ENTRE_LINEAS = 6.0
# Error esperado de un punto: la detección, en píxeles, y el pulso de quien graba, en metros.
ERROR_PIXELES, ERROR_PULSO = 0.7, 0.025
ERRORES_MAXIMOS = 2.5
PUNTOS_BUSQUEDA = 3000
PUNTOS_AJUSTE = 20000
# El ajuste empieza en un sector de la panorámica (radianes) y crece a pasos (metros).
SECTOR = 0.9
PASO = 2.0
PASOS_MAXIMOS = 40
SEMILLAS = 3
TRAMOS_MAXIMOS = 4
# Una recta sola no fija el horizonte: se parte de que el móvil va casi derecho.
ALABEO_TIPICO = np.radians(3)
# Quien graba gira el cuerpo y el móvil describe un arco de este radio, en metros.
BRAZO_TIPICO, BRAZO_DUDA = 0.4, 0.2
# El reglamento admite hasta un 1 % de caída lateral hacia el interior.
PERALTE_TIPICO, PERALTE_DUDA = 0.007, 0.003
# El móvil también se desplaza al girar, así que el fondo exagera o acorta algo el giro.
EXCESO_DUDA = 0.03
# Incógnitas que no dependen del número de tramos.
FIJAS = 8
EXCESO = 7
# Parte de líneas explicadas que tiene que ganar una forma más compleja.
MEJORA_MINIMA = 0.03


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
    calles: int
    """Calles que se distinguen; la 0 empieza en la línea de referencia."""
    incognitas: np.ndarray = field(repr=False)

    def a_pista(self, fotograma: int, px: np.ndarray) -> np.ndarray:
        """(u, v) del punto del suelo que se ve en cada píxel."""
        return self.camaras[fotograma].a_pista(self.forma, px)


@dataclass
class _Rayos:
    """Puntos de línea como direcciones desde la cámara, en los ejes del fotograma 0."""

    rayo: np.ndarray
    plano: np.ndarray
    """Normal del plano que forman la cámara y el trozo de línea."""
    focal: np.ndarray
    frente: np.ndarray
    """Hacia dónde apuntaba el móvil al ver cada punto."""

    def __getitem__(self, i) -> "_Rayos":
        return _Rayos(self.rayo[i], self.plano[i], self.focal[i], self.frente[i])


def _juntar(giro, puntos, fotogramas, tamano) -> _Rayos:
    centro = np.array(tamano) / 2
    escala = 1280 / tamano[0]
    rayos, planos, frentes = [np.zeros((0, 3))], [np.zeros((0, 3))], [np.zeros((0, 3))]
    focales = [np.zeros(0)]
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
        frentes.append(np.tile(giro.rotaciones[i][2], (len(p.px), 1)))
    return _Rayos(*(np.concatenate(x) for x in (rayos, planos, focales, frentes)))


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


def _orientaciones(muestra: _Rayos) -> list[np.ndarray]:
    """Candidatas (inclinación, alabeo, inversa de la distancia al centro, rumbo del centro)."""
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


def _desarmar(x, curvas: int):
    """x: rumbo, inclinación, alabeo, altura, distancia, brazo, peralte, exceso de giro,
    curvaturas y cortes."""
    rotacion = rotacion_mirando(x[0], x[1], x[2])
    curvaturas = tuple(float(k) for k in x[FIJAS : FIJAS + curvas])
    cortes = tuple(float(c) for c in x[FIJAS + curvas :])
    return rotacion, x[3], FormaPista(float(x[4]), curvaturas, cortes, float(x[6]))


def _corregir_giro(rayos: _Rayos, rotacion, exceso) -> _Rayos:
    """Rayos con el rumbo de cada fotograma corregido en proporción a lo girado."""
    if exceso == 0:
        return rayos
    frente = rayos.frente @ rotacion
    angulo = exceso * np.arctan2(frente[:, 0], frente[:, 1])
    c, s = np.cos(angulo), np.sin(angulo)

    def girar(vectores):
        x, y, z = (vectores @ rotacion).T
        return np.column_stack([c * x + s * y, c * y - s * x, z]) @ rotacion.T

    return _Rayos(girar(rayos.rayo), girar(rayos.plano), rayos.focal, girar(rayos.frente))


def _posicion(rotacion, brazo, frente):
    """Posición del móvil respecto a quien graba, según hacia dónde apunta."""
    horizontal = (frente @ rotacion)[..., :2]
    return brazo * horizontal / np.linalg.norm(horizontal, axis=-1, keepdims=True)


def _en_pista(x, curvas, rayos: _Rayos):
    """(u, v) de cada punto, si mira al suelo, y el rayo en ejes de la pista."""
    rotacion, altura, forma = _desarmar(x, curvas)
    llano, baja = _suelo_unidad(rotacion, rayos)
    posicion = _posicion(rotacion, x[5], rayos.frente)
    uv = cortar_pista(forma, llano * altura, altura, posicion)
    return uv[:, 0], uv[:, 1], baja, llano, forma


def _separaciones(x, curvas, rayos: _Rayos):
    """v de cada punto, metros por píxel a lo ancho y si se puede usar."""
    rayos = _corregir_giro(rayos, _desarmar(x, curvas)[0], x[EXCESO])
    u, v, baja, llano, forma = _en_pista(x, curvas, rayos)
    altura = np.maximum(x[3] - forma.peralte * v, 0.2)
    r = np.hypot(llano[:, 0], llano[:, 1]) * altura
    angulo = np.arctan2(llano[:, 1], llano[:, 0]) - forma.rumbo(u)
    alcance = np.hypot(r, altura)
    # Metros de separación que corresponden a un píxel medido en perpendicular a la línea.
    escorzo = np.hypot(np.cos(angulo) * altura / alcance**2, np.sin(angulo) / alcance)
    huella = alcance**3 / (altura * rayos.focal) * escorzo
    return v, huella, baja & (r < 60)


def _a_linea(v):
    return v - np.round(v / ANCHO_CALLE) * ANCHO_CALLE


def _en_errores(v, huella):
    """Distancia a la línea más cercana, medida en errores esperados."""
    return _a_linea(v) / np.hypot(huella * ERROR_PIXELES, ERROR_PULSO)


def _ajuste_completo(
    x0,
    curvas,
    rayos: _Rayos,
    minimos=(30.0, 15.0, PIXELES_ENTRE_LINEAS, PIXELES_ENTRE_LINEAS),
    pasos=30,
):
    """Refina todas las incógnitas, primero con lo cercano y después con todo."""
    x = np.array(x0, float)
    escala = np.array(
        [0.02, 0.01, 0.01, 0.05, 0.1, 0.1, 0.002, 0.01] + [0.002] * curvas + [2.0] * (curvas - 1)
    )
    # Una curvatura que empieza en 0 es una recta y se queda así. El exceso de giro no se puede
    # separar de la curvatura con solo las líneas.
    libres = np.ones(len(x), bool)
    libres[EXCESO] = False
    libres[FIJAS : FIJAS + curvas] = x[FIJAS : FIJAS + curvas] != 0
    mejor = _acierto(x, curvas, rayos)
    for minimo in minimos:
        v, huella, vale = _separaciones(x, curvas, rayos)
        paralelos = _paralelos(x, curvas, rayos)
        usados = rayos[vale & paralelos & (ANCHO_CALLE / huella > minimo) & (abs(v) < 15)]
        if len(usados.rayo) < 60:
            continue

        def residuos(y, usados=usados, base=x):
            completo = base.copy()
            completo[libres] = y
            if np.any(np.diff(completo[FIJAS + curvas :]) < 1.0) or completo[3] < 0.3:
                return np.full(len(usados.rayo) + 3, 1.0)
            v, huella, _ = _separaciones(completo, curvas, usados)
            errores = _en_errores(v, huella) / 1.5
            previo = [
                completo[2] / ALABEO_TIPICO,
                (completo[5] - BRAZO_TIPICO) / BRAZO_DUDA,
                (completo[6] - PERALTE_TIPICO) / PERALTE_DUDA,
            ]
            return np.concatenate([errores / np.sqrt(1 + errores**2), previo])

        s = least_squares(
            residuos, x[libres], x_scale=escala[libres], max_nfev=pasos, ftol=1e-4, xtol=1e-5
        )
        nuevo = x.copy()
        nuevo[libres] = s.x
        acierto = _acierto(nuevo, curvas, rayos)
        # Lo cercano solo puede engañar: si con todos los puntos encaja peor, se descarta.
        if acierto > mejor:
            x, mejor = nuevo, acierto
    return x


def _paralelos(x, curvas, rayos: _Rayos):
    """Puntos cuya dirección es la de una línea de calle; descarta las marcas transversales."""
    rotacion = _desarmar(x, curvas)[0]
    rayos = _corregir_giro(rayos, rotacion, x[EXCESO])
    u, _, baja, _, forma = _en_pista(x, curvas, rayos)
    rumbo = forma.rumbo(u)
    tangente = np.column_stack([np.cos(rumbo), np.sin(rumbo), np.zeros(len(u))]) @ rotacion.T
    visible = tangente - np.sum(tangente * rayos.rayo, 1, keepdims=True) * rayos.rayo
    seno = np.sum(tangente * rayos.plano, 1) / np.maximum(np.linalg.norm(visible, axis=1), 1e-9)
    return baja & (abs(seno) < 0.12)


def separacion_de_medida(forma: FormaPista, calle: int) -> float:
    """v a la que se mide una calle: a 20 cm de su línea interior."""
    if forma.lado_interior() > 0:
        return (calle + 1) * ANCHO_CALLE - 0.20
    return calle * ANCHO_CALLE + 0.20


def _acierto(x, curvas, rayos: _Rayos) -> float:
    """Parte de los puntos que explican las líneas de la pista, de 0 a 1.

    Los que quedan fuera (setos, césped, fachadas) cuentan como no explicados.
    """
    v, huella, vale = _separaciones(x, curvas, rayos)
    vale &= (ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS) & _paralelos(x, curvas, rayos)
    e = _en_errores(v[vale], huella[vale]) / ERRORES_MAXIMOS
    return float(np.sum(1 - np.minimum(abs(e), 1) ** 2) / max(len(rayos.rayo), 1))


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
    return [-giro, inclinacion, alabeo, altura, abs(linea), 0.0, 0.0, 0.0, curvatura]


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


def _azimut(rayos: _Rayos) -> np.ndarray:
    return np.arctan2(rayos.rayo[:, 0], rayos.rayo[:, 2])


def _semillas(rayos: _Rayos):
    """Ajustes de un solo tramo en sectores de la panorámica, del mejor al peor."""
    azimut = _azimut(rayos)
    desde, hasta = np.percentile(azimut, [1, 99])
    ancho = min(SECTOR, hasta - desde)
    semillas = []
    for inicio in np.linspace(desde, hasta - ancho, 1 + round(2 * (hasta - desde - ancho) / ancho)):
        limites = (inicio, inicio + ancho)
        sector = rayos[(azimut >= limites[0]) & (azimut <= limites[1])]
        if len(sector.rayo) < 150:
            continue
        pruebas = []
        for candidata in _orientaciones(sector[:1500]):
            separacion, peso = _separacion_unidad(candidata, sector)
            if len(separacion) < 50:
                continue
            for altura in _alturas(separacion, peso):
                x0 = np.array(_inicio(candidata, altura, separacion, peso))
                for curvatura in (x0[FIJAS], 0.0):
                    x = np.array([*x0[:FIJAS], curvatura])
                    pruebas.append((_acierto(x, 1, sector), x))
        pruebas.sort(key=lambda o: -o[0])
        for _, x0 in pruebas[:3]:
            x = _ajuste_completo(x0, 1, sector)
            semillas.append((_acierto(x, 1, sector), x, limites))
    semillas.sort(key=lambda s: -s[0])
    distintas = []
    for s in semillas:
        if not any(np.allclose(s[1][1:4], o[1][1:4], atol=0.03) for o in distintas):
            distintas.append(s)
    return distintas[:SEMILLAS]


def _con_corte(x, curvas, u, curvatura, al_final: bool):
    """Añade un tramo nuevo a partir de u, al principio o al final."""
    curvaturas, cortes = list(x[FIJAS : FIJAS + curvas]), list(x[FIJAS + curvas :])
    if al_final:
        return np.array([*x[:FIJAS], *curvaturas, curvatura, *cortes, u])
    return np.array([*x[:FIJAS], curvatura, *curvaturas, u, *cortes])


def _posicion_en_pista(x, curvas, rayos: _Rayos):
    """u de cada punto y si está donde las líneas de calle se distinguen bien."""
    u = _en_pista(x, curvas, rayos)[0]
    v, huella, vale = _separaciones(x, curvas, rayos)
    return u, vale & (ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS) & (abs(v) < 8)


def _crecer(x, limites, rayos: _Rayos):
    """Extiende un ajuste al resto de la pista, añadiendo tramos donde hacen falta.

    Avanza pocos metros cada vez: con más, un error pequeño de curvatura bastaría para
    confundir una línea con la de al lado.
    """
    azimut = _azimut(rayos)
    curvas = 1
    u, claro = _posicion_en_pista(x, curvas, rayos)
    claro_y_paralelo = claro & _paralelos(x, curvas, rayos)
    dentro = claro_y_paralelo & (azimut >= limites[0]) & (azimut <= limites[1])
    if dentro.sum() < 60:
        return x, curvas
    a, b = np.percentile(u[dentro], [5, 95])
    for vuelta in range(PASOS_MAXIMOS):
        u, claro = _posicion_en_pista(x, curvas, rayos)
        desde, hasta = np.percentile(u[claro], [0.5, 99.5]) if claro.sum() > 60 else (a, b)
        if a <= desde and b >= hasta:
            break
        a, b = max(a - PASO, desde - PASO), min(b + PASO, hasta + PASO)
        zona = rayos[(u >= a) & (u <= b)]
        x = _ajuste_completo(x, curvas, zona, (PIXELES_ENTRE_LINEAS,), pasos=6)
        if curvas == TRAMOS_MAXIMOS or vuelta % 2:
            continue
        mejor = _acierto(x, curvas, zona)
        opciones = []
        cortes = [-np.inf, *x[FIJAS + curvas :], np.inf]
        signo = np.sign(np.sum(x[FIJAS : FIJAS + curvas]))
        lados = (signo,) if signo else (1, -1)
        for al_final in (True, False):
            borde = b if al_final else a
            vecino = x[FIJAS + curvas - 1] if al_final else x[FIJAS]
            libre = borde - cortes[-2] if al_final else cortes[1] - borde
            nuevas = [0.0] if vecino else []
            nuevas += [lado / radio for lado in lados for radio in (28, 38, 52)]
            for retroceso in (4.0, 9.0):
                if libre < retroceso + 4:
                    continue
                corte = borde - retroceso if al_final else borde + retroceso
                for curvatura in nuevas:
                    y = _con_corte(x, curvas, corte, curvatura, al_final)
                    opciones.append((_acierto(y, curvas + 1, zona), y))
        if not opciones:
            continue
        inicial, y = max(opciones, key=lambda o: o[0])
        if inicial < 0.9 * mejor:
            continue
        y = _ajuste_completo(y, curvas + 1, zona, (PIXELES_ENTRE_LINEAS,) * 2, pasos=12)
        acierto = _acierto(y, curvas + 1, zona)
        if acierto > (1 + MEJORA_MINIMA) * mejor and _posible(y, curvas + 1):
            x, curvas = y, curvas + 1
    return x, curvas


def _posible(x, curvas, menor=RADIO_MINIMO, mayor=RADIO_MAXIMO) -> bool:
    """La curva gira siempre hacia el mismo lado y con radios de pista de atletismo."""
    k = np.array([c for c in x[FIJAS : FIJAS + curvas] if abs(c) > 1 / 200])
    radios = 1 / abs(k)
    return bool(np.all((radios >= menor) & (radios <= mayor)) and abs(np.sum(np.sign(k))) == len(k))


def _buscar_forma(rayos: _Rayos):
    """Mejor forma de la pista y su número de tramos."""
    formas = []
    for _, semilla, limites in _semillas(rayos):
        x, curvas = _crecer(semilla, limites, rayos)
        formas.append((_acierto(x, curvas, rayos), x, curvas))
    if not formas:
        return None, 0
    _, x, curvas = max(formas, key=lambda f: f[0])
    return x, curvas


@dataclass(frozen=True)
class Observacion:
    """Una marca de zona vista en un fotograma."""

    calle: int
    limite: int
    """0 es el inicio de la zona, 1 la línea central y 2 el fin."""
    fotograma: int
    px: tuple[float, float]


# Metros entre límites de la zona, según el reglamento.
DISTANCIAS = {(0, 1): 20.0, (1, 2): 10.0, (0, 2): 30.0}


def _medir(giro, x, curvas, tamano) -> tuple[FormaPista, list[Camara]]:
    """Forma de la pista y cámara de cada fotograma a partir de las incógnitas."""
    rotacion, altura, forma = _desarmar(x, curvas)
    centro = (tamano[0] / 2, tamano[1] / 2)
    camaras = []
    for r, focal in zip(giro.rotaciones, giro.focales, strict=True):
        camara = r @ rotacion
        angulo = x[EXCESO] * np.arctan2(camara[2, 0], camara[2, 1])
        c, s = np.cos(angulo), np.sin(angulo)
        camara = camara @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        posicion = _posicion(np.eye(3), x[5], camara[2])
        camaras.append(Camara(altura, camara, float(focal), centro, tuple(posicion)))
    return forma, camaras


def _residuo_en(rayos: _Rayos, x, curvas, calles: int) -> float:
    if len(rayos.rayo) == 0:
        return np.inf
    v, huella, vale = _separaciones(x, curvas, rayos)
    vale &= (v > -ANCHO_CALLE / 2) & (v < (calles + 0.5) * ANCHO_CALLE)
    vale &= (ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS) & _paralelos(x, curvas, rayos)
    return float(np.median(abs(_a_linea(v[vale])))) if vale.any() else np.inf


def _lineas_claras(v, huella) -> np.ndarray:
    """Líneas de calle seguidas: casi todos sus puntos caen encima, no repartidos alrededor."""
    if len(v) == 0:
        return np.zeros(0)
    numeros = np.round(v / ANCHO_CALLE).astype(int)
    encima = abs(_en_errores(v, huella)) < 2
    cuantos = {n: int(np.sum(encima & (numeros == n))) for n in np.unique(numeros)}
    centro = max(cuantos, key=cuantos.get)
    minimo = max(20, 0.04 * cuantos[centro])

    def clara(n):
        return cuantos.get(n, 0) >= minimo and np.mean(encima[numeros == n]) >= 0.45

    desde = hasta = centro
    while clara(desde - 1):
        desde -= 1
    while clara(hasta + 1):
        hasta += 1
    # La primera calle suele acabar en un bordillo, que no queda justo a un ancho de calle.
    if cuantos.get(desde - 1, 0) >= minimo:
        desde -= 1
    return np.arange(desde, hasta + 1)


def _separar_reserva(giro, puntos):
    """Fotogramas para ajustar y fotogramas para comprobar."""
    utiles = [i for i in sorted(puntos) if giro.fiable[i]]
    reserva = utiles[2::5]
    return [i for i in utiles if i not in set(reserva)], reserva


def ajustar_pista(
    giro: GiroCamara, puntos: dict[int, PuntosLinea], tamano: tuple[int, int]
) -> PistaMedida:
    """Ajusta una sola pista a los puntos de línea de todo el vídeo.

    Las distancias a lo largo son una primera aproximación: `ajustar_con_marcas` las afina.
    """
    uso, reserva = _separar_reserva(giro, puntos)
    todos = _juntar(giro, puntos, uso, tamano)
    pocas = ErrorPista(
        "No se ven suficientes líneas de calle para medir la pista: hacen falta al menos "
        f"{LINEAS_MINIMAS}."
    )
    if len(todos.rayo) < 200:
        raise pocas
    x, curvas = _buscar_forma(_repartir(todos, PUNTOS_BUSQUEDA))
    if x is None:
        raise pocas
    rayos = _repartir(todos, PUNTOS_AJUSTE)
    x = _ajuste_completo(x, curvas, rayos)
    v, huella, vale = _separaciones(x, curvas, rayos)
    vale &= _paralelos(x, curvas, rayos) & (ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS)
    lineas = _lineas_claras(v[vale], huella[vale])
    if len(lineas) < LINEAS_MINIMAS:
        raise pocas
    if not _posible(x, curvas):
        raise ErrorPista(
            "Las curvas medidas no son las de una pista de atletismo: las líneas no se han "
            "reconocido bien."
        )

    # La línea más cercana a la cámara pasa a ser la de referencia, también para las alturas.
    primera = float(lineas.min()) * ANCHO_CALLE
    _, altura, forma = _desarmar(x, curvas)
    altura -= forma.peralte * primera
    forma = forma.desplazar(primera)
    x = np.array([*x[:3], altura, forma.distancia, *x[5:FIJAS], *forma.curvaturas, *forma.cortes])
    calles = int(lineas.max() - lineas.min())
    residuo = _residuo_en(_juntar(giro, puntos, reserva, tamano), x, curvas, calles)
    if residuo > RESIDUO_MAXIMO:
        raise ErrorPista(
            "Las líneas de calle no encajan con una pista de atletismo: la medida no es fiable."
        )
    forma, camaras = _medir(giro, x, curvas, tamano)
    return PistaMedida(forma, camaras, giro.fiable, residuo, calles, x)


def _rayos_de_marcas(giro, observaciones, tamano) -> _Rayos:
    centro = np.array(tamano) / 2
    f = [o.fotograma for o in observaciones]
    plano = (np.array([o.px for o in observaciones]) - centro) / giro.focales[f, None]
    rayo = np.einsum("ni,nij->nj", np.column_stack([plano, np.ones(len(f))]), giro.rotaciones[f])
    rayo /= np.linalg.norm(rayo, axis=1, keepdims=True)
    return _Rayos(rayo, rayo, giro.focales[f], giro.rotaciones[f][:, 2])


def _errores_de_marcas(x, curvas, rayos: _Rayos, observaciones) -> np.ndarray:
    """Metros que fallan las distancias reglamentarias y la posición entre fotogramas."""
    rotacion, _, forma = _desarmar(x, curvas)
    u = _en_pista(x, curvas, _corregir_giro(rayos, rotacion, x[EXCESO]))[0]
    grupos: dict[tuple[int, int], list[int]] = {}
    for n, o in enumerate(observaciones):
        grupos.setdefault((o.calle, o.limite), []).append(n)
    medias = {clave: u[n].mean() for clave, n in grupos.items()}
    errores = [u[n] - medias[clave] for clave, n in grupos.items()]
    for calle in sorted({c for c, _ in grupos}):
        v = separacion_de_medida(forma, calle)
        for (a, b), metros in DISTANCIAS.items():
            if (calle, a) in medias and (calle, b) in medias:
                largo = forma.longitud(medias[calle, a], medias[calle, b], v)
                errores.append([abs(largo) - metros])
    return np.concatenate(errores)


def ajustar_con_marcas(
    pista: PistaMedida,
    giro: GiroCamara,
    puntos: dict[int, PuntosLinea],
    tamano: tuple[int, int],
    observaciones: list[Observacion],
) -> PistaMedida:
    """Repite el ajuste haciendo que las marcas de zona queden a 20 y 10 m."""
    uso, reserva = _separar_reserva(giro, puntos)
    todos = _repartir(_juntar(giro, puntos, uso, tamano), PUNTOS_AJUSTE)
    marcas = _rayos_de_marcas(giro, observaciones, tamano)
    x, curvas = pista.incognitas.copy(), len(pista.forma.curvaturas)
    curvatura_inicial = np.array(pista.forma.curvaturas)
    escala = np.array(
        [0.02, 0.01, 0.01, 0.05, 0.1, 0.1, 0.002, 0.01] + [0.002] * curvas + [2.0] * (curvas - 1)
    )
    libres = np.ones(len(x), bool)
    libres[FIJAS : FIJAS + curvas] = x[FIJAS : FIJAS + curvas] != 0
    for _ in range(4):
        v, huella, vale = _separaciones(x, curvas, todos)
        numero = np.round(v / ANCHO_CALLE)
        usar = vale & _paralelos(x, curvas, todos) & (ANCHO_CALLE / huella > PIXELES_ENTRE_LINEAS)
        usar &= (numero >= 0) & (numero <= pista.calles)
        # Cada punto se queda con su línea: al cambiar la escala, la más cercana puede ser otra.
        lineas = _repartir(todos[usar], PUNTOS_BUSQUEDA)
        objetivo = np.round(_separaciones(x, curvas, lineas)[0] / ANCHO_CALLE) * ANCHO_CALLE
        n_marcas = len(_errores_de_marcas(x, curvas, marcas, observaciones))
        peso = np.sqrt(PESO_MARCAS * len(lineas.rayo) / n_marcas)
        peso_previo = np.sqrt(PESO_PREVIO * len(lineas.rayo))

        def residuos(
            y,
            base=x,
            lineas=lineas,
            objetivo=objetivo,
            peso=peso,
            n=n_marcas,
            peso_previo=peso_previo,
        ):
            completo = base.copy()
            completo[libres] = y
            if np.any(np.diff(completo[FIJAS + curvas :]) < 1.0) or completo[3] < 0.3:
                return np.full(len(lineas.rayo) + n + 4 + curvas, 1e3)
            v, huella, _ = _separaciones(completo, curvas, lineas)
            e = (v - objetivo) / np.hypot(huella * ERROR_PIXELES, ERROR_PULSO) / 1.5
            m = _errores_de_marcas(completo, curvas, marcas, observaciones) / ERROR_MARCA
            previo = [
                completo[2] / ALABEO_TIPICO,
                (completo[5] - BRAZO_TIPICO) / BRAZO_DUDA,
                (completo[6] - PERALTE_TIPICO) / PERALTE_DUDA,
                completo[EXCESO] / EXCESO_DUDA,
            ]
            previo += list((completo[FIJAS : FIJAS + curvas] - curvatura_inicial) / CURVATURA_DUDA)
            previo = peso_previo * np.array(previo)
            # Una marca mal reconocida no puede arrastrar a las demás.
            m = np.sign(m) * np.sqrt(2 * (np.sqrt(1 + m**2) - 1))
            return np.concatenate([e / np.sqrt(1 + e**2), peso * m, previo])

        s = least_squares(
            residuos, x[libres], x_scale=escala[libres], max_nfev=25, ftol=1e-4, xtol=1e-5
        )
        cambio = np.max(abs(s.x - x[libres]) / escala[libres])
        x[libres] = s.x
        if cambio < 0.1:
            break
    # Un tramo corto entre curva y recta puede quedar muy abierto: aquí solo se descarta una
    # curva demasiado cerrada.
    if not _posible(x, curvas, menor=15.0, mayor=np.inf):
        raise ErrorPista("Las marcas de la zona no encajan con las líneas de calle.")
    residuo = _residuo_en(_juntar(giro, puntos, reserva, tamano), x, curvas, pista.calles)
    forma, camaras = _medir(giro, x, curvas, tamano)
    return PistaMedida(forma, camaras, giro.fiable, residuo, pista.calles, x)


def errores_de_zona(
    pista: PistaMedida, giro: GiroCamara, tamano: tuple[int, int], observaciones: list[Observacion]
) -> dict[tuple[int, int, int], float]:
    """Metros que falla cada distancia reglamentaria: (calle, límite, límite) -> error."""
    x, curvas = pista.incognitas, len(pista.forma.curvaturas)
    errores = {}
    for calle in sorted({o.calle for o in observaciones}):
        for a, b in DISTANCIAS:
            par = [o for o in observaciones if o.calle == calle and o.limite in (a, b)]
            if {o.limite for o in par} == {a, b}:
                rayos = _rayos_de_marcas(giro, par, tamano)
                errores[calle, a, b] = float(_errores_de_marcas(x, curvas, rayos, par)[-1])
    return errores
