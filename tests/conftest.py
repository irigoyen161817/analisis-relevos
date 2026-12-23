import os

# Con varios procesos a la vez, que cada uno no abra además un hilo por núcleo. Hay que decirlo
# antes de cargar NumPy.
if "PYTEST_XDIST_WORKER" in os.environ:
    for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(variable, "1")

import cv2
import pytest
from sintetico import crear_escena

if "PYTEST_XDIST_WORKER" in os.environ:
    cv2.setNumThreads(2)


@pytest.fixture(scope="session")
def escena(tmp_path_factory):
    """Curva con zonas pintadas y sin atletas."""
    return crear_escena(tmp_path_factory.mktemp("escena") / "e.mp4", fps=30)


@pytest.fixture(scope="session")
def escena_atletas(tmp_path_factory):
    """Atletas a unos 6 m de la cámara, que tapan buena parte del fondo."""
    ruta = tmp_path_factory.mktemp("atletas") / "e.mp4"
    return crear_escena(ruta, fps=30, atletas=True, distancia=3.0)
