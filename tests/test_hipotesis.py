from dataclasses import replace

import numpy as np
import pytest

from relevos.conocidas import PistaConocida
from relevos.geometria import ANCHO_CALLE
from relevos.hipotesis import MarcaVista, casar, color_de_marca, ordenar_hipotesis
from relevos.zona import DETALLE, Marca, Ortofoto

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
