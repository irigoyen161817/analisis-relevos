import json

import pytest
from sintetico import crear_escena

from relevos.cli import main
from relevos.video import info_video


@pytest.fixture(scope="module")
def escena_corta(tmp_path_factory):
    # Con espacios y acentos, como muchas carpetas de Windows.
    ruta = tmp_path_factory.mktemp("sesión de prueba") / "relevo ñ.mp4"
    return crear_escena(
        ruta, curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110, escalon=3.5
    )


def test_pista_json(escena_corta, capsys):
    ruta = escena_corta.ruta
    assert main(["pista", str(ruta), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert set(datos) == {
        "forma", "altura_m", "residuo_m", "error_zona_m", "sentido", "fiable_pct", "zonas",
        "avisos",
    }  # fmt: skip
    assert datos["error_zona_m"] < 0.3
    assert not any("fiable" in aviso for aviso in datos["avisos"])
    assert ruta.with_suffix(".pista.png").stat().st_size > 10_000
    assert info_video(ruta.with_suffix(".pista.mp4")).fotogramas == info_video(ruta).fotogramas


def test_pista_sin_lineas_devuelve_1(tmp_path, capsys):
    escena = crear_escena(tmp_path / "e.mp4", fps=30, segundos=1.0, lineas=False)
    assert main(["pista", str(escena.ruta)]) == 1
    assert capsys.readouterr().err.startswith("Error:")


def test_pista_con_un_video_que_no_existe(tmp_path, capsys):
    assert main(["pista", str(tmp_path / "nada.mp4")]) == 1
    assert "No existe" in capsys.readouterr().err
