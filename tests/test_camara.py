import cv2
import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from sintetico import crear_escena

from relevos.camara import ErrorCamara, estimar_giro, fotogramas_clave
from relevos.video import info_video


def error_angular(giro, escena):
    """Grados entre el giro estimado y el real de cada fotograma."""
    primera = escena.camaras[0].rotacion
    reales = np.array([c.rotacion @ primera.T for c in escena.camaras])
    diferencia = Rotation.from_matrix(giro.rotaciones) * Rotation.from_matrix(reales).inv()
    return np.degrees(diferencia.magnitude())


def test_recupera_giro_y_focal(escena):
    giro = estimar_giro(info_video(escena.ruta))
    assert error_angular(giro, escena).max() < 0.15
    assert np.allclose(giro.focales, escena.camaras[0].focal, rtol=0.02)
    assert giro.fiable.all()


def test_los_atletas_no_arrastran_el_giro(escena_atletas):
    giro = estimar_giro(info_video(escena_atletas.ruta))
    assert error_angular(giro, escena_atletas).max() < 0.2


@pytest.mark.parametrize("metros", [1.0, 6.0])
def test_camara_que_se_desplaza_no_es_fiable(tmp_path, metros):
    escena = crear_escena(tmp_path / "e.mp4", fps=30, segundos=1.5, desplazamiento=metros)
    try:
        giro = estimar_giro(info_video(escena.ruta))
    except ErrorCamara:
        return
    assert np.mean(~giro.fiable) >= 0.3


def test_sin_textura_da_error(tmp_path):
    ruta = tmp_path / "gris.mp4"
    escritor = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), 30, (640, 360))
    for _ in range(30):
        escritor.write(np.full((360, 640, 3), 128, np.uint8))
    escritor.release()
    with pytest.raises(ErrorCamara, match="fondo"):
        estimar_giro(info_video(ruta))


def test_los_fotogramas_clave_siguen_el_tiempo_real():
    # El segundo tramo va a la mitad de fotogramas por segundo.
    tiempos = np.concatenate([np.arange(0, 1, 1 / 60), 1 + np.arange(0, 1, 1 / 30)])
    claves = fotogramas_clave(tiempos)
    assert claves[0] == 0 and claves[-1] == len(tiempos) - 1
    assert np.allclose(np.diff(tiempos[claves])[:-1], 1 / 15, atol=1e-6)


def test_los_fotogramas_clave_saltan_marcas_repetidas():
    tiempos = np.array([0, 0.1, 0.1, 0.05, 0.2, 0.3, 0.3])
    assert np.all(np.diff(tiempos[fotogramas_clave(tiempos)]) > 0)
