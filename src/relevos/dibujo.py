"""Imágenes y vídeos para comprobar a simple vista lo que ha medido el programa."""

from pathlib import Path

import cv2
import numpy as np

from relevos.geometria import ANCHO_CALLE, Camara, FormaPista
from relevos.video import InfoVideo
from relevos.zona import DETALLE, Medida

ANCHO_VIDEO = 1280
BLANCO, ROJO = (255, 255, 255), (0, 0, 230)
COLORES_ZONA = ((0, 200, 0), (230, 0, 230), ROJO)
"""Inicio, línea central y fin."""


def _limites(medida: Medida):
    for zona in medida.zonas:
        limites = (zona.inicio, zona.centro, zona.fin)
        for u, color in zip(limites, COLORES_ZONA, strict=True):
            if u is not None:
                yield zona.calle, u, color


def dibujar_ortofoto(medida: Medida, ruta: Path) -> None:
    """Vista cenital con una regla en metros y los límites de la zona de cada calle."""
    orto = medida.ortofoto
    imagen = orto.imagen.copy()
    visto = np.nonzero(orto.vista.any(axis=0))[0]
    for calle, u, color in _limites(medida):
        columna, filas = orto.columnas(u), orto.franja(calle)
        cv2.line(imagen, (columna, filas.start), (columna, filas.stop), color, 2)
    regla = np.zeros((28, imagen.shape[1], 3), np.uint8)
    primero = int(np.ceil(orto.u0 / 5) * 5)
    for metro in range(primero, int(orto.u0 + imagen.shape[1] * DETALLE), 5):
        columna = orto.columnas(metro)
        cv2.line(regla, (columna, 0), (columna, 8), BLANCO, 1)
        cv2.putText(regla, f"{metro} m", (columna + 4, 22), 0, 0.5, BLANCO, 1, cv2.LINE_AA)
    imagen = np.vstack([imagen, regla])[:, visto[0] : visto[-1] + 1]
    _guardar_imagen(ruta, imagen)


def _guardar_imagen(ruta: Path, imagen: np.ndarray) -> None:
    # cv2.imwrite falla en Windows con acentos en la ruta.
    correcto, datos = cv2.imencode(ruta.suffix, imagen)
    if not correcto:
        raise OSError(f"No se puede guardar la imagen: {ruta}")
    ruta.write_bytes(datos.tobytes())


def _trazar(imagen, camara: Camara, forma: FormaPista, uv, color, grosor=1) -> None:
    px = camara.ver(forma, uv)
    dentro = np.isfinite(px).all(axis=1) & (abs(px) < 4 * ANCHO_VIDEO).all(axis=1)
    for a, b, vale in zip(px[:-1], px[1:], dentro[:-1] & dentro[1:], strict=True):
        if vale:
            inicio, fin = (tuple(int(c) for c in np.round(p)) for p in (a, b))
            cv2.line(imagen, inicio, fin, color, grosor, cv2.LINE_AA)


def dibujar_video(info: InfoVideo, medida: Medida, ruta: Path) -> None:
    """Vídeo con las líneas de calle medidas y la zona dibujadas encima."""
    pista = medida.pista
    escala = min(1.0, ANCHO_VIDEO / info.ancho)
    tamano = (round(info.ancho * escala / 2) * 2, round(info.alto * escala / 2) * 2)
    captura = cv2.VideoCapture(str(info.ruta))
    escritor = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), info.fps_real, tamano)
    if not escritor.isOpened():
        captura.release()
        raise OSError(f"No se puede crear el vídeo: {ruta}")
    us = np.arange(-40, 40.1, 1.0)
    try:
        for camara, fiable in zip(pista.camaras, pista.fiable, strict=True):
            correcto, imagen = captura.read()
            if not correcto:
                break
            imagen = cv2.resize(imagen, tamano, interpolation=cv2.INTER_AREA)
            camara = camara.a_escala(escala)
            if fiable:
                for linea in range(pista.calles + 1):
                    uv = np.column_stack([us, np.full(len(us), linea * ANCHO_CALLE)])
                    _trazar(imagen, camara, pista.forma, uv, BLANCO)
                for calle, u, color in _limites(medida):
                    uv = np.array([[u, calle * ANCHO_CALLE], [u, (calle + 1) * ANCHO_CALLE]])
                    _trazar(imagen, camara, pista.forma, uv, color, 2)
            else:
                cv2.putText(imagen, "camara no fiable", (20, 40), 0, 1, ROJO, 2, cv2.LINE_AA)
            escritor.write(imagen)
    finally:
        captura.release()
        escritor.release()
