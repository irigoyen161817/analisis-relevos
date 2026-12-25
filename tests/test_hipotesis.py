from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from sintetico_plano import pintar, toma_plano

from relevos import hipotesis as modulo
from relevos.conocidas import PistaConocida
from relevos.geometria import ANCHO_CALLE
from relevos.hipotesis import (
    MarcaVista,
    acuerdo,
    casar,
    color_de_marca,
    cumple,
    errores_por_calle,
    medir_con_plano,
    ordenar_hipotesis,
)
from relevos.video import InfoVideo
from relevos.zona import DETALLE, Fotos, Marca, Medida, Ortofoto, PlanoUsado, Toma, Zona

PLANO = PistaConocida("PRUEBA", 36.5, 84.39)
CON_COLORES = replace(PLANO, colores=("amarillo", "blanco", "amarillo"))
AZUL, AMARILLO, BLANCO, SOMBRA = (150, 110, 70), (40, 200, 235), (235, 235, 235), (60, 50, 42)


def marcas_de(posta, calles=range(1, 9), limites=(0, 1, 2), corridas=0.0, ruido=0.0):
    rng = np.random.default_rng(posta)
    colores = CON_COLORES.colores
    return [
        MarcaVista(
            calle,
            (PLANO.marca(calle, posta, n) + corridas + rng.uniform(-ruido, ruido)) % PLANO.vuelta,
            12.0,
            colores[n],
        )
        for calle in calles
        for n in limites
    ]


@pytest.mark.parametrize("plano", [PLANO, CON_COLORES])
@pytest.mark.parametrize("posta", [1, 2, 3])
def test_reconoce_la_posta(posta, plano):
    marcas = marcas_de(posta, calles=range(2, 7), corridas=0.8, ruido=0.05)
    mejor = ordenar_hipotesis(marcas, plano, (0, 8))[0]
    assert (mejor.posta, mejor.corre) == (posta, 0)
    assert mejor.desplazamiento == pytest.approx(0.8, abs=0.05)
    assert len(mejor.pares) == 15 and not mejor.sueltas


def test_el_color_distingue_el_final_de_la_linea_central():
    # Tres finales amarillos: sin mirar el color casan mejor con el centro de otra zona.
    marcas = marcas_de(3, calles=range(3, 6), limites=[2])
    assert 1 in {n for h in ordenar_hipotesis(marcas, PLANO, (0, 8)) for _, n in h.pares}
    hipotesis = ordenar_hipotesis(marcas, CON_COLORES, (0, 8))
    assert hipotesis
    assert {n for h in hipotesis for _, n in h.pares} <= {0, 2}


def test_una_marca_de_color_dudoso_puede_ser_cualquiera():
    marcas = [replace(m, color=None) for m in marcas_de(2)]
    assert len(ordenar_hipotesis(marcas, CON_COLORES, (0, 8))[0].pares) == 24


def test_las_lineas_vistas_limitan_la_cuenta():
    # La cuenta va una calle corta: se ven las líneas 0 a 7 y el encaje las llama -1 a 6.
    marcas = [replace(m, calle=m.calle - 1) for m in marcas_de(1, calles=range(1, 8))]
    hipotesis = ordenar_hipotesis(marcas, PLANO, (-1, 6))
    assert {h.corre for h in hipotesis} == {1, 2}
    buena = next(h for h in hipotesis if h.corre == 1 and h.posta == 1)
    assert {m.calle for m, _ in buena.pares} == set(range(1, 8))
    assert buena.desplazamiento == pytest.approx(0, abs=1e-6)


def test_no_cuentan_las_marcas_fuera_de_las_lineas_vistas():
    vistas = ordenar_hipotesis(marcas_de(1), PLANO, (1, 7))
    sin_correr = next(h for h in vistas if h.corre == 0 and h.posta == 1)
    assert {m.calle for m, _ in sin_correr.pares} == set(range(2, 8))


def test_una_marca_suelta_no_arrastra_a_las_demas():
    buenas = marcas_de(1, calles=[3, 4, 5, 6, 7], limites=[2])
    mala = MarcaVista(5, PLANO.marca(5, 1, 0) + 1.5, 30.0, None)
    hipotesis = casar([mala, *buenas], PLANO, posta=1, corre=0)
    assert hipotesis.sueltas == [mala]
    assert [m for m, _ in hipotesis.pares] == buenas
    assert hipotesis.desplazamiento == pytest.approx(0, abs=1e-6)


def test_dos_marcas_no_comparten_sitio():
    buenas = marcas_de(1, calles=[3, 4, 5], limites=[2])
    doble = replace(buenas[1], s=buenas[1].s + 0.2)
    hipotesis = casar([*buenas, doble], PLANO, posta=1, corre=0)
    assert hipotesis.sueltas == [doble]


def test_el_alcance_limita_el_desplazamiento():
    marcas = marcas_de(1, corridas=5.0)
    assert casar(marcas, PLANO, 1, 0).desplazamiento == pytest.approx(5.0)
    assert abs(casar(marcas, PLANO, 1, 0, alcance=2.0).desplazamiento) <= 2.35


def test_las_marcas_casan_aunque_la_zona_cruce_el_origen():
    girado = replace(PLANO, meta=300.0)
    marcas = [
        MarcaVista(c, girado.marca(c, 1, n), 12.0, None) for c in range(1, 9) for n in range(3)
    ]
    mejor = ordenar_hipotesis(marcas, girado, (0, 8))[0]
    assert mejor.posta == 1 and len(mejor.pares) == 24


@pytest.mark.parametrize(
    ("posta", "limite", "lineas"), [(2, 0, (2, 6)), (2, 0, (2, 7)), (1, 2, (2, 6))]
)
def test_con_un_solo_tipo_de_marca_decide_el_encaje(posta, limite, lineas):
    # Otras postas explican las mismas marcas, pero llevando la cámara de la recta a la curva.
    marcas = marcas_de(posta, limites=[limite])
    s = CON_COLORES.marca(4, posta, limite)
    hipotesis = ordenar_hipotesis(marcas, CON_COLORES, lineas, s)
    assert (hipotesis[0].posta, hipotesis[0].corre) == (posta, 0)


@pytest.mark.parametrize("media_vuelta", [0, 1])
def test_la_posicion_en_la_curva_no_se_da_por_segura(media_vuelta):
    # El encaje puede dejar la cámara en cualquier punto de la curva, y en la de enfrente.
    corridas = -70.0 + media_vuelta * PLANO.vuelta / 2
    marcas = marcas_de(1, corridas=corridas)
    s = (95.0 + corridas) % PLANO.vuelta
    mejor = ordenar_hipotesis(marcas, PLANO, (0, 8), s)[0]
    assert mejor.posta == 1 and len(mejor.pares) == 24


def test_no_se_pierde_la_posta_aunque_el_encaje_deje_la_camara_lejos_de_la_recta():
    # La cámara está cerca de la recta y el encaje la deja 53 m antes, en plena curva.
    marcas = marcas_de(1, corridas=-53.0)
    mejor = ordenar_hipotesis(marcas, PLANO, (0, 8), 116.0 - 53.0)[0]
    assert mejor.posta == 1 and len(mejor.pares) == 24


def test_a_igual_numero_de_marcas_gana_la_que_las_deja_mas_cerca():
    marcas = marcas_de(1, calles=[2, 3, 4, 5], limites=[0, 2])
    apartadas = [replace(m, s=m.s + 0.3 * (-1) ** k) for k, m in enumerate(marcas)]
    cerca, lejos = (casar(m, PLANO, 1, 0, tolerancia=0.7) for m in (marcas, apartadas))
    assert cerca.peso == lejos.peso
    assert acuerdo(cerca, PLANO) == pytest.approx(cerca.peso)
    assert acuerdo(lejos, PLANO) < cerca.peso - 1


def test_el_acuerdo_no_depende_del_desplazamiento_comun():
    marcas = marcas_de(1, calles=[2, 3, 4], corridas=0.4)
    hipotesis = casar(marcas, PLANO, 1, 0)
    assert acuerdo(hipotesis, PLANO) == pytest.approx(hipotesis.peso)


@pytest.mark.parametrize("marcas", [[], marcas_de(1, calles=[4], limites=[0, 1])])
def test_sin_marcas_suficientes_no_hay_hipotesis(marcas):
    assert ordenar_hipotesis(marcas, PLANO, (0, 8)) == []


# Azul vivo, y el azul gris y el rojo de las pistas gastadas.
@pytest.mark.parametrize("pista", [AZUL, (142, 128, 122), (70, 80, 160)])
@pytest.mark.parametrize(
    ("tinta", "esperado"), [(AMARILLO, "amarillo"), (BLANCO, "blanco"), (SOMBRA, None)]
)
def test_color_de_una_marca(tinta, esperado, pista):
    imagen = np.full((int(2 * ANCHO_CALLE / DETALLE), 200, 3), pista, np.uint8)
    imagen[:, 99:102] = tinta
    orto = Ortofoto(imagen, np.ones(imagen.shape[:2], bool), 50.0, 0.0, 2, 2)
    assert color_de_marca(orto, Marca(1, 50.0 + 100 * DETALLE, 20.0)) == esperado


def test_una_marca_blanca_debil_no_tiene_color():
    imagen = np.full((int(2 * ANCHO_CALLE / DETALLE), 200, 3), AZUL, np.uint8)
    imagen[:, 99:102] = (165, 125, 85)
    orto = Ortofoto(imagen, np.ones(imagen.shape[:2], bool), 0.0, 0.0, 2, 2)
    assert color_de_marca(orto, Marca(0, 100 * DETALLE, 4.0)) is None


def test_el_error_de_una_calle_no_la_tiene_en_cuenta():
    # Todas corridas 0,4 m, y la 3 además 0,5 m medidos por su calle, más larga que el borde.
    marcas = marcas_de(1, calles=[2, 3, 4, 5], limites=[0], corridas=0.4)
    por_calle = 36.5 / (36.5 + 2 * ANCHO_CALLE + 0.2)
    marcas[1] = replace(marcas[1], s=marcas[1].s + 0.5 * por_calle)
    errores = errores_por_calle(casar(marcas, PLANO, 1, 0, tolerancia=0.6), PLANO)
    assert errores == pytest.approx({2: 0, 3: 0.5, 4: 0, 5: 0}, abs=1e-6)


def test_una_marca_debil_no_sirve_para_comprobar_su_calle():
    marcas = marcas_de(1, calles=[2, 3, 4], limites=[0])
    marcas[0] = replace(marcas[0], fuerza=4.0)
    assert set(errores_por_calle(casar(marcas, PLANO, 1, 0), PLANO)) == {3, 4}


@pytest.mark.parametrize(("corrida", "color"), [(0.6, "amarillo"), (1.0, None)])
def test_una_calle_que_sus_marcas_contradicen_no_se_da_por_buena(corrida, color):
    # Tan lejos ya no casan, y sin esto la calle parecería una de las que no se pueden comprobar.
    marcas = marcas_de(1, calles=[2, 3, 4, 5, 6], limites=[0], corridas=0.2)
    marcas[3] = replace(marcas[3], s=marcas[3].s + corrida, color=color)
    errores = errores_por_calle(casar(marcas, CON_COLORES, 1, 0, 0.45), CON_COLORES)
    assert errores[5] == pytest.approx(corrida * CON_COLORES.metros_por_s(5, marcas[3].s), abs=0.01)
    assert max(errores[c] for c in (2, 3, 4, 6)) < 0.01


@pytest.mark.parametrize(
    "cambio", [{"fuerza": 4.0}, {"color": "blanco"}, {"s": PLANO.marca(5, 1, 0) + 2.5}]
)
def test_una_mancha_no_contradice_a_su_calle(cambio):
    # Débil, de otro color o lejos de cualquier marca de la zona.
    marcas = marcas_de(1, calles=[2, 3, 4], limites=[0])
    mancha = MarcaVista(5, PLANO.marca(5, 1, 0) + 0.8, 12.0, "amarillo")
    hipotesis = casar([*marcas, replace(mancha, **cambio)], CON_COLORES, 1, 0, 0.45)
    assert len(hipotesis.sueltas) == 1
    assert set(errores_por_calle(hipotesis, CON_COLORES)) == {2, 3, 4}


def test_una_sola_calle_no_se_puede_comprobar():
    assert errores_por_calle(casar(marcas_de(1, calles=[4]), PLANO, 1, 0), PLANO) == {}


@pytest.mark.parametrize(
    ("buenas", "malas", "sueltas", "vale"),
    [(3, 0, 2, True), (2, 0, 0, False), (2, 2, 0, False), (3, 2, 1, True), (3, 0, 12, False)],
)
def test_cuando_se_acepta_el_plano(buenas, malas, sueltas, vale):
    calles = range(1, 1 + buenas + malas)
    hipotesis = casar(marcas_de(1, calles=calles, limites=[2]), PLANO, 1, 0)
    hipotesis.sueltas = [MarcaVista(1, 0.0, 9.0, None)] * sueltas
    errores = {calle: 0.1 if calle <= buenas else 0.5 for calle in calles}
    assert cumple(hipotesis, errores) is vale


def test_en_la_medida_con_plano_solo_faltan_las_calles_que_no_cumplen():
    zonas = [Zona(k, -10.0, 10.0, 20.0) for k in range(5)]
    usado = PlanoUsado("PRUEBA", 1, None)
    medida = Medida(None, zonas, 1, {1: 0.1, 2: 0.6}, None, plano=usado)
    assert [z.calle for z in medida.zonas_fiables] == [0, 1, 3, 4]
    assert Medida(None, zonas, 1, {1: 0.1, 2: 0.6}, None).zonas_fiables == [zonas[1]]


@pytest.mark.parametrize(("sueltas", "ajustes"), [(2, 3), (20, 1)])
def test_no_se_sigue_afinando_lo_que_no_puede_valer(monkeypatch, sueltas, ajustes):
    # Las marcas siguen a 1 m de su sitio: solo se repite si casan más de las que sobran.
    buenas = marcas_de(1, calles=[3, 4, 5], corridas=1.0)
    malas = [MarcaVista(4, PLANO.marca(4, 1, 0) + 4 + 1.1 * k, 12.0, None) for k in range(sueltas)]
    hechos = []
    monkeypatch.setattr(modulo, "_mover", lambda encaje, _: encaje)
    monkeypatch.setattr(modulo, "ajustar", lambda encaje, *_, **__: hechos.append(1) or encaje)
    monkeypatch.setattr(modulo, "_ver_marcas", lambda *_: (None, [*buenas, *malas]))
    monkeypatch.setattr(modulo, "lineas_vistas", lambda *_: (0, 8))
    encaje, datos = SimpleNamespace(plano=PLANO), SimpleNamespace(fotogramas=[0])
    solucion = modulo._afinar(encaje, casar(buenas, PLANO, 1, 0), None, datos)
    assert len(solucion.hipotesis.pares) == 9 and len(solucion.hipotesis.sueltas) == sueltas
    assert len(hechos) == ajustes


def preparada(monkeypatch, s, v, posta, plano=PLANO):
    """Toma lista para medir, con las marcas pintadas y las parejas ya buscadas."""
    toma = toma_plano(plano, s, v, distorsion=-0.035, camina=0.3, torcido=1.0, n=16)
    monkeypatch.setattr(modulo, "emparejar", lambda *_: toma.parejas)
    n = len(toma.camaras)
    info = InfoVideo("v.mp4", *toma.tamano, n, 60.0, np.arange(n) / 60)
    return toma, Toma(info, toma.giro, Fotos(pintar(toma, posta), 1.0), toma.puntos, toma.tamano)


@pytest.mark.lento
@pytest.mark.parametrize(
    ("s", "v", "posta"),
    [(100.0, -2.5, 1), (100.0, 12.8, 1), (113.0, -2.0, 1), (190.0, -3.0, 2), (300.0, 14.0, 3)],
)
def test_la_zona_queda_en_su_sitio(monkeypatch, s, v, posta):
    toma, lista = preparada(monkeypatch, s, v, posta)
    medida, motivo = medir_con_plano(CON_COLORES, lista)
    assert medida is not None, motivo
    assert (medida.plano.alias, medida.plano.posta) == ("PRUEBA", posta)
    assert medida.sentido == (1 if v > 0 else -1)
    assert len(medida.errores) >= 3 and max(medida.errores.values()) < 0.2
    vistas = 0
    for zona in medida.zonas:
        numero = zona.calle + 1 if v < 0 else 8 - zona.calle
        assert medida.plano.numeros is None or medida.plano.numeros[zona.calle] == numero
        centro = (numero - 0.5) * ANCHO_CALLE
        for limite, u in enumerate((zona.inicio, zona.centro, zona.fin)):
            # El sitio en el que se ve, en el fotograma en el que sale más centrado.
            px = np.array(
                [toma.ver(i, PLANO.marca(numero, posta, limite), centro) for i in toma.puntos]
            )
            if u is None or not np.isfinite(px).any():
                continue
            k = int(np.nanargmin(abs(px[:, 0] - 640)))
            medido = medida.pista.a_pista(list(toma.puntos)[k], px[k][None])[0]
            if abs(medido[0]) < 15:
                assert medido[0] == pytest.approx(u, abs=0.15)
                vistas += 1
    assert vistas >= 6


@pytest.mark.lento
def test_otra_pista_no_se_acepta(monkeypatch):
    otra = PistaConocida("OTRA", 30.0, 104.8)
    _, lista = preparada(monkeypatch, 80.0, -2.5, 1, plano=otra)
    medida, motivo = medir_con_plano(CON_COLORES, lista)
    assert medida is None
    assert motivo


@pytest.mark.lento
def test_sin_borde_a_la_vista_no_se_da_el_numero(monkeypatch):
    # Con la zona en plena curva y sin las líneas 0, 1, 7 y 8, otra cuenta corrida encaja igual.
    girado = replace(CON_COLORES, meta=-40.0)
    toma, lista = preparada(monkeypatch, 57.0, -2.5, 1, plano=girado)
    for i, puntos in lista.puntos.items():
        lineas = np.array(
            [toma.ver(i, toma.s + np.arange(-40, 40, 0.1), k * ANCHO_CALLE) for k in range(9)]
        )
        lineas = np.nan_to_num(lineas, nan=1e6)
        cerca = np.array([np.linalg.norm(lineas - p, axis=2).min(axis=1) for p in puntos.px])
        dentro = np.isin(cerca.argmin(axis=1), range(2, 7)) & (cerca.min(axis=1) < 4)
        lista.puntos[i] = replace(puntos, px=puntos.px[dentro], direccion=puntos.direccion[dentro])
    medida, motivo = medir_con_plano(girado, lista)
    assert medida is not None, motivo
    assert medida.plano.numeros is None
