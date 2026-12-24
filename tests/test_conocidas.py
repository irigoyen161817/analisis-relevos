import json
from dataclasses import replace

import numpy as np
import pytest

from relevos.conocidas import ErrorPlano, PistaConocida, buscar_planos, leer_plano
from relevos.geometria import ANCHO_CALLE

PLANO = PistaConocida("PRUEBA", 36.5, 84.39)
JSON = {
    "alias": "PISTA1",
    "radio": 35.0,
    "recta": 90.0,
    "calles": 8,
    "ancho_calle": 1.22,
    "meta": 0.0,
    "colores": {"inicio": "amarillo", "centro": "blanco", "fin": "amarillo"},
    "origen": "inventado",
}


def guardar(carpeta, nombre="pista.json", **cambios):
    carpeta.mkdir(parents=True, exist_ok=True)
    datos = {k: v for k, v in {**JSON, **cambios}.items() if v is not None}
    ruta = carpeta / nombre
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    return ruta


def al_plano(local, s, lado, plano, distancia):
    """Del mundo de la cámara (x a la derecha, y hacia la pista) al del plano."""
    borde = plano.calles * plano.ancho_calle if lado > 0 else 0.0
    camara = plano.a_mundo(s, borde + lado * distancia)
    frente = -lado * (plano.a_mundo(s, 1.0) - plano.a_mundo(s, 0.0))
    derecha = np.array([frente[1], -frente[0]])
    return camara + local[:, :1] * derecha + local[:, 1:] * frente


@pytest.mark.parametrize(
    ("calle", "posta", "esperado"),
    [
        (1, 1, (79.349, 99.186, 109.104)),
        (1, 2, (179.059, 199.059, 208.977)),
        (1, 3, (278.407, 298.244, 308.162)),
        (2, 1, (83.779, 103.030, 112.656)),
        (8, 3, (284.996, 301.132, 309.200)),
    ],
)
def test_cada_marca_esta_donde_dice_el_reglamento(calle, posta, esperado):
    assert [PLANO.marca(calle, posta, n) for n in range(3)] == pytest.approx(esperado, abs=0.002)


@pytest.mark.parametrize("calle", [1, 4, 8])
def test_la_meta_cruza_todas_las_calles_en_el_mismo_sitio(calle):
    inicio = PLANO.marca(calle, 1, 0)
    # Meta en la curva: por fuera se corren más metros, pero el ángulo es el mismo.
    assert replace(PLANO, meta=3.0).marca(calle, 1, 0) - inicio == pytest.approx(3.0)
    # Meta en la recta: los mismos 2 m en todas las calles, que en la curva son menos ángulo.
    radio = 36.5 + (0.30 if calle == 1 else (calle - 1) * ANCHO_CALLE + 0.20)
    atras = inicio - replace(PLANO, meta=-2.0).marca(calle, 1, 0)
    assert atras == pytest.approx(2.0 * 36.5 / radio)


def test_la_meta_se_puede_contar_hacia_delante_o_hacia_atras():
    antes, despues = replace(PLANO, meta=-2.0), replace(PLANO, meta=PLANO.vuelta - 2.0)
    for calle in range(1, 9):
        assert despues.marca(calle, 2, 1) == pytest.approx(antes.marca(calle, 2, 1))


def test_ida_y_vuelta_entre_mundo_y_calles():
    s, v = np.meshgrid(np.arange(0, PLANO.vuelta, 7.3), [-3.0, 0.0, 5.0, 12.0])
    s2, v2 = PLANO.a_calles(PLANO.a_mundo(s, v))
    assert v2 == pytest.approx(v)
    assert PLANO.separacion(PLANO.a_mundo(s, v)) == pytest.approx(v)
    assert np.mod(s2 - s + 1, PLANO.vuelta) == pytest.approx(1)


def test_se_corre_en_sentido_antihorario():
    xy = PLANO.a_mundo(np.arange(0, PLANO.vuelta, 5.0), 0.0)
    x, y = xy.T
    area = np.sum(x * np.roll(y, -1) - y * np.roll(x, -1)) / 2
    assert area == pytest.approx(np.pi * 36.5**2 + 2 * 36.5 * 84.39, rel=0.01)


@pytest.mark.parametrize("lado", [1, -1])
@pytest.mark.parametrize("s", [30.0, 110.0, 150.0, 310.0, 395.0])
def test_la_forma_es_la_del_plano_vista_desde_la_camara(s, lado):
    forma = PLANO.forma_desde(s, lado)
    u, v = (x.ravel() for x in np.meshgrid(np.linspace(-60, 60, 25), [0.0, 4.88, 9.76]))
    # La línea de referencia es el borde de la calle 8 desde fuera y el de la 1 desde dentro.
    borde = 8 * ANCHO_CALLE if lado > 0 else 0.0
    local = forma.a_mundo(np.column_stack([u, v]))
    _, medido = PLANO.a_calles(al_plano(local, s, lado, PLANO, forma.distancia))
    assert medido == pytest.approx(borde - lado * v, abs=1e-6)
    assert forma.a_mundo(np.array([0.0, 0.0])) == pytest.approx([0.0, forma.distancia])


@pytest.mark.parametrize("lado", [1, -1])
def test_la_forma_avanza_hacia_donde_dice_el_lado(lado):
    # Desde fuera, a la derecha se avanza en el sentido de carrera; desde dentro, al revés.
    forma = PLANO.forma_desde(150.0, lado)
    local = forma.a_mundo(np.array([[10.0, 0.0]]))
    s, _ = PLANO.a_calles(al_plano(local, 150.0, lado, PLANO, forma.distancia))
    assert s == pytest.approx(150.0 + lado * 10)


def test_lee_un_plano(tmp_path):
    plano = leer_plano(guardar(tmp_path / "Pista de atletismo ñandú"))
    colores = ("amarillo", "blanco", "amarillo")
    assert plano == PistaConocida("PISTA1", 35.0, 90.0, 8, 1.22, 0.0, colores)


def test_solo_hacen_falta_el_alias_el_radio_y_la_recta(tmp_path):
    ruta = guardar(tmp_path, calles=None, ancho_calle=None, meta=None, colores=None)
    assert leer_plano(ruta) == PistaConocida("PISTA1", 35.0, 90.0)


def test_lee_un_plano_guardado_con_el_bloc_de_notas(tmp_path):
    ruta = tmp_path / "pista.json"
    ruta.write_text(json.dumps(JSON), encoding="utf-8-sig")
    assert leer_plano(ruta).alias == "PISTA1"


@pytest.mark.parametrize(
    "cambios",
    [
        {"radio": None},
        {"alias": None},
        {"radio": -35.0},
        {"radio": "36,1"},
        {"recta": float("nan")},
        {"calles": 0},
        {"calles": 7.5},
        {"calles": True},
        {"ancho_calle": 0},
        {"meta": "salida"},
        {"radio": 10**400},
        {"colores": ["amarillo", "blanco", "amarillo"]},
        {"colores": {"inicio": "amarillo"}},
    ],
)
def test_un_plano_con_datos_malos_dice_en_que_archivo(tmp_path, cambios):
    with pytest.raises(ErrorPlano, match="mala.json"):
        leer_plano(guardar(tmp_path, "mala.json", **cambios))


@pytest.mark.parametrize(
    "contenido",
    [b"{roto", b"[1, 2]", b"\xff\xfe\x00", b"[" * 100_000],
    ids=["roto", "lista", "sin_utf8", "anidado"],
)
def test_un_plano_mal_escrito_se_avisa_y_no_impide_leer_los_demas(tmp_path, contenido):
    guardar(tmp_path / "pistas", "buena.json")
    (tmp_path / "pistas" / "mala.json").write_bytes(contenido)
    planos, avisos = buscar_planos(tmp_path / "v.mp4")
    assert [p.alias for p in planos] == ["PISTA1"]
    assert len(avisos) == 1
    assert "mala.json" in avisos[0]


def test_busca_la_carpeta_mas_cercana(tmp_path):
    guardar(tmp_path / "pistas", alias="LEJOS")
    guardar(tmp_path / "data" / "pistas", alias="CERCA")
    planos, avisos = buscar_planos(tmp_path / "data" / "ATL1-ATL2" / "v.mp4")
    assert [p.alias for p in planos] == ["CERCA"]
    assert avisos == []


def test_encuentra_la_carpeta_con_una_ruta_relativa(tmp_path, monkeypatch):
    guardar(tmp_path / "pistas")
    (tmp_path / "videos").mkdir()
    monkeypatch.chdir(tmp_path / "videos")
    assert len(buscar_planos("v.mp4")[0]) == 1


def test_sin_carpeta_no_hay_planos(tmp_path):
    assert buscar_planos(tmp_path / "v.mp4") == ([], [])


def test_los_colores_admiten_mayusculas(tmp_path):
    colores = {"inicio": "Amarillo", "centro": "BLANCO ", "fin": "amarillo"}
    assert leer_plano(guardar(tmp_path, colores=colores)).colores == (
        "amarillo",
        "blanco",
        "amarillo",
    )


def test_un_color_que_no_se_reconoce_no_vale(tmp_path):
    colores = {"inicio": "verde", "centro": "blanco", "fin": "amarillo"}
    with pytest.raises(ErrorPlano, match="amarillo.*blanco"):
        leer_plano(guardar(tmp_path, colores=colores))
