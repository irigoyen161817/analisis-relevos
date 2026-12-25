"""Punto de entrada de la línea de comandos `relevos`."""

import argparse
import json
import sys
from pathlib import Path

from relevos import __version__
from relevos.camara import ErrorCamara
from relevos.dibujo import dibujar_ortofoto, dibujar_video
from relevos.medida import medir_video
from relevos.pista import ErrorPista
from relevos.video import ErrorVideo, info_video
from relevos.zona import ERROR_ADMISIBLE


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


POSTAS = {1: "primera", 2: "segunda", 3: "tercera"}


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
            "La medida no es fiable: ninguna calle cumple el control, que admite hasta "
            f"{ERROR_ADMISIBLE} m de error. No se dan los límites de la zona."
        )
    if fiable < 90:
        avisos.append(f"La cámara solo se sigue bien en el {fiable:.0f} % del vídeo.")
    zonas = medida.zonas_fiables
    vistas = {z.calle for z in medida.zonas} | set(medida.errores)
    descartadas = vistas - {z.calle for z in zonas}
    plano = medida.plano
    con_numeros = plano is not None and plano.numeros is not None
    if plano is not None and not con_numeros:
        avisos.append("El número de calle no es seguro: se cuentan desde la cámara.")

    # Con plano, la primera calle interna es la del borde de la pista, que puede no verse.
    primera = min(vistas, default=0) if plano is not None else 0

    def numero(calle: int) -> int:
        return plano.numeros[calle] if con_numeros else calle - primera + 1

    zonas = sorted(zonas, key=lambda z: numero(z.calle))
    sin_comprobar = [str(numero(z.calle)) for z in zonas if z.calle not in medida.errores]
    if plano is not None and sin_comprobar:
        cuales = "la calle" if len(sin_comprobar) == 1 else "las calles"
        avisos.append(
            f"La zona de {cuales} {', '.join(sin_comprobar)} sale solo del plano: no se ven "
            "marcas claras para comprobarla."
        )
    datos = {
        "pista": plano.alias if plano else "desconocida",
        "posta": plano.posta if plano else None,
        "numeracion": "pista" if con_numeros else "camara",
        "forma": {
            "radios_m": [_metros(1 / abs(k)) if k else None for k in pista.forma.curvaturas],
            "cortes_m": [_metros(c) for c in pista.forma.cortes],
            "calles": pista.calles,
        },
        "altura_m": _metros(pista.camaras[0].altura),
        "residuo_m": round(pista.residuo_m, 3),
        "medida_fiable": medida.fiable,
        "sentido": medida.sentido,
        "fiable_pct": round(fiable, 1),
        # Las calles se cuentan desde 1: desde dentro si `numeracion` es «pista» y, si es «camara»,
        # empezando por la más cercana.
        # u es la posición sobre la línea de calle más cercana a la cámara, no sobre cada calle.
        "zonas": [
            {
                "calle": numero(z.calle),
                "inicio_u": _metros(z.inicio),
                "centro_u": _metros(z.centro),
                "fin_u": _metros(z.fin),
                "error_m": _metros(medida.errores.get(z.calle)),
            }
            for z in zonas
        ],
        "calles_descartadas": [
            {"calle": numero(calle), "error_m": _metros(medida.errores.get(calle))}
            for calle in sorted(descartadas, key=numero)
        ],
        "avisos": avisos,
    }
    if args.json:
        print(json.dumps(datos, ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    radios = [f"curva de {r:.0f} m" if r else "recta" for r in datos["forma"]["radios_m"]]
    if plano:
        print(f"Lugar:        {plano.alias}, {POSTAS[plano.posta]} posta")
    print(f"Pista:        {', '.join(radios)}; {pista.calles} calles a la vista")
    print(f"Cámara:       a {datos['altura_m']:.2f} m de altura, fiable en el {fiable:.0f} %")
    if medida.errores:
        errores = [
            f"calle {numero(calle)}, {100 * error:.0f} cm"
            + (" (no vale)" if error > ERROR_ADMISIBLE else "")
            for calle, error in sorted(medida.errores.items(), key=lambda e: numero(e[0]))
        ]
        print(f"Comprobación: {'; '.join(errores)}")
    else:
        print("Comprobación: no hay ninguna calle con dos límites a la vista")
    if zonas:
        numeros = ", ".join(str(numero(z.calle)) for z in zonas)
        print(
            f"Zona:         fiable en {'la calle' if len(zonas) == 1 else 'las calles'} {numeros}"
        )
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
