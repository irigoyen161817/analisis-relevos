import numpy as np
import pytest
from sintetico import CALLES, crear_escena, mixta, zonas_de

from relevos.geometria import FormaPista
from relevos.pista import ErrorPista, Observacion, PistaMedida
from relevos.video import info_video
from relevos.zona import (
    Marca,
    Zona,
    buscar_marcas,
    cargar_fotos,
    crear_ortofoto,
    exigir_calles,
    localizar_marcas,
    medir_video,
    reconocer_zonas,
)

# Las tres postas: final de curva, entrada en curva y final de curva otra vez, vistas desde
# dentro o desde fuera, y zonas enteras en recta o en curva.
POSTAS = {
    "curva_a_recta": mixta(6.0, -1 / 37, 3.0),
    "recta_a_curva": mixta(6.0, -1 / 37, 0.0, recta_despues=False),
    "curva": mixta(6.0, 1 / 40),
    "recta": mixta(6.0, 0.0),
    "doble_radio": FormaPista(6.0, (-1 / 27, -1 / 40), (2.0,)),
}


def marcas_de(forma, escalon, sentido, calles=range(CALLES), visibles=(-25, 25), ajenas=()):
    zonas = zonas_de(forma, 5.0 * sentido, escalon, sentido)
    marcas = [Marca(k, u) for k in calles for u in zonas[k] if visibles[0] < u < visibles[1]]
    return zonas, marcas + [Marca(k, u) for k, u in ajenas]


def comprobar(zonas, reales, minimo):
    vistas = 0
    for z in zonas:
        for medido, real in zip((z.inicio, z.centro, z.fin), reales[z.calle], strict=True):
            if medido is not None:
                assert medido == pytest.approx(real, abs=0.05)
                vistas += 1
    assert vistas >= minimo


@pytest.mark.parametrize("sentido", [1, -1])
@pytest.mark.parametrize("escalon", [0.0, 3.8, -4.5])
@pytest.mark.parametrize("posta", POSTAS)
def test_reconoce_la_zona_en_cualquier_posta(posta, escalon, sentido):
    forma = POSTAS[posta]
    reales, marcas = marcas_de(forma, escalon, sentido)
    zonas = reconocer_zonas(marcas, forma)
    assert {np.sign(z.fin - z.inicio) for z in zonas if z.inicio and z.fin} == {sentido}
    comprobar(zonas, reales, minimo=0.8 * len(marcas))


@pytest.mark.parametrize("sentido", [1, -1])
def test_el_giro_desempata_si_solo_se_ven_tramos_de_20_m(sentido):
    # Sin ningún final a la vista, inicio y centro son intercambiables.
    forma = POSTAS["curva"]
    reales = zonas_de(forma, 0.0, 3.5, sentido)
    marcas = [Marca(k, u) for k in range(1, 5) for u in reales[k][:2]]
    zonas = reconocer_zonas(marcas, forma, sentido)
    assert all(z.fin is None for z in zonas)
    comprobar(zonas, reales, minimo=8)


@pytest.mark.parametrize("sentido", [1, -1])
def test_sin_finales_ni_giro_no_se_inventa_el_sentido(sentido):
    forma = POSTAS["curva"]
    reales = zonas_de(forma, 0.0, 3.5, sentido)
    marcas = [Marca(k, u) for k in range(1, 5) for u in reales[k][:2]]
    with pytest.raises(ErrorPista, match="hacia dónde"):
        reconocer_zonas(marcas, forma)


def test_las_marcas_mandan_sobre_el_giro():
    forma = POSTAS["curva"]
    reales, marcas = marcas_de(forma, 3.8, 1)
    comprobar(reconocer_zonas(marcas, forma, sentido=-1), reales, minimo=14)


def test_no_confunde_las_marcas_ajenas():
    rng = np.random.default_rng(5)
    ajenas = [
        (int(k), float(u))
        for k, u in zip(rng.integers(0, 6, 9), rng.uniform(-25, 25, 9), strict=True)
    ]
    forma = POSTAS["curva_a_recta"]
    reales, marcas = marcas_de(forma, 3.8, 1, ajenas=ajenas)
    comprobar(reconocer_zonas(marcas, forma), reales, minimo=14)


@pytest.mark.parametrize("escala", [0.8, 1.3])
def test_reconoce_aunque_la_primera_medida_falle(escala):
    # Antes de usar las marcas, las distancias a lo largo pueden fallar un 30 %.
    forma = POSTAS["recta"]
    _, marcas = marcas_de(forma, 3.8, 1)
    estiradas = [Marca(m.calle, m.u * escala) for m in marcas]
    zonas = reconocer_zonas(estiradas, forma)
    assert sum(z.inicio is not None and z.centro is not None for z in zonas) >= 4
    for z in zonas:
        if z.inicio is not None and z.centro is not None:
            assert z.centro - z.inicio == pytest.approx(20 * escala, abs=0.05)


def test_con_el_giro_basta_media_zona():
    # Un único final a la vista podría ser una mancha: sin giro no se decide.
    forma = POSTAS["curva"]
    reales, marcas = marcas_de(forma, 4.0, 1, visibles=(-25, 8.0))
    zonas = reconocer_zonas(marcas, forma, sentido=1)
    comprobar(zonas, reales, minimo=9)


@pytest.mark.parametrize("calles", [[], [2], [2, 3]])
def test_con_pocas_calles_no_hay_zona(calles):
    _, marcas = marcas_de(POSTAS["recta"], 3.8, 1, calles=calles)
    assert reconocer_zonas(marcas, POSTAS["recta"]) == []


def test_manchas_debiles_no_son_una_zona():
    _, marcas = marcas_de(POSTAS["recta"], 3.8, 1)
    debiles = [Marca(m.calle, m.u, 3.5) for m in marcas]
    assert reconocer_zonas(debiles, POSTAS["recta"]) == []


def test_marcas_sueltas_no_son_una_zona():
    rng = np.random.default_rng(2)
    marcas = [
        Marca(int(k), float(u))
        for k, u in zip(rng.integers(0, 6, 10), rng.uniform(-25, 25, 10), strict=True)
    ]
    assert reconocer_zonas(marcas, POSTAS["recta"]) == []


@pytest.fixture(scope="module", params=["amarilla", "blanca"])
def vista(request, tmp_path_factory):
    """Vista cenital con la cámara conocida: aquí solo se prueba la detección."""
    color = {"amarilla": (40, 200, 235), "blanca": (235, 235, 235)}[request.param]
    escena = crear_escena(
        tmp_path_factory.mktemp("zona") / "e.mp4",
        curvatura=-1 / 37,
        transicion=3.0,
        distancia=5.0,
        fps=30,
        giro_grados=110,
        escalon=3.5,
        color_zona=color,
        atletas=True,
    )
    fotos = cargar_fotos(info_video(escena.ruta), range(0, 60, 4))
    pista = PistaMedida(escena.forma, escena.camaras, np.ones(60, bool), 0.0, CALLES, np.zeros(0))
    return escena, fotos, pista, crear_ortofoto(fotos, pista)


def marcas_visibles(escena, orto):
    visibles = []
    for calle, limites in escena.zonas.items():
        for limite, u in enumerate(limites):
            if abs(u) < 20 and orto.se_ve(calle, u):
                visibles.append((calle, limite, u))
    return visibles


def test_encuentra_las_marcas_de_cada_calle(vista):
    escena, _, _, orto = vista
    marcas = buscar_marcas(orto)
    reales = marcas_visibles(escena, orto)
    assert len(reales) >= 8
    halladas = [
        any(m.calle == calle and abs(m.u - u) < 0.12 for m in marcas) for calle, _, u in reales
    ]
    assert np.mean(halladas) >= 0.8


def test_ni_los_atletas_ni_las_lineas_de_calle_son_marcas(vista):
    escena, _, _, orto = vista
    falsas = [
        m
        for m in buscar_marcas(orto)
        if m.calle in escena.zonas and all(abs(m.u - u) > 0.3 for u in escena.zonas[m.calle])
    ]
    # La textura del suelo da alguna mancha, pero ninguna tan clara como la pintura.
    assert all(m.fuerza < 8 for m in falsas)


def test_localiza_cada_marca_en_varios_fotogramas(vista):
    escena, fotos, pista, _ = vista
    zonas = [Zona(k, *[u if abs(u) < 15 else None for u in z]) for k, z in escena.zonas.items()]
    observaciones = localizar_marcas(fotos, pista, zonas)
    assert len({(o.calle, o.limite) for o in observaciones}) >= 7
    errores = [
        pista.a_pista(o.fotograma, np.array([o.px]))[0, 0] - escena.zonas[o.calle][o.limite]
        for o in observaciones
    ]
    assert np.median(np.abs(errores)) < 0.04
    assert np.percentile(np.abs(errores), 90) < 0.12


def test_mide_la_zona_desde_el_video(tmp_path):
    escena = crear_escena(
        tmp_path / "e.mp4", curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110,
        escalon=3.5, atletas=True, sentido=-1, centro=-3.0,
    )  # fmt: skip
    medida = medir_video(info_video(escena.ruta))
    assert medida.sentido == -1
    assert medida.error_zona_m < 0.3
    assert len(medida.zonas) >= 4


def test_rayas_que_no_son_la_zona_no_dan_una_medida_falsa(tmp_path):
    # Con la misma proporción que la zona, pero a 17 y 8,5 m: las calles coinciden entre sí.
    escena = crear_escena(
        tmp_path / "e.mp4", curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110,
        escalon=3.5, largos=(17.0, 8.5),
    )  # fmt: skip
    with pytest.raises(ErrorPista, match="no encajan"):
        medir_video(info_video(escena.ruta))


def observaciones_en(calles, limites=(0, 1)):
    return [Observacion(k, n, 0, (100.0, 100.0)) for k in calles for n in limites]


@pytest.mark.parametrize("vistas", [[], observaciones_en([1]), observaciones_en(range(5), (0,))])
def test_si_se_pierden_las_marcas_se_explica(vistas):
    with pytest.raises(ErrorPista, match="zona"):
        exigir_calles(vistas)


def test_tres_calles_con_dos_limites_bastan():
    exigir_calles(observaciones_en([0, 2, 3]))


def test_sin_marcas_de_zona_no_hay_medida(tmp_path):
    ruta = tmp_path / "e.mp4"
    escena = crear_escena(ruta, fps=30, segundos=1.5, zonas=False)
    with pytest.raises(ErrorPista, match="zona"):
        medir_video(info_video(escena.ruta))
