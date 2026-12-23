import pytest
from sintetico import crear_escena


@pytest.fixture(scope="session")
def escena(tmp_path_factory):
    """Curva con zonas pintadas y sin atletas."""
    return crear_escena(tmp_path_factory.mktemp("escena") / "e.mp4", fps=30)


@pytest.fixture(scope="session")
def escena_atletas(tmp_path_factory):
    """Atletas a unos 6 m de la cámara, que tapan buena parte del fondo."""
    ruta = tmp_path_factory.mktemp("atletas") / "e.mp4"
    return crear_escena(ruta, fps=30, atletas=True, distancia=3.0)
