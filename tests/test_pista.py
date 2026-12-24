from functools import cache

import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from sintetico import ALTURA, CALLES, mixta, separacion_de_medida, zonas_de

from relevos.camara import GiroCamara, estimar_giro, fotogramas_clave, leer_fotogramas
from relevos.geometria import ANCHO_CALLE, Camara, FormaPista, rotacion_mirando
from relevos.lineas import PuntosLinea, detectar_puntos
from relevos.pista import (
    ErrorPista,
    Observacion,
    ajustar_con_marcas,
    ajustar_pista,
    errores_de_zona,
)
from relevos.video import info_video

TAMANO = (1280, 720)


def toma_directa(
    forma,
    lineas=range(CALLES + 1),
    altura=ALTURA,
    giro=90,
    n=30,
    brazo=0.0,
    torcido=0.0,
    camina=0.0,
):
    """Giro y puntos de línea proyectados, sin pasar por un vídeo.

    `torcido` son los grados que se desvía el giro que se devuelve, con la forma medida en vídeos
    reales, y `camina`, los metros que se desplaza quien graba.
    """
    rng = np.random.default_rng(3)
    camaras, puntos = [], {}
    for i, rumbo in enumerate(np.radians(np.linspace(-giro / 2, giro / 2, n))):
        rotacion = rotacion_mirando(rumbo, np.radians(-5), np.radians(1))
        avance = camina * (i / (n - 1) - 0.5)
        posicion = (brazo * np.sin(rumbo) + avance, brazo * np.cos(rumbo) + avance)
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
    rotaciones = np.array([c.rotacion @ primera.T for c in camaras])
    t = np.linspace(0, 1, n)
    inclinacion, alabeo = 0.5 * np.sin(np.pi * t) + 0.3 * t, 1.2 * np.clip((t - 0.4) / 0.5, 0, 1)
    desvio = np.radians(torcido) * np.column_stack([inclinacion, 0 * t, alabeo])
    giro = GiroCamara(
        rotaciones=Rotation.from_rotvec(desvio).as_matrix() @ rotaciones,
        focales=np.full(n, 1000.0),
        residuos=np.zeros(n),
        fiable=np.ones(n, bool),
    )
    return giro, puntos, camaras


def medir_zona(pista, camaras, forma, calle):
    """Longitud medida de una zona de 30 m, con cada extremo visto en un fotograma distinto."""
    v = (calle + 0.5) * ANCHO_CALLE
    vistos = []
    for u in zonas_de(forma)[calle][::2]:
        px = [c.ver(forma, np.array([[u, v]]))[0] for c in camaras]
        lejos = [abs(p[0] - 640) if np.isfinite(p).all() else np.inf for p in px]
        i = int(np.argmin(lejos))
        vistos.append(pista.a_pista(i, px[i][None])[0])
    # La calle de medida es la misma, pero el origen de v lo elige el ajuste.
    desfase = np.mean([w[1] for w in vistos]) - v
    v_medida = separacion_de_medida(forma, calle) + desfase
    return abs(pista.forma.longitud(vistos[0][0], vistos[1][0], v_medida))


def caso(curvatura, transicion, grupo=None):
    marcas = [pytest.mark.lento]
    if grupo:
        marcas.append(pytest.mark.xdist_group(grupo))
    return pytest.param(curvatura, transicion, marks=marcas)


# La recta es la única que se pasa en cada push. Los tests de un mismo grupo van al mismo
# proceso para compartir el ajuste.
CASOS = [
    (0.0, None),
    caso(1 / 40, None, "curva"),
    caso(-1 / 40, None),
    caso(1 / 40, 4.0, "curva y recta"),
    caso(-1 / 37, -6.0),
]


@cache
def toma_ajustada(curvatura, transicion):
    """Pista a 6 m vista de lado, con su ajuste."""
    forma = mixta(6.0, curvatura, transicion)
    giro, puntos, camaras = toma_directa(forma)
    return forma, camaras, ajustar_pista(giro, puntos, TAMANO)


@pytest.mark.parametrize("curvatura,transicion", CASOS)
def test_las_lineas_dan_una_primera_medida(curvatura, transicion):
    # Con solo el ancho de calle el error es de un 2 %; las marcas de zona lo reducen.
    forma, camaras, pista = toma_ajustada(curvatura, transicion)
    for calle in (1, 3):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.7
    assert pista.residuo_m < 0.05
    assert pista.camaras[0].altura == pytest.approx(ALTURA, abs=0.15)


@pytest.mark.lento
@pytest.mark.xdist_group("curva y recta")
def test_elige_la_forma_con_transicion():
    pista = toma_ajustada(1 / 40, 4.0)[2]
    assert pista.forma.cortes == pytest.approx((4.0,), abs=2.0)


@pytest.mark.lento
@pytest.mark.xdist_group("curva")
def test_no_inventa_una_transicion():
    pista = toma_ajustada(1 / 40, None)[2]
    assert pista.forma.curvaturas == pytest.approx((1 / 40,), rel=0.05)


@pytest.mark.lento
@pytest.mark.parametrize("radios", [(27, 40, 27), (34, 51.5, 34)])
def test_pista_de_doble_radio_vista_desde_dentro(radios):
    forma = FormaPista(4.0, tuple(-1 / r for r in radios), (-13.0, 12.0))
    giro, puntos, camaras = toma_directa(forma, giro=140, n=45, brazo=0.4)
    pista = ajustar_pista(giro, puntos, TAMANO)
    for calle in (1, 3):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.7


@pytest.mark.lento
def test_mide_desde_la_grada():
    forma = mixta(9.0, 1 / 40, None)
    giro, puntos, camaras = toma_directa(forma, altura=5.0)
    pista = ajustar_pista(giro, puntos, TAMANO)
    assert pista.camaras[0].altura == pytest.approx(5.0, abs=0.15)
    assert abs(medir_zona(pista, camaras, forma, 2) - 30) < 0.7


@pytest.mark.lento
def test_tiene_en_cuenta_el_brazo():
    # Al girar el cuerpo, el móvil describe un arco alrededor de quien graba.
    forma = mixta(2.5, -1 / 37, None)
    giro, puntos, camaras = toma_directa(forma, brazo=0.5, giro=120)
    pista = ajustar_pista(giro, puntos, TAMANO)
    assert 1 / pista.forma.curvaturas[0] == pytest.approx(-37, abs=1.5)
    for calle in (1, 3):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.7


@pytest.mark.lento
@pytest.mark.parametrize("peralte", [0.0, 0.01])
def test_mide_con_la_pista_inclinada(peralte):
    # Un 1 % de caída lateral, visto desde lejos, falsea la distancia si no se tiene en cuenta.
    forma = FormaPista(9.0, (-1 / 40, 0.0), (8.0,), peralte)
    giro, puntos, camaras = toma_directa(forma, altura=2.0, giro=130, n=45, brazo=0.4)
    pista = ajustar_pista(giro, puntos, TAMANO)
    for calle in (1, 4):
        assert abs(medir_zona(pista, camaras, forma, calle) - 30) < 0.7


def observar(forma, camaras, sentido=1, escalon=3.5, calles=range(CALLES)):
    """Marcas de zona vistas en hasta tres fotogramas; localizar una raya falla unos 0,3 px."""
    rng = np.random.default_rng(8)
    observaciones = []
    for calle in calles:
        for limite, u in enumerate(zonas_de(forma, 5.0 * sentido, escalon, sentido)[calle]):
            uv = np.array([[u, (calle + 0.5) * ANCHO_CALLE]])
            for donde in (250, 640, 1030):
                px = np.array([c.ver(forma, uv)[0] for c in camaras])
                lejos = np.where(np.isfinite(px[:, 0]), abs(px[:, 0] - donde), np.inf)
                i = int(np.argmin(lejos))
                if lejos[i] < 60 and 0 < px[i, 1] < 720:
                    ruido = rng.normal(0, 0.3, 2)
                    observaciones.append(Observacion(calle, limite, i, tuple(px[i] + ruido)))
    return observaciones


POSTAS = [
    (FormaPista(9.0, (-1 / 40, 0.0), (8.0,), 0.01), 1),
    (FormaPista(9.0, (0.0, -1 / 40), (-2.0,), 0.007), 1),
    (FormaPista(12.0, (-1 / 37,), (), 0.01), -1),
    (FormaPista(6.0, (0.0,), (), 0.005), -1),
    (FormaPista(4.0, (-1 / 27, -1 / 40), (2.0,), 0.008), 1),
]


@pytest.mark.lento
@pytest.mark.parametrize("forma,sentido", POSTAS)
def test_las_marcas_afinan_la_medida_en_cualquier_posta(forma, sentido):
    giro, puntos, camaras = toma_directa(forma, altura=1.8, giro=130, n=45, brazo=0.4)
    observaciones = observar(forma, camaras, sentido)
    pista = ajustar_pista(giro, puntos, TAMANO)
    pares = [o for o in observaciones if o.calle % 2 == 0]
    otras = [o for o in observaciones if o.calle % 2 == 1]
    afinada = ajustar_con_marcas(pista, giro, puntos, TAMANO, pares)
    errores = errores_de_zona(afinada, giro, TAMANO, otras)
    assert len(errores) >= 2
    assert max(abs(e) for e in errores.values()) < 0.2


@pytest.mark.lento
@pytest.mark.parametrize("distancia,torcido", [(3.0, -1.5), (6.0, 1.5)])
def test_corrige_una_camara_que_se_tuerce_y_se_desplaza(distancia, torcido):
    forma = FormaPista(distancia, (0.0, -1 / 34), (-5.0,), 0.008)
    giro, puntos, camaras = toma_directa(
        forma, altura=1.6, giro=130, n=45, brazo=0.4, torcido=torcido, camina=0.4
    )
    observaciones = observar(forma, camaras)
    pista = ajustar_pista(giro, puntos, TAMANO)
    pares = [o for o in observaciones if o.calle % 2 == 0]
    otras = [o for o in observaciones if o.calle % 2 == 1]
    afinada = ajustar_con_marcas(pista, giro, puntos, TAMANO, pares)
    errores = errores_de_zona(afinada, giro, TAMANO, otras)
    assert len(errores) >= 2
    assert max(abs(e) for e in errores.values()) < 0.2


@pytest.mark.lento
def test_no_cuenta_lineas_en_el_cesped():
    # Puntos sueltos a los lados de la pista, como los que da el césped.
    forma = mixta(6.0, -1 / 37)
    giro, puntos, _ = toma_directa(forma, lineas=range(1, 5))
    pista = ajustar_pista(giro, puntos, TAMANO)
    assert pista.calles in (3, 4)


def test_pocas_lineas_da_error():
    giro, puntos, _ = toma_directa(mixta(6.0, 1 / 40, None), lineas=[0])
    with pytest.raises(ErrorPista, match="líneas"):
        ajustar_pista(giro, puntos, TAMANO)


def test_sin_puntos_da_error():
    giro, puntos, _ = toma_directa(mixta(6.0, 0.0, None))
    vacios = {i: PuntosLinea(np.zeros((0, 2)), np.zeros((0, 2))) for i in puntos}
    with pytest.raises(ErrorPista, match="líneas"):
        ajustar_pista(giro, vacios, TAMANO)


@pytest.mark.lento
def test_todo_el_recorrido_desde_un_video(escena):
    info = info_video(escena.ruta)
    claves = fotogramas_clave(info.timestamps)
    puntos = {i: detectar_puntos(imagen) for i, imagen in leer_fotogramas(info, claves)}
    pista = ajustar_pista(estimar_giro(info), puntos, (info.ancho, info.alto))
    assert abs(medir_zona(pista, escena.camaras, escena.forma, 2) - 30) < 0.7
