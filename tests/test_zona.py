import numpy as np
import pytest
from sintetico import CALLES, avanzar, crear_escena, mixta, separacion_de_medida, zonas_de

from relevos.geometria import ANCHO_CALLE, Camara, FormaPista, rotacion_mirando
from relevos.medida import medir_video
from relevos.pista import ErrorPista, Observacion, PistaMedida
from relevos.video import info_video
from relevos.zona import (
    DETALLE,
    Fotos,
    Marca,
    Medida,
    Ortofoto,
    Zona,
    _recortar,
    buscar_marcas,
    cargar_fotos,
    crear_ortofoto,
    decidir_sentido,
    error_de_zona,
    exigir_calles,
    localizar_marcas,
    reconocer_zonas,
    sentido_del_giro,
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


def comprobar(zonas, reales, minimo, margen=0.05):
    vistas = 0
    for z in zonas:
        for medido, real in zip((z.inicio, z.centro, z.fin), reales[z.calle], strict=True):
            if medido is not None:
                assert medido == pytest.approx(real, abs=margen)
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


def marcas_antiguas(forma, zonas):
    """Hasta 2018 la zona empezaba a 10 m de la línea central, que aquí se ha borrado."""
    antiguas = {}
    for k, (inicio, centro, fin) in zonas.items():
        lado = np.sign(fin - inicio)
        viejo = avanzar(forma, centro, -10.0 * lado, separacion_de_medida(forma, k))
        antiguas[k] = (inicio, viejo, fin)
    return antiguas


@pytest.mark.parametrize("sentido", [1, -1])
def test_si_el_giro_contradice_a_las_marcas_no_hay_medida(sentido):
    # Al revés, las marcas antiguas también están a 20 y 10 m.
    forma = POSTAS["curva_a_recta"]
    pintadas = marcas_antiguas(forma, zonas_de(forma, 0.0, 3.5, sentido))
    marcas = [Marca(k, u) for k, limites in pintadas.items() for u in limites if abs(u) < 25]
    zonas = reconocer_zonas(marcas, forma, sentido)
    with pytest.raises(ErrorPista, match="contrario"):
        decidir_sentido(marcas, forma, zonas, sentido)


@pytest.mark.parametrize("sentido", [1, -1])
def test_sin_giro_se_avisa_de_que_el_sentido_sale_solo_de_las_marcas(sentido):
    forma = POSTAS["curva"]
    _, marcas = marcas_de(forma, 3.8, sentido)
    zonas = reconocer_zonas(marcas, forma)
    hallado, avisos = decidir_sentido(marcas, forma, zonas, 0)
    assert hallado == sentido
    assert len(avisos) == 1 and "apenas gira" in avisos[0]


def test_si_el_giro_y_las_marcas_coinciden_no_hay_aviso():
    forma = POSTAS["curva"]
    _, marcas = marcas_de(forma, 3.8, -1)
    zonas = reconocer_zonas(marcas, forma, -1)
    assert decidir_sentido(marcas, forma, zonas, -1) == (-1, [])


def test_si_decide_el_giro_se_avisa():
    forma = POSTAS["curva"]
    reales = zonas_de(forma, 0.0, 3.5, 1)
    marcas = [Marca(k, u) for k in range(1, 5) for u in reales[k][:2]]
    zonas = reconocer_zonas(marcas, forma, 1)
    sentido, avisos = decidir_sentido(marcas, forma, zonas, 1)
    assert sentido == 1
    assert len(avisos) == 1 and "giro del móvil" in avisos[0]


@pytest.mark.parametrize(("grados", "esperado"), [(60, 1), (-60, -1), (10, 0)])
def test_el_giro_a_la_derecha_es_correr_hacia_u_positivo(grados, esperado):
    rumbos = np.radians(np.linspace(-grados / 2, grados / 2, 9))
    camaras = [Camara(1.6, rotacion_mirando(r, -0.07, 0.0), 1000.0, (640, 360)) for r in rumbos]
    pista = PistaMedida(POSTAS["recta"], camaras, np.ones(9, bool), 0.0, CALLES, np.zeros(0))
    assert sentido_del_giro(pista) == esperado


@pytest.mark.parametrize("posta", POSTAS)
def test_el_error_de_una_calle_es_lo_que_falla_su_peor_distancia(posta):
    forma = POSTAS[posta]
    inicio, centro, fin = zonas_de(forma, 0.0)[3]
    v = separacion_de_medida(forma, 3)
    assert error_de_zona(Zona(3, inicio, centro, fin), forma) < 0.01
    movido = avanzar(forma, fin, 0.5, v)
    assert error_de_zona(Zona(3, inicio, centro, movido), forma) == pytest.approx(0.5, abs=0.01)
    assert error_de_zona(Zona(3, inicio, None, movido), forma) == pytest.approx(0.5, abs=0.01)


def test_con_un_solo_limite_no_se_puede_comprobar_la_calle():
    assert error_de_zona(Zona(3, None, 1.0, None), POSTAS["recta"]) is None


def medida_con(errores):
    zonas = [Zona(k, -10.0, 10.0, 20.0) for k in (1, 2, 3)]
    return Medida(None, zonas, 1, errores, None)


def test_cada_calle_vale_segun_su_propio_error():
    medida = medida_con({1: 0.31, 2: 0.3, 3: 0.05})
    assert [z.calle for z in medida.zonas_fiables] == [2, 3]
    assert medida.fiable


def test_una_calle_sin_comprobar_solo_vale_si_cumplen_todas():
    assert [z.calle for z in medida_con({1: 0.1, 2: 0.2}).zonas_fiables] == [1, 2, 3]
    assert [z.calle for z in medida_con({1: 0.1, 2: 0.6}).zonas_fiables] == [1]


def test_sin_ninguna_calle_comprobada_no_hay_medida_fiable():
    medida = medida_con({})
    assert medida.zonas_fiables == []
    assert not medida.fiable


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


def en_un_proceso(color):
    """Los tests de cada color van juntos, para no generar la vista varias veces."""
    return pytest.param(color, marks=pytest.mark.xdist_group(f"vista {color}"))


@pytest.fixture(scope="module", params=[en_un_proceso("amarilla"), en_un_proceso("blanca")])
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


AZUL, AZUL_OSCURO, SETO = (150, 110, 70), (125, 90, 55), (50, 120, 70)
ROJO, CESPED, CEMENTO = (70, 80, 170), (60, 130, 95), (150, 155, 160)


def a_la_sombra(color, luz):
    return tuple(luz * c for c in color)


def con_bruma(color, parte):
    return tuple((1 - parte) * c + parte * 200 for c in color)


def vista_pintada(suelos, distinguidas):
    """Vista cenital con una raya blanca en u = 0 en cada calle; `suelos` da su color."""
    v0 = -ANCHO_CALLE / 2
    alto = int((len(suelos) + 1) * ANCHO_CALLE / DETALLE)
    ruido = np.random.default_rng(4).normal(0, 1.5, (alto, 600, 3))
    imagen = np.zeros((alto, 600, 3))
    calles = (np.arange(alto) * DETALLE + v0) // ANCHO_CALLE
    for calle, suelo in enumerate(suelos):
        imagen[calles == calle] = suelo
    imagen[:, 299:302] = 235
    imagen = np.clip(imagen + ruido, 0, 255).astype(np.uint8)
    vista = np.ones(imagen.shape[:2], bool)
    return Ortofoto(imagen, vista, -300 * DETALLE, v0, len(suelos), distinguidas)


def test_la_vista_cenital_es_la_mediana_de_lo_que_ve_cada_fotograma():
    # Ruido, para que se note cualquier píxel perdido; una cámara mira de lado y ve poca pista.
    forma, rng = FormaPista(5.0, (-1 / 37,)), np.random.default_rng(0)
    camaras = [
        Camara(1.6, rotacion_mirando(np.radians(giro), np.radians(8), 0.0), 300.0, (160, 90))
        for giro in (-50, -10, 0, 12, 75)
    ]
    fotos = Fotos({i: rng.integers(0, 256, (180, 320, 3), np.uint8) for i in range(5)}, 1.0)
    pista = PistaMedida(forma, camaras, np.ones(5, bool), 0.0, 4, np.zeros(0))
    orto = crear_ortofoto(fotos, pista, calles_de_mas=0)

    alto, ancho = orto.vista.shape
    us, vs = orto.u0 + np.arange(ancho) * DETALLE, orto.v0 + np.arange(alto) * DETALLE
    xyz = forma.a_mundo_con_altura(np.stack(np.meshgrid(us, vs), axis=-1))
    capas = []
    for i in range(5):
        foto, dentro = _recortar(fotos, pista, i, xyz)
        capas.append(np.where(dentro[..., None], foto, np.nan))
    vista = np.isfinite(capas).any(axis=(0, 3))
    assert 0 < vista.sum() < vista.size
    assert (orto.vista == vista).all()
    esperada = np.nanmedian(np.array(capas)[:, vista], axis=0).astype(np.uint8)
    assert (orto.imagen[vista] == esperada).all() and not orto.imagen[~vista].any()


def test_una_raya_en_el_seto_no_es_una_marca():
    orto = vista_pintada([AZUL, AZUL_OSCURO, AZUL, SETO, SETO], distinguidas=3)
    assert {m.calle for m in buscar_marcas(orto)} == {0, 1, 2}


def test_las_calles_lejanas_que_no_se_distinguen_conservan_sus_marcas():
    orto = vista_pintada([AZUL, AZUL_OSCURO, AZUL, AZUL_OSCURO, SETO], distinguidas=3)
    assert {m.calle for m in buscar_marcas(orto)} == {0, 1, 2, 3}


@pytest.mark.parametrize(
    "cerca, lejos",
    [
        (AZUL, a_la_sombra(AZUL, 0.6)),
        (ROJO, a_la_sombra(ROJO, 0.6)),
        (a_la_sombra(ROJO, 0.6), ROJO),
        (AZUL, con_bruma(AZUL, 0.2)),
        (ROJO, con_bruma(ROJO, 0.2)),
    ],
    ids=["sombra-azul", "sombra-rojo", "sombra-cerca", "bruma-azul", "bruma-rojo"],
)
def test_la_sombra_y_la_bruma_no_quitan_marcas_lejanas(cerca, lejos):
    orto = vista_pintada([cerca, cerca, cerca, lejos, lejos], distinguidas=3)
    assert {m.calle for m in buscar_marcas(orto)} == {0, 1, 2, 3, 4}


@pytest.mark.parametrize("pista", [AZUL, ROJO], ids=["azul", "rojo"])
@pytest.mark.parametrize(
    "fuera",
    [SETO, a_la_sombra(SETO, 0.6), CESPED, CEMENTO],
    ids=["seto", "seto-a-la-sombra", "cesped", "cemento"],
)
def test_una_raya_fuera_de_la_pista_no_es_una_marca(pista, fuera):
    orto = vista_pintada([pista, pista, pista, fuera, fuera], distinguidas=3)
    assert {m.calle for m in buscar_marcas(orto)} == {0, 1, 2}


def test_la_acera_no_pasa_por_una_pista_gris_azulada():
    pista, acera = (135, 124, 112), (140, 143, 150)
    orto = vista_pintada([pista, pista, pista, acera, acera], distinguidas=3)
    assert {m.calle for m in buscar_marcas(orto)} == {0, 1, 2}


def marcas_visibles(escena, orto):
    visibles = []
    for calle, limites in escena.zonas.items():
        for limite, u in enumerate(limites):
            if abs(u) < 20 and orto.se_ve(calle, u):
                visibles.append((calle, limite, u))
    return visibles


@pytest.mark.lento
def test_encuentra_las_marcas_de_cada_calle(vista):
    escena, _, _, orto = vista
    marcas = buscar_marcas(orto)
    reales = marcas_visibles(escena, orto)
    assert len(reales) >= 8
    halladas = [
        any(m.calle == calle and abs(m.u - u) < 0.12 for m in marcas) for calle, _, u in reales
    ]
    assert np.mean(halladas) >= 0.8


@pytest.mark.lento
def test_ni_los_atletas_ni_las_lineas_de_calle_son_marcas(vista):
    escena, _, _, orto = vista
    falsas = [
        m
        for m in buscar_marcas(orto)
        if m.calle in escena.zonas and all(abs(m.u - u) > 0.3 for u in escena.zonas[m.calle])
    ]
    # La textura del suelo da alguna mancha, pero ninguna tan clara como la pintura.
    assert all(m.fuerza < 8 for m in falsas)


@pytest.mark.lento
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


@pytest.mark.lento
def test_mide_la_zona_desde_el_video(tmp_path):
    escena = crear_escena(
        tmp_path / "e.mp4", curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110,
        escalon=3.5, atletas=True, sentido=-1, centro=-3.0,
    )  # fmt: skip
    medida = medir_video(info_video(escena.ruta))
    assert medida.sentido == -1
    assert len(medida.errores) >= 3
    assert max(medida.errores.values()) < 0.3
    assert len(medida.zonas) >= 4
    comprobar(medida.zonas, escena.zonas, minimo=9, margen=0.15)


@pytest.mark.lento
def test_marcas_antiguas_sin_linea_central_no_invierten_la_zona(tmp_path):
    forma = mixta(6.0, -1 / 37, 3.0)
    escena = crear_escena(
        tmp_path / "e.mp4", curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110,
        escalon=3.5, centro=2.0, pintadas=marcas_antiguas(forma, zonas_de(forma, 2.0, 3.5)),
    )  # fmt: skip
    with pytest.raises(ErrorPista, match="contrario"):
        medir_video(info_video(escena.ruta))


@pytest.mark.lento
def test_no_se_da_la_zona_de_una_calle_mal_pintada(tmp_path):
    forma = mixta(6.0, -1 / 37, 3.0)
    pintadas = zonas_de(forma, 5.0, 3.5)
    inicio, centro, fin = pintadas[1]
    pintadas[1] = (inicio, centro, fin + 0.5)
    escena = crear_escena(
        tmp_path / "e.mp4", curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110,
        escalon=3.5, pintadas=pintadas,
    )  # fmt: skip
    medida = medir_video(info_video(escena.ruta))
    assert 1 not in {z.calle for z in medida.zonas}
    assert any("calle 2" in aviso for aviso in medida.avisos)
    comprobar(medida.zonas, escena.zonas, minimo=8, margen=0.15)


@pytest.mark.lento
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


@pytest.mark.lento
def test_sin_marcas_de_zona_no_hay_medida(tmp_path):
    ruta = tmp_path / "e.mp4"
    escena = crear_escena(ruta, fps=30, segundos=1.5, zonas=False)
    with pytest.raises(ErrorPista, match="zona"):
        medir_video(info_video(escena.ruta))
