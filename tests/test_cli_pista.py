import json

import numpy as np
import pytest
from sintetico import crear_escena

from relevos import cli
from relevos.cli import main
from relevos.pista import PistaMedida
from relevos.video import info_video
from relevos.zona import Medida, Zona


@pytest.fixture(scope="module")
def escena_corta(tmp_path_factory):
    # Con espacios y acentos, como muchas carpetas de Windows.
    ruta = tmp_path_factory.mktemp("sesión de prueba") / "relevo ñ.mp4"
    return crear_escena(
        ruta, curvatura=-1 / 37, transicion=3.0, fps=30, giro_grados=110, escalon=3.5
    )


@pytest.mark.lento
def test_pista_json(escena_corta, capsys):
    ruta = escena_corta.ruta
    assert main(["pista", str(ruta), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert set(datos) == {
        "forma", "altura_m", "residuo_m", "error_zona_m", "sentido", "fiable_pct", "zonas",
        "medida_fiable",
        "avisos",
    }  # fmt: skip
    assert datos["error_zona_m"] < 0.3
    assert datos["medida_fiable"] is True
    assert set(datos["zonas"][0]) == {"calle", "inicio_u", "centro_u", "fin_u", "error_m"}
    for zona in datos["zonas"]:
        reales = escena_corta.zonas[zona["calle"]]
        for limite, real in zip(("inicio_u", "centro_u", "fin_u"), reales, strict=True):
            assert zona[limite] is None or zona[limite] == pytest.approx(real, abs=0.15)
    assert not any("fiable" in aviso for aviso in datos["avisos"])
    assert ruta.with_suffix(".pista.png").stat().st_size > 10_000
    assert info_video(ruta.with_suffix(".pista.mp4")).fotogramas == info_video(ruta).fotogramas


@pytest.fixture
def video_medido(monkeypatch, tmp_path):
    """Vídeo cuya medida ya se conoce, con el error que se le pida."""

    def crear(error):
        ruta = tmp_path / "v.mp4"
        escena = crear_escena(ruta, fps=30, segundos=0.2, tamano=(320, 180))
        pista = PistaMedida(escena.forma, escena.camaras, np.ones(6, bool), 0.01, 6, np.zeros(0))
        medida = Medida(pista, [Zona(1, -10.0, 10.0, 20.0)], 1, error, None, ["Un aviso"])
        monkeypatch.setattr(cli, "medir_video", lambda info: medida)
        monkeypatch.setattr(cli, "dibujar_ortofoto", lambda *_: None)
        monkeypatch.setattr(cli, "dibujar_video", lambda *_: None)
        return ruta

    return crear


@pytest.mark.parametrize("error", [0.31, float("inf")])
def test_si_la_medida_no_es_fiable_no_se_dan_los_limites(video_medido, capsys, error):
    ruta = video_medido(error)
    assert main(["pista", str(ruta), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["medida_fiable"] is False
    assert datos["zonas"] == []
    assert any("no es fiable" in aviso for aviso in datos["avisos"])
    assert main(["pista", str(ruta)]) == 0
    assert "se reconoce en" not in capsys.readouterr().out


def test_la_salida_dice_que_el_error_es_entre_calles(video_medido, capsys):
    assert main(["pista", str(video_medido(0.05))]) == 0
    assert "5 cm de diferencia máxima entre calles" in capsys.readouterr().out


def test_si_no_se_puede_guardar_se_da_la_medida_igual(video_medido, monkeypatch, capsys):
    ruta = video_medido(0.05)

    def fallar(*_):
        raise OSError("disco lleno")

    monkeypatch.setattr(cli, "dibujar_ortofoto", fallar)
    monkeypatch.setattr(cli, "dibujar_video", fallar)
    assert main(["pista", str(ruta), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["error_zona_m"] == 0.05
    assert any("disco lleno" in a for a in datos["avisos"]) and "Un aviso" in datos["avisos"]


@pytest.mark.lento
def test_pista_sin_lineas_devuelve_1(tmp_path, capsys):
    escena = crear_escena(tmp_path / "e.mp4", fps=30, segundos=1.0, lineas=False)
    assert main(["pista", str(escena.ruta)]) == 1
    assert capsys.readouterr().err.startswith("Error:")


def test_pista_con_un_video_que_no_existe(tmp_path, capsys):
    assert main(["pista", str(tmp_path / "nada.mp4")]) == 1
    assert "No existe" in capsys.readouterr().err
