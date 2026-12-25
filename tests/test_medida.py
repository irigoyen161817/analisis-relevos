from types import SimpleNamespace

import pytest

from relevos import medida as modulo
from relevos.camara import ErrorCamara
from relevos.conocidas import PistaConocida
from relevos.medida import medir_video
from relevos.pista import ErrorPista

PLANO, OTRO = PistaConocida("PISTA1", 36.5, 84.39), PistaConocida("PISTA2", 36.0, 86.0)


@pytest.fixture
def medir(monkeypatch):
    """Mide un vídeo sustituyendo los dos métodos; devuelve la medida y a qué se ha llamado."""

    def preparado(planos=(), avisos=(), con_plano=None, sin_plano=None):
        llamadas = []

        def usar_plano(plano, toma, procesos):
            assert toma == "toma" and 1 <= procesos <= 4
            llamadas.append(plano.alias)
            medida = (con_plano or {}).get(plano.alias)
            return medida, "" if medida else f"motivo de {plano.alias}"

        def usar_actual(toma):
            llamadas.append("actual")
            if isinstance(sin_plano, Exception):
                raise sin_plano
            return sin_plano

        monkeypatch.setattr(modulo, "buscar_planos", lambda ruta: (list(planos), list(avisos)))
        monkeypatch.setattr(modulo, "preparar", lambda info: "toma")
        monkeypatch.setattr(modulo, "medir_con_plano", usar_plano)
        monkeypatch.setattr(modulo, "medir_sin_plano", usar_actual)
        return medir_video(SimpleNamespace(ruta="v.mp4")), llamadas

    return preparado


def resultado(*avisos):
    return SimpleNamespace(avisos=list(avisos))


def test_sin_planos_se_usa_el_metodo_actual(medir):
    actual = resultado("de antes")
    medida, llamadas = medir(sin_plano=actual)
    assert medida is actual and medida.avisos == ["de antes"]
    assert llamadas == ["actual"]


def test_si_el_plano_encaja_no_se_busca_mas(medir):
    buena = resultado()
    medida, llamadas = medir([PLANO, OTRO], con_plano={"PISTA1": buena})
    assert medida is buena and medida.avisos == []
    assert llamadas == ["PISTA1"]


def test_se_prueban_todos_los_planos(medir):
    buena = resultado()
    medida, llamadas = medir([PLANO, OTRO], con_plano={"PISTA2": buena})
    assert medida is buena
    assert llamadas == ["PISTA1", "PISTA2"]
    assert medida.avisos == []


def test_si_no_encaja_se_avisa_y_se_usa_el_metodo_actual(medir):
    medida, llamadas = medir([PLANO], sin_plano=resultado("de antes"))
    assert llamadas == ["PISTA1", "actual"]
    aviso, otro = medida.avisos
    assert "PISTA1" in aviso and "motivo de PISTA1" in aviso
    assert otro == "de antes"


def test_un_plano_roto_no_impide_medir(medir):
    medida, _ = medir([PLANO], ["El plano x.json está roto."], {"PISTA1": resultado("suyo")})
    assert medida.avisos == ["El plano x.json está roto.", "suyo"]


def test_si_fallan_los_dos_se_explican(medir):
    with pytest.raises(ErrorPista) as fallo:
        medir([PLANO], ["El plano x.json está roto."], sin_plano=ErrorPista("No se ven líneas."))
    for texto in ("motivo de PISTA1", "No se ven líneas.", "x.json"):
        assert texto in str(fallo.value)


def test_sin_planos_el_error_es_el_de_siempre(medir):
    with pytest.raises(ErrorPista, match="^No se ven líneas.$"):
        medir(sin_plano=ErrorPista("No se ven líneas."))


def test_un_fallo_de_la_camara_no_cambia(medir, monkeypatch):
    def fallar(info):
        raise ErrorCamara("Sin giro.")

    monkeypatch.setattr(modulo, "buscar_planos", lambda ruta: ([PLANO], []))
    monkeypatch.setattr(modulo, "preparar", fallar)
    with pytest.raises(ErrorCamara, match="Sin giro."):
        medir_video(SimpleNamespace(ruta="v.mp4"))
