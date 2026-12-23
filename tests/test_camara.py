from dataclasses import replace

import cv2
import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from sintetico import crear_escena

from relevos import camara
from relevos.camara import ErrorCamara, estimar_giro, fotogramas_clave
from relevos.video import info_video


def error_angular(giro, escena):
    """Grados entre el giro estimado y el real de cada fotograma."""
    primera = escena.camaras[0].rotacion
    reales = np.array([c.rotacion @ primera.T for c in escena.camaras])
    diferencia = Rotation.from_matrix(giro.rotaciones) * Rotation.from_matrix(reales).inv()
    return np.degrees(diferencia.magnitude())


def rehacer(escena, ruta, indices=None, cambiar=lambda i, imagen: imagen):
    """Copia del vídeo con solo los fotogramas `indices`, pasados por `cambiar`."""
    indices = range(len(escena.camaras)) if indices is None else indices
    captura = cv2.VideoCapture(str(escena.ruta))
    escritor = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), 30, (1280, 720))
    for i in range(len(escena.camaras)):
        correcto, imagen = captura.read()
        assert correcto
        if i in indices:
            escritor.write(cambiar(i, imagen))
    captura.release()
    escritor.release()
    return replace(escena, ruta=ruta, camaras=[escena.camaras[i] for i in indices])


def error_entre_fiables(giro, escena):
    """Grados de error de los fotogramas fiables, medidos desde el primero de ellos."""
    reales = Rotation.from_matrix([c.rotacion for c in escena.camaras])[giro.fiable]
    medidas = Rotation.from_matrix(giro.rotaciones)[giro.fiable]
    diferencia = (medidas * medidas[0].inv()) * (reales * reales[0].inv()).inv()
    return np.degrees(diferencia.magnitude())


@pytest.mark.lento
def test_recupera_giro_y_focal(escena):
    giro = estimar_giro(info_video(escena.ruta))
    assert error_angular(giro, escena).max() < 0.15
    assert np.allclose(giro.focales, escena.camaras[0].focal, rtol=0.02)
    assert giro.fiable.all()


@pytest.mark.lento
def test_los_atletas_no_arrastran_el_giro(escena_atletas):
    giro = estimar_giro(info_video(escena_atletas.ruta))
    assert error_angular(giro, escena_atletas).max() < 0.2


@pytest.mark.lento
@pytest.mark.parametrize("metros", [1.0, 6.0])
def test_camara_que_se_desplaza_da_error(tmp_path, metros):
    escena = crear_escena(tmp_path / "e.mp4", fps=30, segundos=1.5, desplazamiento=metros)
    with pytest.raises(ErrorCamara, match="caminar"):
        estimar_giro(info_video(escena.ruta))


@pytest.mark.lento
def test_solo_se_descarta_el_tramo_en_que_camina(tmp_path):
    escena = crear_escena(
        tmp_path / "e.mp4", fps=30, segundos=2.0, desplazamiento=4.0, camina_desde=0.65
    )
    giro = estimar_giro(info_video(escena.ruta))
    assert giro.fiable[:33].all()
    assert not giro.fiable[45:].any()


@pytest.mark.lento
@pytest.mark.parametrize(
    "estropear",
    [lambda imagen: np.full_like(imagen, 128), lambda imagen: cv2.blur(imagen, (40, 1))],
    ids=["tapada", "movida"],
)
def test_tras_perder_el_fondo_no_se_inventa_el_giro(escena, tmp_path, estropear):
    # 0,5 s: más de lo que separa a las parejas de fotogramas más lejanas.
    corte = range(6, 21)
    cortada = rehacer(
        escena, tmp_path / "e.mp4", cambiar=lambda i, im: estropear(im) if i in corte else im
    )
    giro = estimar_giro(info_video(cortada.ruta))
    assert giro.fiable[24:].all()
    assert error_entre_fiables(giro, cortada).max() < 0.2


@pytest.mark.lento
def test_un_corte_breve_no_estropea_el_giro(escena, tmp_path):
    corte = range(8, 16)
    cortada = rehacer(
        escena,
        tmp_path / "e.mp4",
        cambiar=lambda i, im: np.full_like(im, 128) if i in corte else im,
    )
    giro = estimar_giro(info_video(cortada.ruta))
    assert giro.fiable[:6].all() and giro.fiable[18:].all()
    assert not giro.fiable[list(corte)].any()
    assert error_entre_fiables(giro, cortada).max() < 0.15


@pytest.mark.lento
def test_usa_las_marcas_de_tiempo_reales(escena, tmp_path):
    # En la segunda mitad falta uno de cada dos fotogramas.
    indices = [i for i in range(60) if i < 30 or i % 2 == 0]
    variable = rehacer(escena, tmp_path / "e.mp4", indices)
    info = info_video(variable.ruta)
    info.timestamps = np.array(indices) / 30
    giro = estimar_giro(info)
    assert error_angular(giro, variable).max() < 0.15


def test_sin_textura_da_error(tmp_path):
    ruta = tmp_path / "gris.mp4"
    escritor = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), 30, (640, 360))
    for _ in range(30):
        escritor.write(np.full((360, 640, 3), 128, np.uint8))
    escritor.release()
    with pytest.raises(ErrorCamara, match="fondo"):
        estimar_giro(info_video(ruta))


@pytest.mark.lento
def test_un_ajuste_sin_terminar_da_error(escena, monkeypatch):
    monkeypatch.setattr(camara, "EVALUACIONES_MAXIMAS", 2)
    with pytest.raises(ErrorCamara, match="ajuste"):
        estimar_giro(info_video(escena.ruta))


def test_los_fotogramas_clave_siguen_el_tiempo_real():
    # El segundo tramo va a la mitad de fotogramas por segundo.
    tiempos = np.concatenate([np.arange(0, 1, 1 / 60), 1 + np.arange(0, 1, 1 / 30)])
    claves = fotogramas_clave(tiempos)
    assert claves[0] == 0 and claves[-1] == len(tiempos) - 1
    assert np.allclose(np.diff(tiempos[claves])[:-1], 1 / 15, atol=1e-6)


def test_los_fotogramas_clave_saltan_marcas_repetidas():
    tiempos = np.array([0, 0.1, 0.1, 0.05, 0.2, 0.3, 0.3])
    assert np.all(np.diff(tiempos[fotogramas_clave(tiempos)]) > 0)
