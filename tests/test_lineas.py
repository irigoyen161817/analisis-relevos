import cv2
import numpy as np
import pytest
from sintetico import CALLES, crear_escena

from relevos.geometria import ANCHO_CALLE
from relevos.lineas import detectar_puntos

COLORES = {"azul": (150, 110, 70), "roja": (50, 60, 170), "gris": (90, 90, 90)}


@pytest.fixture(
    scope="module",
    params=[pytest.param(c, marks=pytest.mark.xdist_group(f"pista {c}")) for c in COLORES],
)
def toma(request, tmp_path_factory):
    """Un fotograma central y su cámara, en pistas de tres colores."""
    ruta = tmp_path_factory.mktemp("lineas") / "e.mp4"
    escena = crear_escena(
        ruta, fps=30, segundos=0.4, color_pista=COLORES[request.param], zonas=False
    )
    captura = cv2.VideoCapture(str(ruta))
    for _ in range(6):
        _, imagen = captura.read()
    captura.release()
    return escena, escena.camaras[5], imagen


def en_el_suelo(puntos, camara):
    """Puntos bajo el horizonte y a menos de 25 m."""
    suelo = camara.al_suelo(puntos.px)
    cerca = np.hypot(suelo[:, 0], suelo[:, 1]) < 25
    return cerca, suelo


def proyectar(escena, camara, u, v):
    mundo = escena.forma.a_mundo(np.stack([u, v], axis=-1))
    return camara.proyectar(np.column_stack([mundo, np.zeros(len(mundo))]))


def test_encuentra_las_lineas_en_cualquier_pista(toma):
    escena, camara, imagen = toma
    puntos = detectar_puntos(imagen)
    cerca, suelo = en_el_suelo(puntos, camara)
    u, v = escena.forma.a_pista(suelo[cerca]).T
    linea = np.clip(np.round(v / ANCHO_CALLE), 0, CALLES)
    ideal = proyectar(escena, camara, u, linea * ANCHO_CALLE)
    distancia = np.linalg.norm(ideal - puntos.px[cerca], axis=1)
    assert np.median(distancia) < 1.0
    assert np.mean(distancia < 3) > 0.8
    assert len(set(linea[distancia < 1.5])) >= 5


def test_la_direccion_sigue_la_linea(toma):
    escena, camara, imagen = toma
    puntos = detectar_puntos(imagen)
    cerca, suelo = en_el_suelo(puntos, camara)
    u, v = escena.forma.a_pista(suelo[cerca]).T
    paso = proyectar(escena, camara, u + 0.05, v) - proyectar(escena, camara, u - 0.05, v)
    paso /= np.linalg.norm(paso, axis=1, keepdims=True)
    coseno = np.abs(np.sum(paso * puntos.direccion[cerca], axis=1))
    assert np.degrees(np.median(np.arccos(np.clip(coseno, 0, 1)))) < 3


def test_ignora_la_mascara(toma):
    _, _, imagen = toma
    ignorar = np.zeros(imagen.shape[:2], bool)
    ignorar[:, 400:800] = True
    x = detectar_puntos(imagen, ignorar).px[:, 0]
    assert len(x) > 0
    assert not np.any((x > 400) & (x < 800))


def test_borde_entre_dos_colores_no_es_linea():
    imagen = np.full((360, 640, 3), (60, 110, 80), np.uint8)
    imagen[180:] = (150, 110, 70)
    assert len(detectar_puntos(imagen).px) == 0


def test_linea_que_separa_dos_superficies_no_cuenta():
    # El bordillo es claro, pero a un lado tiene césped y al otro pista.
    imagen = np.full((360, 640, 3), (60, 110, 80), np.uint8)
    imagen[180:] = (150, 110, 70)
    imagen[178:183] = (235, 235, 235)
    assert len(detectar_puntos(imagen).px) == 0


def test_imagen_lisa_no_tiene_lineas():
    puntos = detectar_puntos(np.full((360, 640, 3), 128, np.uint8))
    assert puntos.px.shape == (0, 2) and puntos.direccion.shape == (0, 2)
