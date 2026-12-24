"""Medida de la pista y la zona de un vídeo, con el plano de la pista si se conoce."""

import os

from relevos.conocidas import buscar_planos
from relevos.hipotesis import medir_con_plano
from relevos.pista import ErrorPista
from relevos.video import InfoVideo
from relevos.zona import Medida, medir_sin_plano, preparar

PROCESOS_MAXIMOS = 4


def medir_video(info: InfoVideo) -> Medida:
    """Pista en metros y zona de entrega, a partir de un vídeo grabado girando el móvil.

    Se prueban los planos de la carpeta `pistas/` y, si ninguno encaja, se deduce la pista de las
    líneas y las marcas.
    """
    planos, avisos = buscar_planos(info.ruta)
    toma = preparar(info)
    procesos = max(1, min(PROCESOS_MAXIMOS, (os.cpu_count() or 1) // 2))
    descartes = []
    for plano in planos:
        medida, motivo = medir_con_plano(plano, toma, procesos)
        if medida is not None:
            medida.avisos = avisos + medida.avisos
            return medida
        descartes.append(f"No se usa el plano de {plano.alias}: {motivo}.")
    avisos = avisos + descartes
    try:
        medida = medir_sin_plano(toma)
    except ErrorPista as error:
        raise ErrorPista(" ".join([str(error), *avisos])) from error
    medida.avisos = avisos + medida.avisos
    return medida
