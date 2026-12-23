import numpy as np
import pytest
from sintetico import ALTURA, CALLES, mixta, separacion_de_medida, zonas_de

from relevos.camara import GiroCamara, estimar_giro, fotogramas_clave, leer_fotogramas
from relevos.geometria import ANCHO_CALLE, Camara, FormaPista, rotacion_mirando
from relevos.lineas import PuntosLinea, detectar_puntos
from relevos.pista import ErrorPista, ajustar_pista
from relevos.video import info_video

TAMANO = (1280, 720)


def toma_directa(forma, lineas=range(CALLES + 1), altura=ALTURA, giro=90, n=30, brazo=0.0):
    """Giro real y puntos de línea proyectados, sin pasar por un vídeo."""
    rng = np.random.default_rng(3)
    camaras, puntos = [], {}
    for i, rumbo in enumerate(np.radians(np.linspace(-giro / 2, giro / 2, n))):
        rotacion = rotacion_mirando(rumbo, np.radians(-5), np.radians(1))
        posicion = (brazo * np.sin(rumbo), brazo * np.cos(rumbo))
        camara = Camara(altura, rotacion, 1000.0, (640.0, 360.0), posicion)
        camaras.append(camara)
        px, direccion = [], []
        for k in lineas:
            u = rng.uniform(-45, 45, 400)
            extremos = []
            for paso in (-0.05, 0.05):
                uv = np.stack([u + paso, np.full(400, k * ANCHO_CALLE)], -1)
                extremos.append(camara.ver(forma, uv))
            px.append((extremos[0] + extremos[1]) / 2)
            direccion.append(extremos[1] - extremos[0])
        px, direccion = np.concatenate(px), np.concatenate(direccion)
        dentro = ((px > 0) & (px < TAMANO)).all(axis=1)
        px = px[dentro] + rng.normal(0, 0.7, (dentro.sum(), 2))
        direccion = direccion[dentro] / np.linalg.norm(direccion[dentro], axis=1, keepdims=True)
        falsos = len(px) // 4
        angulos = rng.uniform(0, np.pi, falsos)
        puntos[i] = PuntosLinea(
            np.concatenate([px, rng.uniform((0, 0), TAMANO, (falsos, 2))]),
            np.concatenate([direccion, np.stack([np.cos(angulos), np.sin(angulos)], -1)]),
        )
    primera = camaras[0].rotacion
    giro = GiroCamara(
        rotaciones=np.array([c.rotacion @ primera.T for c in camaras]),
        focales=np.full(n, 1000.0),
        residuos=np.zeros(n),
        fiable=np.ones(n, bool),
    )
    return giro, puntos, camaras


def medir_zona(pista, camaras, forma, calle):
    """Longitud medida de una zona de 30 m, con cada extremo visto en un fotograma distinto."""
    v = (calle + 0.5) * ANCHO_CALLE
    vistos = []
    for u in zonas_de(forma)[calle]:
        px = [c.ver(forma, np.array([[u, v]]))[0] for c in camaras]
        lejos = [abs(p[0] - 640) if np.isfinite(p).all() else np.inf for p in px]
        i = int(np.argmin(lejos))
        vistos.append(pista.a_pista(i, px[i][None])[0])
    # La calle de medida es la misma, pero el origen de v lo elige el ajuste.
    desfase = np.mean([w[1] for w in vistos]) - v
    v_medida = separacion_de_medida(forma, calle) + desfase
    return abs(pista.forma.longitud(vistos[0][0], vistos[1][0], v_medida))


CASOS = [(0.0, None), (1 / 40, None), (-1 / 40, None), (1 / 40, 4.0), (-1 / 37, -6.0)]


@pytest.mark.parametrize("curvatura,transicion", CASOS)
def test_mide_distancias_a_lo_largo(curvatura, transicion):
    forma = mixta(6.0, curvatura, transicion)
    giro, puntos, camaras = toma_directa(forma)
    pista = ajustar_pista(giro, puntos, TAMANO)
    for calle in (1, 3):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.15
    assert pista.residuo_m < 0.05
    assert pista.camaras[0].altura == pytest.approx(ALTURA, abs=0.05)


def test_elige_la_forma_con_transicion():
    giro, puntos, _ = toma_directa(mixta(6.0, 1 / 40, 4.0))
    assert ajustar_pista(giro, puntos, TAMANO).forma.cortes == pytest.approx((4.0,), abs=2.0)


def test_no_inventa_una_transicion():
    giro, puntos, _ = toma_directa(mixta(6.0, 1 / 40, None))
    pista = ajustar_pista(giro, puntos, TAMANO)
    assert pista.forma.curvaturas == pytest.approx((1 / 40,), rel=0.05)


@pytest.mark.parametrize("radios", [(27, 40, 27), (34, 51.5, 34)])
def test_pista_de_doble_radio_vista_desde_dentro(radios):
    forma = FormaPista(4.0, tuple(-1 / r for r in radios), (-13.0, 12.0))
    giro, puntos, camaras = toma_directa(forma, giro=140, n=45, brazo=0.4)
    pista = ajustar_pista(giro, puntos, TAMANO)
    for calle in (1, 3):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.2


def test_mide_desde_la_grada():
    forma = mixta(9.0, 1 / 40, None)
    giro, puntos, camaras = toma_directa(forma, altura=5.0)
    pista = ajustar_pista(giro, puntos, TAMANO)
    assert pista.camaras[0].altura == pytest.approx(5.0, abs=0.15)
    assert abs(medir_zona(pista, camaras, forma, 2) - 30) < 0.15


def test_tiene_en_cuenta_el_brazo():
    # Al girar el cuerpo, el móvil describe un arco alrededor de quien graba.
    forma = mixta(2.5, -1 / 37, None)
    giro, puntos, camaras = toma_directa(forma, brazo=0.5, giro=120)
    pista = ajustar_pista(giro, puntos, TAMANO)
    assert 1 / pista.forma.curvaturas[0] == pytest.approx(-37, abs=1.5)
    for calle in (1, 3):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.2


@pytest.mark.parametrize("peralte", [0.0, 0.01])
def test_mide_con_la_pista_inclinada(peralte):
    # Un 1 % de caída lateral, visto desde lejos, falsea la distancia si no se tiene en cuenta.
    forma = FormaPista(9.0, (-1 / 40, 0.0), (8.0,), peralte)
    giro, puntos, camaras = toma_directa(forma, altura=2.0, giro=130, n=45, brazo=0.4)
    pista = ajustar_pista(giro, puntos, TAMANO)
    for calle in (1, 4):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.3


def test_pocas_lineas_da_error():
    giro, puntos, _ = toma_directa(mixta(6.0, 1 / 40, None), lineas=[0])
    with pytest.raises(ErrorPista, match="líneas"):
        ajustar_pista(giro, puntos, TAMANO)


def test_sin_puntos_da_error():
    giro, puntos, _ = toma_directa(mixta(6.0, 0.0, None))
    vacios = {i: PuntosLinea(np.zeros((0, 2)), np.zeros((0, 2))) for i in puntos}
    with pytest.raises(ErrorPista, match="líneas"):
        ajustar_pista(giro, vacios, TAMANO)


def test_todo_el_recorrido_desde_un_video(escena):
    info = info_video(escena.ruta)
    claves = fotogramas_clave(info.timestamps)
    puntos = {i: detectar_puntos(imagen) for i, imagen in leer_fotogramas(info, claves)}
    pista = ajustar_pista(estimar_giro(info), puntos, (info.ancho, info.alto))
    assert abs(medir_zona(pista, escena.camaras, escena.forma, 2) - 30) < 0.3
