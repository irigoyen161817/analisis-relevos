import json

import numpy as np
import pytest
from sintetico import crear_escena

from relevos import cli
from relevos.cli import main
from relevos.pista import PistaMedida
from relevos.video import info_video
from relevos.zona import Medida, PlanoUsado, Zona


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
        "forma", "altura_m", "residuo_m", "sentido", "fiable_pct", "medida_fiable", "zonas",
        "calles_descartadas", "avisos", "pista", "posta", "numeracion",
    }  # fmt: skip
    assert (datos["pista"], datos["posta"], datos["numeracion"]) == ("desconocida", None, "camara")
    assert datos["medida_fiable"] is True
    assert datos["calles_descartadas"] == []
    assert set(datos["zonas"][0]) == {"calle", "inicio_u", "centro_u", "fin_u", "error_m"}
    for zona in datos["zonas"]:
        reales = escena_corta.zonas[zona["calle"] - 1]
        assert zona["error_m"] is None or zona["error_m"] < 0.3
        for limite, real in zip(("inicio_u", "centro_u", "fin_u"), reales, strict=True):
            assert zona[limite] is None or zona[limite] == pytest.approx(real, abs=0.15)
    assert not any("fiable" in aviso for aviso in datos["avisos"])
    assert ruta.with_suffix(".pista.png").stat().st_size > 10_000
    assert info_video(ruta.with_suffix(".pista.mp4")).fotogramas == info_video(ruta).fotogramas


@pytest.fixture
def video_medido(monkeypatch, tmp_path):
    """Vídeo cuya medida ya se conoce, con zona en las calles 2 a 4 y los errores que se pidan."""

    def crear(errores, plano=None):
        ruta = tmp_path / "v.mp4"
        escena = crear_escena(ruta, fps=30, segundos=0.2, tamano=(320, 180))
        pista = PistaMedida(escena.forma, escena.camaras, np.ones(6, bool), 0.01, 6, np.zeros(0))
        zonas = [Zona(k, -10.0, 10.0, 20.0) for k in (1, 2, 3)]
        medida = Medida(pista, zonas, 1, errores, None, ["Un aviso"], plano)
        monkeypatch.setattr(cli, "medir_video", lambda info: medida)
        monkeypatch.setattr(cli, "dibujar_ortofoto", lambda *_: None)
        monkeypatch.setattr(cli, "dibujar_video", lambda *_: None)
        return ruta

    return crear


@pytest.mark.parametrize("errores", [{1: 0.31, 2: 0.6}, {}])
def test_si_no_cumple_ninguna_calle_no_se_dan_los_limites(video_medido, capsys, errores):
    ruta = video_medido(errores)
    assert main(["pista", str(ruta), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["medida_fiable"] is False
    assert datos["zonas"] == []
    assert any("no es fiable" in aviso for aviso in datos["avisos"])
    assert main(["pista", str(ruta)]) == 0
    assert "Zona:" not in capsys.readouterr().out


def test_una_calle_que_falla_no_descarta_a_las_demas(video_medido, capsys):
    assert main(["pista", str(video_medido({1: 0.6, 2: 0.05})), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["medida_fiable"] is True
    assert [(z["calle"], z["error_m"]) for z in datos["zonas"]] == [(3, 0.05)]
    assert datos["calles_descartadas"] == [
        {"calle": 2, "error_m": 0.6},
        {"calle": 4, "error_m": None},
    ]


def test_la_salida_da_el_error_de_cada_calle(video_medido, capsys):
    assert main(["pista", str(video_medido({1: 0.6, 2: 0.05}))]) == 0
    salida = capsys.readouterr().out
    assert "calle 2, 60 cm (no vale); calle 3, 5 cm" in salida
    assert "Zona:         fiable en la calle 3\n" in salida


def test_con_plano_se_dan_la_pista_la_posta_y_el_numero_de_calle(video_medido, capsys):
    # Desde fuera, la calle más cercana a la cámara es la 8.
    plano = PlanoUsado("PISTA1", 1, {1: 7, 2: 6, 3: 5})
    ruta = str(video_medido({1: 0.6, 2: 0.05}, plano))
    assert main(["pista", ruta, "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert (datos["pista"], datos["posta"], datos["numeracion"]) == ("PISTA1", 1, "pista")
    assert [(z["calle"], z["error_m"]) for z in datos["zonas"]] == [(5, None), (6, 0.05)]
    assert datos["calles_descartadas"] == [{"calle": 7, "error_m": 0.6}]
    assert main(["pista", ruta]) == 0
    salida = capsys.readouterr().out
    assert "Lugar:        PISTA1, primera posta\n" in salida
    assert "calle 6, 5 cm; calle 7, 60 cm (no vale)" in salida
    assert "fiable en las calles 5, 6\n" in salida


def test_si_el_numero_de_calle_no_es_seguro_se_avisa(video_medido, capsys):
    ruta = str(video_medido({1: 0.1, 2: 0.05}, PlanoUsado("PISTA1", 3, None)))
    assert main(["pista", ruta, "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert (datos["posta"], datos["numeracion"]) == (3, "camara")
    # La medida empieza en la segunda calle del plano: la más cercana que se ve es la 1.
    assert [(z["calle"], z["error_m"]) for z in datos["zonas"]] == [(1, 0.1), (2, 0.05), (3, None)]
    aviso = "El número de calle no es seguro: se cuentan desde la cámara."
    assert aviso in datos["avisos"]


@pytest.mark.parametrize(
    ("errores", "aviso"),
    [
        ({1: 0.1, 2: 0.05}, "La zona de la calle 5 sale solo del plano"),
        ({1: 0.1}, "La zona de las calles 5, 6 sale solo del plano"),
        ({1: 0.1, 2: 0.05, 3: 0.0}, None),
    ],
)
def test_se_avisa_de_las_calles_sin_comprobar(video_medido, capsys, errores, aviso):
    ruta = str(video_medido(errores, PlanoUsado("PISTA1", 1, {1: 7, 2: 6, 3: 5})))
    assert main(["pista", ruta, "--json"]) == 0
    dados = [a for a in json.loads(capsys.readouterr().out)["avisos"] if "solo del plano" in a]
    assert len(dados) == (aviso is not None)
    assert aviso is None or dados[0].startswith(aviso)


def test_sin_plano_no_se_da_el_lugar(video_medido, capsys):
    assert main(["pista", str(video_medido({1: 0.1}))]) == 0
    assert "Lugar:" not in capsys.readouterr().out


def test_si_no_se_puede_guardar_se_da_la_medida_igual(video_medido, monkeypatch, capsys):
    ruta = video_medido({1: 0.05})

    def fallar(*_):
        raise OSError("disco lleno")

    monkeypatch.setattr(cli, "dibujar_ortofoto", fallar)
    monkeypatch.setattr(cli, "dibujar_video", fallar)
    assert main(["pista", str(ruta), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["zonas"][0]["error_m"] == 0.05
    assert any("disco lleno" in a for a in datos["avisos"]) and "Un aviso" in datos["avisos"]


@pytest.mark.lento
def test_pista_sin_lineas_devuelve_1(tmp_path, capsys):
    escena = crear_escena(tmp_path / "e.mp4", fps=30, segundos=1.0, lineas=False)
    assert main(["pista", str(escena.ruta)]) == 1
    assert capsys.readouterr().err.startswith("Error:")


def test_pista_con_un_video_que_no_existe(tmp_path, capsys):
    assert main(["pista", str(tmp_path / "nada.mp4")]) == 1
    assert "No existe" in capsys.readouterr().err
