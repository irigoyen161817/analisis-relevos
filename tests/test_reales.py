"""Comprobaciones con vídeos reales y marcas anotadas a mano, que solo existen en local.

Tardan varios minutos: se ejecutan con RELEVOS_REALES=1. Cada `data/referencias/*.json` lleva
el nombre del vídeo, la calle de los atletas (desde 1), las marcas vistas en varios fotogramas y
las distancias conocidas.
"""

import json
import os
from pathlib import Path

import numpy as np
import pytest

from relevos.geometria import ANCHO_CALLE
from relevos.medida import medir_video
from relevos.pista import separacion_de_medida
from relevos.video import info_video
from relevos.zona import ERROR_ADMISIBLE

DATOS = Path(__file__).parent.parent / "data"
REFERENCIAS = sorted((DATOS / "referencias").glob("*.json"))

pytestmark = pytest.mark.skipif(
    not (REFERENCIAS and os.environ.get("RELEVOS_REALES")),
    reason="sin vídeos reales anotados o sin RELEVOS_REALES=1",
)


@pytest.fixture(scope="module", params=REFERENCIAS, ids=lambda r: r.stem)
def medido(request):
    referencia = json.loads(request.param.read_text(encoding="utf-8"))
    medida = medir_video(info_video(DATOS / referencia["video"]))
    puntos = {
        marca["id"]: np.array(
            [
                medida.pista.a_pista(v["fotograma"], np.array([v["px"]], float))[0]
                for v in marca["vistas"]
            ]
        )
        for marca in referencia["marcas"]
    }
    return referencia, medida, puntos


def test_la_calle_de_los_atletas_cumple_el_control(medido):
    referencia, medida, _ = medido
    print(medida.errores)
    assert medida.errores[referencia["calle"] - 1] <= ERROR_ADMISIBLE


def test_cada_marca_cae_en_el_mismo_sitio_desde_cualquier_fotograma(medido):
    _, _, puntos = medido
    separacion = {i: float(np.max(np.ptp(uv, axis=0))) for i, uv in puntos.items()}
    print(separacion)
    assert max(separacion.values()) < 0.3, separacion


def test_las_distancias_anotadas_a_mano_se_cumplen(medido):
    referencia, medida, puntos = medido
    forma = medida.pista.forma
    errores = {}
    for a, b, metros in referencia["distancias"]:
        ua, ub = puntos[a][:, 0].mean(), puntos[b][:, 0].mean()
        # El extremo de una marca cae sobre la línea: se mira la calle por el lado de dentro.
        v = np.mean([puntos[a][:, 1].mean(), puntos[b][:, 1].mean()])
        calle = max(int(np.round(v / ANCHO_CALLE)), 0)
        largo = abs(forma.longitud(ua, ub, separacion_de_medida(forma, calle)))
        errores[a, b] = largo - metros
    print(errores)
    assert all(abs(e) < 0.3 for e in errores.values()), errores
