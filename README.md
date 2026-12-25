# analisis-relevos

[![CI](https://github.com/irigoyen161817/analisis-relevos/actions/workflows/ci.yml/badge.svg)](https://github.com/irigoyen161817/analisis-relevos/actions/workflows/ci.yml)

Herramienta que analiza vídeos de entregas del 4x100, grabados con el móvil en la mano y sin preparar
la pista, y dice cuánto mover la marca de salida del receptor.

Resultado al que se quiere llegar (cifras de ejemplo):

```
Aleja la marca 1,5 pies (±1)
El que llega alcanzó demasiado pronto al receptor: pase a 12 m, objetivo 15-20 m
El receptor salió a tiempo, así que el problema es la marca
```

Está en desarrollo: hoy funcionan `relevos info` y `relevos pista`; falta seguir a los atletas. El diseño está en
[docs/superpowers/specs](docs/superpowers/specs/2026-12-23-analisis-automatico-design.md) y las
decisiones, en [docs/decisiones.md](docs/decisiones.md).

## Instalación

Requiere Python 3.10 o superior.

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# Linux / macOS
source venv/bin/activate

pip install -e ".[dev]"
```

Para la detección de atletas (fase 4): `pip install -e ".[deteccion]"`.

## Uso

```bash
relevos --help
relevos info video.mp4          # resolución, duración, fps nominales y reales, avisos
relevos info video.mp4 --json
```

`relevos info` lee la marca de tiempo real de cada fotograma y avisa si el vídeo tiene
frecuencia variable (VFR) o fotogramas perdidos, si tiene menos de 50 fps reales (por
ejemplo, cámara lenta exportada a 30 fps) o si los fps que declara el fichero no son los reales.
Úsalo con el primer vídeo de cada móvil para comprobar que sirve para medir.

```bash
relevos pista video.mp4         # mide la pista y localiza la zona de entrega
```

`relevos pista` calcula el giro del móvil, mide la pista con las líneas de calle y las marcas de la
zona, y comprueba cada calle con las demás. Un fallo común a todas no lo detecta. Si una calle
falla más de 0,3 m, no da los límites de su zona. Guarda junto al vídeo una vista cenital
(`.pista.png`) y el vídeo con las líneas dibujadas (`.pista.mp4`). Necesita ver las marcas de la zona
en al menos tres calles. Tarda entre 2 y 4 minutos, y cerca de 8 con un vídeo 4K de 12 segundos.

### Pistas conocidas

Si grabas siempre en la misma pista, guarda su plano y la medida será más precisa. Es un archivo JSON en una
carpeta `pistas/` junto al vídeo o en cualquiera de las carpetas que lo contienen, por ejemplo
`data/pistas/PISTA1.json`:

```json
{
  "alias": "PISTA1",
  "radio": 36.5,
  "recta": 84.39,
  "calles": 8,
  "ancho_calle": 1.22,
  "meta": 0.0,
  "colores": {"inicio": "amarillo", "centro": "blanco", "fin": "amarillo"}
}
```

| Campo | Qué es |
|---|---|
| `radio`, `recta` | Radio de la curva y largo de la recta por el borde interior, en metros |
| `calles`, `ancho_calle` | Número de calles y su ancho. Solo se miden pistas con calles de 1,22 m |
| `meta` | Metros desde donde empieza la primera curva hasta la meta, en el sentido de carrera |
| `colores` | Color de las marcas de la zona, `amarillo` o `blanco` |

Solo son obligatorios `alias`, `radio` y `recta`. `relevos pista` comprueba el plano con las marcas que se ven. Si
encaja, da también la posta y, si es seguro, el número de calle contado desde dentro. Si no encaja, avisa del
motivo y mide sin él.

### Grabar

Basta un vídeo normal con el móvil. [Cómo grabar](docs/protocolo.md) recoge lo que mejora la medida:
60 fps, girar sin caminar y que se vean las líneas de la pista.

## Desarrollo

Activa los hooks una vez tras instalar (con el venv activado):

```bash
pre-commit install
```

A partir de ahí, cada `git commit` pasa ruff (lint y formato) y bloquea ficheros grandes
como vídeos, y cada `git push` ejecuta los tests rápidos. Para pasarlos a mano sobre todo el repo:
`pre-commit run --all-files`.

Comandos sueltos:

```bash
ruff check .
ruff format .
pytest -n 4 -m "not lento"   # los rápidos
pytest -n 6                  # todos; tardan varios minutos
```

El trabajo se organiza con issues, milestones (una por fase de la hoja de ruta) y PRs.
Ver [CONTRIBUTING.md](CONTRIBUTING.md).

Los vídeos y sesiones se guardan en `data/`, que no se versiona.
