from dataclasses import replace

import numpy as np
import pytest
from sintetico import crear_escena, mixta

from relevos.geometria import Camara, FormaPista, rotacion_mirando
from relevos.video import info_video


@pytest.fixture
def camara():
    rotacion = rotacion_mirando(np.radians(20), np.radians(-5), np.radians(1))
    return Camara(altura=1.6, rotacion=rotacion, focal=1000.0, centro=(640.0, 360.0))


@pytest.mark.parametrize(
    "forma",
    [
        mixta(12, 0.0, None),
        mixta(12, 1 / 40, None),
        mixta(12, -1 / 40, None),
        mixta(12, 1 / 40, 5.0),
        mixta(12, 1 / 40, -5.0),
        mixta(12, 1 / 40, -5.0, recta_despues=False),
        mixta(12, 1 / 40, 5.0, recta_despues=False),
        FormaPista(12, (1 / 27, 1 / 40, 1 / 27, 0.0), (-9.0, 2.0, 11.0)),
    ],
)
def test_ida_y_vuelta_pista(forma):
    uv = np.array([[-20, 0], [0, 1.22], [4.9, 2.44], [5.1, 2.44], [18, 6.1]], float)
    assert np.allclose(forma.a_pista(forma.a_mundo(uv)), uv, atol=1e-6)


def test_la_curva_se_acerca_a_su_centro():
    # Con el centro al otro lado de la línea, los extremos quedan más lejos de la cámara.
    x, y = mixta(12, 1 / 40, None).a_mundo(np.array([[20.0, 0.0]]))[0]
    assert x == pytest.approx(40 * np.sin(0.5))
    assert y == pytest.approx(12 + 40 * (1 - np.cos(0.5)))


def test_longitud_en_curva_depende_de_la_calle():
    forma = mixta(12, 1 / 40, None)
    assert forma.longitud(0, 30, 0) == pytest.approx(30)
    assert forma.longitud(0, 30, 4) == pytest.approx(27)


def test_longitud_solo_se_acorta_en_el_tramo_curvo():
    forma = mixta(12, 1 / 40, 10.0)
    assert forma.longitud(0, 30, 4) == pytest.approx(10 * 0.9 + 20)


def test_desplazar_no_cambia_la_pista():
    forma = FormaPista(12, (1 / 27, 1 / 40, 0.0), (-9.0, 11.0))
    movida = forma.desplazar(2.44)
    xy = forma.a_mundo(np.array([[-20, 3.0], [0, 3.0], [15, 3.0]]))
    assert np.allclose(movida.a_pista(xy)[:, 1], 3.0 - 2.44)
    assert np.allclose(movida.a_mundo(movida.a_pista(xy)), xy)


def test_ida_y_vuelta_camara(camara):
    suelo = np.array([[0, 12], [5, 14], [8, 20], [-1, 9]], float)
    xyz = np.column_stack([suelo, np.zeros(len(suelo))])
    assert np.allclose(camara.al_suelo(camara.proyectar(xyz)), suelo, atol=1e-6)


def test_camara_fuera_del_origen(camara):
    movida = replace(camara, posicion=(0.4, -0.3))
    suelo = np.array([[0, 12], [5, 14]], float)
    xyz = np.column_stack([suelo, np.zeros(2)])
    assert np.allclose(movida.al_suelo(movida.proyectar(xyz)), suelo, atol=1e-6)
    assert not np.allclose(movida.proyectar(xyz), camara.proyectar(xyz), atol=1)


def test_ida_y_vuelta_con_peralte(camara):
    forma = FormaPista(8, (-1 / 37, 0.0), (6.0,), peralte=0.01)
    uv = np.array([[0, 0], [5, 3.0], [9, 6.0], [2, 7.0]], float)
    assert np.allclose(camara.a_pista(forma, camara.ver(forma, uv)), uv, atol=0.01)


def test_orientacion_de_la_imagen():
    camara = Camara(1.6, rotacion_mirando(0, 0, 0), 1000.0, (640.0, 360.0))
    derecha, arriba = camara.proyectar(np.array([[1, 10, 1.6], [0, 10, 2.6]], float))
    assert derecha == pytest.approx([740, 360])
    assert arriba == pytest.approx([640, 260])


def test_detras_de_la_camara_es_nan(camara):
    assert np.isnan(camara.proyectar(np.array([[0.0, -10.0, 0.0]]))).all()


def test_sobre_el_horizonte_es_nan(camara):
    assert np.isnan(camara.al_suelo(np.array([[640.0, 5.0], [100.0, 20.0]]))).all()


def test_escena_se_lee_con_info_video(tmp_path):
    escena = crear_escena(tmp_path / "e.mp4", segundos=0.2)
    assert info_video(escena.ruta).fotogramas == 12
    assert len(escena.camaras) == 12


@pytest.mark.parametrize("k", [-0.1, -0.035, 0.0, 0.05])
def test_la_distorsion_se_deshace(k):
    camara = Camara(1.6, rotacion_mirando(0.3, -0.1, 0.02), 1100.0, (640.0, 360.0), (0.2, 0.1), k)
    px = np.array([[640.0, 700.0], [20.0, 600.0], [1260.0, 500.0]])
    suelo = camara.al_suelo(px)
    assert camara.proyectar(np.column_stack([suelo, np.zeros(3)])) == pytest.approx(px, abs=0.01)


def test_la_distorsion_negativa_aleja_del_centro_lo_que_se_ve():
    # A media focal del centro, con -0,04, el rayo se abre 0,5 * (1 - 0,04 * 0,25) focales.
    camara = Camara(1.6, rotacion_mirando(0, 0, 0), 1000.0, (640.0, 360.0), distorsion=-0.04)
    punto = np.array([[0.495 * 10, 10.0, 1.6]])
    assert camara.proyectar(punto)[0] == pytest.approx([1140.0, 360.0], abs=0.01)


def test_la_distorsion_no_depende_de_la_escala():
    camara = Camara(
        1.6, rotacion_mirando(0.3, -0.1, 0.02), 1100.0, (640.0, 360.0), distorsion=-0.04
    )
    punto = np.array([[1.0, 9.0, 0.0]])
    esperado = (camara.proyectar(punto) + 0.5) / 2 - 0.5
    assert camara.a_escala(0.5).proyectar(punto) == pytest.approx(esperado)


def test_lo_que_cae_muy_fuera_de_la_imagen_no_se_proyecta():
    # Con distorsión negativa, un rayo muy abierto volvería a entrar en la imagen.
    camara = Camara(1.6, rotacion_mirando(0.0, 0.0, 0.0), 1100.0, (640.0, 360.0), distorsion=-0.04)
    assert np.isnan(camara.proyectar(np.array([[30.0, 1.0, 0.0]]))).all()


def test_sin_distorsion_se_proyecta_por_lejos_que_caiga():
    camara = Camara(1.6, rotacion_mirando(0.0, 0.0, 0.0), 1100.0, (640.0, 360.0))
    assert camara.proyectar(np.array([[30.0, 1.0, 0.0]]))[0] == pytest.approx([33640.0, 2120.0])


@pytest.mark.parametrize("k", [-0.2, -0.1, -0.04])
def test_lo_que_se_proyecta_con_mucha_distorsion_vuelve_a_su_sitio(k):
    camara = Camara(1.6, rotacion_mirando(0, 0, 0), 1100.0, (640.0, 360.0), distorsion=k)
    suelo = np.column_stack([np.linspace(0, 15, 151), np.full(151, 10.0)])
    px = camara.proyectar(np.column_stack([suelo, np.zeros(151)]))
    visto = np.isfinite(px).all(axis=1)
    assert visto[:70].all()
    assert camara.al_suelo(px[visto]) == pytest.approx(suelo[visto], abs=0.05)
