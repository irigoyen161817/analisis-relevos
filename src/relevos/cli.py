"""Punto de entrada de la línea de comandos `relevos`."""

import argparse
import json
import sys
from pathlib import Path

from relevos import __version__
from relevos.camara import ErrorCamara
from relevos.dibujo import dibujar_ortofoto, dibujar_video
from relevos.pista import ErrorPista
from relevos.video import ErrorVideo, info_video
from relevos.zona import ERROR_ADMISIBLE, error_de_zona, medir_video


def comando_info(args: argparse.Namespace) -> int:
    try:
        info = info_video(args.video)
    except ErrorVideo as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if args.json:
        datos = {
            "ruta": str(info.ruta),
            "ancho": info.ancho,
            "alto": info.alto,
            "fotogramas": info.fotogramas,
            "duracion_s": info.duracion,
            "fps_nominal": info.fps_nominal,
            "fps_real": info.fps_real,
            "vfr": info.es_vfr,
            "avisos": info.avisos(),
        }
        print(json.dumps(datos, ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    print(f"Vídeo:        {info.ruta}")
    print(f"Resolución:   {info.ancho}x{info.alto}")
    print(f"Duración:     {info.duracion:.2f} s")
    print(f"Fotogramas:   {info.fotogramas}")
    print(f"Fps nominal:  {info.fps_nominal:.2f}")
    print(f"Fps reales:   {info.fps_real:.2f}")
    print(f"Frecuencia:   {'variable (VFR)' if info.es_vfr else 'constante'}")
    avisos = info.avisos()
    if avisos:
        print()
        for aviso in avisos:
            print(f"AVISO: {aviso}")
    return 0


def _metros(valor: float | None) -> float | None:
    return None if valor is None else round(float(valor), 2)


def comando_pista(args: argparse.Namespace) -> int:
    try:
        info = info_video(args.video)
        medida = medir_video(info)
    except (ErrorVideo, ErrorCamara, ErrorPista) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    pista = medida.pista
    ruta = Path(args.video)
    vista, anotado = ruta.with_suffix(".pista.png"), ruta.with_suffix(".pista.mp4")
    avisos = info.avisos() + medida.avisos
    guardados = []
    for guardar, destino in (
        (lambda: dibujar_ortofoto(medida, vista), vista),
        (lambda: dibujar_video(info, medida, anotado), anotado),
    ):
        try:
            guardar()
            guardados.append(destino.name)
        except OSError as e:
            avisos.append(f"No se ha podido guardar {destino.name}: {e}")

    fiable = 100 * float(pista.fiable.mean())
    if not medida.fiable:
        avisos.append(
            "La medida no es fiable: al comprobarla con calles que no se usaron en el ajuste, "
            f"falla más de {ERROR_ADMISIBLE} m. No se dan los límites de la zona."
        )
    if fiable < 90:
        avisos.append(f"La cámara solo se sigue bien en el {fiable:.0f} % del vídeo.")
    error = float(medida.error_zona_m)
    datos = {
        "forma": {
            "radios_m": [_metros(1 / abs(k)) if k else None for k in pista.forma.curvaturas],
            "cortes_m": [_metros(c) for c in pista.forma.cortes],
            "calles": pista.calles,
        },
        "altura_m": _metros(pista.camaras[0].altura),
        "residuo_m": round(pista.residuo_m, 3),
        "error_zona_m": round(error, 3) if error < float("inf") else None,
        "medida_fiable": medida.fiable,
        "sentido": medida.sentido,
        "fiable_pct": round(fiable, 1),
        # u es la posición sobre la línea de calle más cercana a la cámara, no sobre cada calle.
        "zonas": [
            {
                "calle": z.calle,
                "inicio_u": _metros(z.inicio),
                "centro_u": _metros(z.centro),
                "fin_u": _metros(z.fin),
                "error_m": _metros(error_de_zona(z, pista.forma)),
            }
            for z in medida.zonas
            if medida.fiable
        ],
        "avisos": avisos,
    }
    if args.json:
        print(json.dumps(datos, ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    radios = [f"curva de {r:.0f} m" if r else "recta" for r in datos["forma"]["radios_m"]]
    print(f"Pista:        {', '.join(radios)}; {pista.calles} calles a la vista")
    print(f"Cámara:       a {datos['altura_m']:.2f} m de altura, fiable en el {fiable:.0f} %")
    if datos["error_zona_m"] is None:
        print("Comprobación: no hay calles suficientes para comprobar la medida")
    else:
        print(f"Comprobación: {100 * error:.0f} cm de diferencia máxima entre calles")
    if medida.fiable:
        print(f"Zona:         se reconoce en {len(medida.zonas)} calles")
    if guardados:
        print(f"Guardado:     {' y '.join(guardados)}")
    for aviso in avisos:
        print(f"AVISO: {aviso}")
    return 0


def crear_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="relevos",
        description="Análisis en vídeo de las entregas del 4x100.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="comando", metavar="COMANDO")

    info = subparsers.add_parser("info", help="Muestra los fps reales y los metadatos de un vídeo.")
    info.add_argument("video", help="Ruta del vídeo.")
    info.add_argument("--json", action="store_true", help="Salida en formato JSON.")
    info.set_defaults(funcion=comando_info)

    pista = subparsers.add_parser(
        "pista", help="Mide la pista y localiza la zona de entrega en un vídeo."
    )
    pista.add_argument("video", help="Ruta del vídeo.")
    pista.add_argument("--json", action="store_true", help="Salida en formato JSON.")
    pista.set_defaults(funcion=comando_pista)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = crear_parser()
    args = parser.parse_args(argv)
    if args.comando is None:
        parser.print_help()
        return 0
    return args.funcion(args)


if __name__ == "__main__":
    raise SystemExit(main())
