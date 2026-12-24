from dataclasses import replace

import cv2
import numpy as np
import pytest
from sintetico_plano import FOCAL, PERALTE, toma_plano

from relevos.conocidas import PistaConocida
from relevos.encaje import (
    Encaje,
    ajustar,
    como_pista,
    cuentas_posibles,
    emparejar,
    encajar,
    lineas_vistas,
    reunir,
)
from relevos.geometria import ANCHO_CALLE
from relevos.lineas import PuntosLinea
from relevos.zona import Fotos

PLANO = PistaConocida("PRUEBA", 36.5, 84.39)
# Metros por la pista y separación del borde interior: en curva, en recta y cerca del cambio.
CASOS = [(100.0, -2.5), (100.0, 12.8), (113.0, -2.0), (160.0, -3.0), (200.0, 14.0)]


def error_a_lo_largo(encaje, toma):
    """Mayor fallo a lo largo de 12 puntos a menos de 15 m, sin contar un corrimiento común."""
    borde = 0.0 if toma.v < 0 else PLANO.calles * ANCHO_CALLE
    hacia = 1 if toma.v < 0 else -1
    s, v = np.meshgrid(toma.s + np.array([-9, -6, -3, 3, 6, 9]), borde + hacia * np.arange(1, 7))
    s, v = s.ravel(), v.ravel()
    lejos = np.linalg.norm(toma.a_local(PLANO.a_mundo(s, v)), axis=1)
    # Cada punto, en el fotograma en el que sale más centrado.
    vistas = np.array([toma.ver(i, s, v) for i in sorted(toma.puntos)])
    al_centro = np.nan_to_num(abs(vistas[..., 0] - toma.tamano[0] / 2), nan=np.inf)
    k = np.argmin(al_centro, axis=0)
    sirven = np.flatnonzero(np.isfinite(al_centro.min(axis=0)) & (lejos < 15))
    assert len(sirven) >= 12
    sirven = sirven[np.linspace(0, len(sirven) - 1, 12).astype(int)]
    px = vistas[k[sirven], sirven] * 1280 / toma.tamano[0]
    medido, _ = encaje.a_calles(np.array(sorted(toma.puntos))[k[sirven]], px)
    fallo = medido - s[sirven]
    media = PLANO.vuelta / 2
    fallo = (fallo - fallo[0] + media) % PLANO.vuelta - media
    return float(np.max(abs(fallo - np.median(fallo))))


def separacion_media(v, posiciones):
    """v del móvil, no de quien graba: el brazo y un paso hacia delante se ven igual."""
    return v - np.sign(v) * np.mean(posiciones[:, 1])


def ajustar_desde_cerca(toma, s, v):
    fotogramas = sorted(toma.puntos)
    # La orientación de partida lleva el error del giro calculado con el fondo.
    rotaciones = toma.giro.rotaciones[fotogramas] @ toma.camaras[0].rotacion
    inicial = Encaje(
        plano=PLANO,
        lado=1 if v > 0 else -1,
        s=s + 0.3,
        v=v + 0.2,
        altura=1.5,
        focal=FOCAL,
        distorsion=0.0,
        brazo=0.4,
        peralte=0.007,
        fotogramas=np.array(fotogramas),
        rotaciones=rotaciones,
        movimientos=np.zeros((len(fotogramas), 2)),
        acierto=0.0,
    )
    datos = reunir(toma.giro, toma.puntos, toma.parejas, toma.tamano, rotaciones)
    return ajustar(inicial, datos, range(len(fotogramas)), (0.35, 0.2, 0.12), final=True)


@pytest.mark.lento
@pytest.mark.parametrize(("s", "v"), CASOS)
def test_recupera_la_camara(s, v):
    toma = toma_plano(PLANO, s, v, distorsion=-0.035, camina=0.3, torcido=1.0)
    encaje = ajustar_desde_cerca(toma, s, v)
    assert encaje.altura == pytest.approx(1.65, abs=0.03)
    real = separacion_media(v, np.array([toma.camaras[i].posicion for i in toma.puntos]))
    assert separacion_media(encaje.v, encaje.posiciones()) == pytest.approx(real, abs=0.05)
    assert encaje.distorsion == pytest.approx(-0.035, abs=0.01)
    assert error_a_lo_largo(encaje, toma) < 0.1
    assert encaje.acierto > 0.6


def ampliar(toma, veces):
    """La misma toma grabada con más resolución."""
    puntos = {i: PuntosLinea(p.px * veces, p.direccion) for i, p in toma.puntos.items()}
    return replace(
        toma,
        giro=replace(toma.giro, focales=toma.giro.focales * veces),
        puntos=puntos,
        parejas=toma.parejas * np.array([veces] * 4 + [1, 1]),
        camaras=[
            replace(c, focal=c.focal * veces, centro=tuple(np.array(c.centro) * veces))
            for c in toma.camaras
        ],
        tamano=tuple(t * veces for t in toma.tamano),
    )


@pytest.mark.lento
def test_4k_da_lo_mismo():
    toma = toma_plano(PLANO, 100.0, -2.5, distorsion=-0.035)
    normal, grande = (ajustar_desde_cerca(t, 100.0, -2.5) for t in (toma, ampliar(toma, 3)))
    for campo in ("s", "v", "altura", "focal", "distorsion"):
        assert getattr(grande, campo) == pytest.approx(getattr(normal, campo), abs=1e-3)


def test_empareja_con_los_numeros_y_los_pixeles_del_video():
    ruido = np.random.default_rng(0).integers(0, 255, (90, 160, 3), dtype=np.uint8)
    imagen = cv2.resize(ruido, (1280, 720), interpolation=cv2.INTER_CUBIC)
    corrida = np.roll(imagen, 24, axis=1)
    # Las fotos están a la mitad de la resolución del vídeo.
    parejas = emparejar(Fotos({4: imagen, 9: corrida}, 0.5), [4, 9])
    assert len(parejas) > 100
    assert (parejas[:, 4:] == [4, 9]).all()
    assert np.median(parejas[:, 2:4] - parejas[:, :2], axis=0) == pytest.approx([48, 0], abs=0.5)
    assert parejas[:, 0].max() > 1500


def test_sin_parejas_no_falla():
    lisa = np.zeros((720, 1280, 3), np.uint8)
    assert emparejar(Fotos({0: lisa, 1: lisa}, 1.0), [0, 1]).shape == (0, 6)


@pytest.mark.lento
@pytest.mark.parametrize(("s", "v"), CASOS)
def test_encuentra_la_camara_sin_ayuda(s, v):
    toma = toma_plano(PLANO, s, v, distorsion=-0.035, camina=0.3, torcido=1.0)
    encajes = encajar(PLANO, toma.giro, toma.puntos, toma.parejas, toma.tamano)
    # En plena recta, desde dentro y desde fuera se ve lo mismo: el lado lo deciden las marcas.
    encaje = next(e for e in encajes[:2] if e.lado == (1 if v > 0 else -1))
    assert encaje.acierto > encajes[0].acierto - 0.01
    assert encaje.altura == pytest.approx(1.65, abs=0.05)
    assert error_a_lo_largo(encaje, toma) < 0.15
    aciertos = [e.acierto for e in encajes]
    assert aciertos == sorted(aciertos, reverse=True)


@pytest.mark.lento
def test_sin_lineas_no_hay_encaje():
    toma = toma_plano(PLANO, 100.0, -2.5)
    rng = np.random.default_rng(0)
    for i in toma.puntos:
        angulo = rng.uniform(0, np.pi, 400)
        toma.puntos[i] = PuntosLinea(
            rng.uniform((0, 0), toma.tamano, (400, 2)),
            np.column_stack([np.cos(angulo), np.sin(angulo)]),
        )
    assert encajar(PLANO, toma.giro, toma.puntos, toma.parejas, toma.tamano) == []


def test_sin_puntos_no_hay_encaje():
    toma = toma_plano(PLANO, 100.0, -2.5, n=5)
    vacio = PuntosLinea(np.zeros((0, 2)), np.zeros((0, 2)))
    puntos = dict.fromkeys(toma.puntos, vacio)
    assert encajar(PLANO, toma.giro, puntos, toma.parejas, toma.tamano) == []


@pytest.mark.lento
def test_las_lineas_vistas_siguen_la_cuenta_del_encaje():
    toma = toma_plano(PLANO, 100.0, -5.0)
    encaje = ajustar_desde_cerca(toma, 100.0, -5.0)
    with pytest.raises(ValueError, match="fotograma 1"):
        encaje.a_calles(1, np.array([[640.0, 600.0]]))
    datos = reunir(toma.giro, toma.puntos, toma.parejas, toma.tamano, encaje.rotaciones)
    desde, hasta = lineas_vistas(encaje, datos)
    assert desde == 0 and 6 <= hasta <= 8
    corrido = replace(encaje, v=encaje.v - 2 * ANCHO_CALLE)
    assert lineas_vistas(corrido, datos) == (-2, hasta - 2)
    assert cuentas_posibles(corrido, (-2, 6)) == [2]
    assert cuentas_posibles(corrido, (-2, 5)) == [2, 3]
    assert cuentas_posibles(corrido, (-4, 8)) == []


@pytest.mark.parametrize(("s", "v"), CASOS)
def test_como_pista_mide_lo_mismo_que_el_encaje(s, v):
    toma = toma_plano(PLANO, s, v, distorsion=-0.035, camina=0.3, n=8)
    fotogramas = np.array(sorted(toma.puntos))
    camaras = [toma.camaras[i] for i in fotogramas]
    frentes = np.array([c.rotacion[2, :2] / np.linalg.norm(c.rotacion[2, :2]) for c in camaras])
    encaje = Encaje(
        PLANO, 1 if v > 0 else -1, s, v, 1.65, FOCAL, -0.035, 0.3, PERALTE, fotogramas,
        np.array([c.rotacion for c in camaras]),
        np.array([c.posicion for c in camaras]) - 0.3 * frentes, 0.9,
    )  # fmt: skip
    tiempos = np.arange(len(toma.camaras)) / 60
    pista = como_pista(encaje, toma.giro, tiempos, toma.tamano, 0.01)
    assert len(pista.camaras) == len(toma.camaras)
    # También en los fotogramas que quedan entre dos de los ajustados.
    for i in (0, 4, 11, len(tiempos) - 1):
        calles = np.linspace(0.5, 7.5, 12) * ANCHO_CALLE
        for sitio in (s - 4, s + 6):
            px = toma.ver(i, sitio, calles)
            vistos = np.isfinite(px).all(1)
            xy = pista.forma.a_mundo(pista.a_pista(i, px[vistos]))
            medido_s, medido_v = encaje.en_el_plano(xy)
            assert medido_v == pytest.approx(calles[vistos], abs=0.03)
            assert (medido_s - sitio + 100) % PLANO.vuelta - 100 == pytest.approx(0, abs=0.03)
