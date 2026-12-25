# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Proyecto

`relevos` analiza vídeos de entregas del 4x100 grabados con el móvil en mano, sin preparar la pista, y
dice cuánto mover la marca de salida del receptor. Todo el proyecto (código, identificadores, docs,
issues, commits) está en **español**; mantenerlo así.

Objetivo de producto: subir **cualquier vídeo** de una entrega **sin rellenar nada ni hacer clics** y
obtener la recomendación. Se infiere todo: el giro de la cámara, los metros (con las líneas de la
pista), los dos atletas, la marca y los eventos. Si una medida no es fiable, no se da cifra y se
explica por qué. El diseño vigente está en
`docs/superpowers/specs/2026-12-23-analisis-automatico-design.md`.

**Contexto del proyecto**: `docs/decisiones.md` recoge la idea general del proyecto: objetivo,
estado actual, hoja de ruta, decisiones técnicas agrupadas por tema (D-01…D-12), parámetros
vigentes y preguntas abiertas. Léelo al empezar una sesión y tenlo en cuenta en **cualquier tarea** (código, issues,
docs, revisiones): lo que se haga tiene que encajar con sus decisiones y parámetros. Si una tarea
choca con una decisión o la issue dice otra cosa que el documento, avisa antes de seguir en vez
de elegir por tu cuenta. Cuando se tome una decisión, cambie un parámetro o se cierre una issue,
actualízalo en la misma rama: se reescribe la decisión vigente (o se añade una D-nn si es un
tema nuevo) y se añade una línea a la bitácora.

## Comandos

```bash
python -m venv venv && venv\Scripts\activate     # Windows (Linux/macOS: source venv/bin/activate)
pip install -e ".[dev]"                          # extra [deteccion] = ultralytics, para la fase 4
pre-commit install                               # instala hooks pre-commit, commit-msg y pre-push

ruff check . && ruff format --check .
pytest -n 4 -m "not lento"                       # tests rápidos, los del hook de push (~30 s)
pytest -n 6                                      # todos, repartidos en 6 procesos
pytest tests/test_video.py::test_nombre -q       # un solo test
pre-commit run --all-files

relevos info VIDEO [--json]                      # fps reales, VFR y avisos de un vídeo
relevos pista VIDEO [--json]                     # mide la pista y la zona (tarda minutos)
RELEVOS_REALES=1 pytest tests/test_reales.py -s  # con los vídeos y anotaciones de data/
```

El hook de pre-push ejecuta los tests rápidos con `language: system`: necesita el venv en el
PATH, o falla con «No module named pytest». La CI (`.github/workflows/ci.yml`) repite ruff y
los rápidos en Python 3.10–3.12, y pasa los lentos en 3.12. Un test que genera un vídeo o repite el
ajuste completo de la pista lleva `@pytest.mark.lento`; antes de abrir una PR que toque la medida,
pásalos todos en local.

## Arquitectura

Paquete en layout `src/` (`src/relevos/`), CLI con argparse en `cli.py`: cada subcomando es una
función `comando_<nombre>(args) -> int` registrada con `set_defaults(funcion=...)`. Los errores
esperados se lanzan como excepciones propias (p. ej. `ErrorVideo`) y la CLI los convierte en
mensaje a stderr y código 1. Las salidas `--json` usan `ensure_ascii=False, allow_nan=False`.

`video.py` es la base de todo lo demás:
- **Marcas de tiempo reales**: `leer_timestamps` hace `grab()` y lee `CAP_PROP_POS_MSEC` de cada
  fotograma. El resto del código debe usar siempre `InfoVideo.timestamps`, **nunca `índice / fps`**
  (los móviles graban con frecuencia variable).
- `InfoVideo` valida en `__post_init__` (≥2 marcas, finitas, mediana de intervalos > 0) y lo
  dudoso (marcas repetidas sueltas, VFR, < 50 fps, fps nominales distintos de los reales) se
  devuelve como avisos en `avisos()`, no como error.

Hechos: `camara.py` (rotación y focal de cada fotograma con el fondo), `lineas.py` y
`pista.py` (un solo ajuste de la pista a las líneas de calle, con escala por el ancho de 1,22 m
y las marcas de zona a 20 y 10 m de la línea central),
`zona.py` (vista cenital, marcas de la zona y `medir_sin_plano`), `dibujo.py`, `conocidas.py` (planos
de pistas conocidas y sitio de cada marca), `encaje.py` (cámara de cada fotograma sobre un plano),
`hipotesis.py` (posta, número de calle y `medir_con_plano`) y `medida.py` (`medir_video`: prueba los
planos de `pistas/` y, si ninguno encaja, mide sin plano; D-12).
Previstos: `atletas.py` (YOLO-pose y trayectorias),
`eventos.py` (marca, arranque y pase) y `marca.py` (cuánto moverla). El vídeo
puede ser de cualquier posta: no suponer el lugar ni la forma. El detalle está en D-02 a D-10.

Tests con vídeos sintéticos generados en el propio test (`cv2.VideoWriter`, mp4v) y datos
sintéticos; no hay vídeos reales en el repo. `tests/test_reales.py` usa vídeos de
`data/` y solo se ejecuta si se pide.

## Convenciones del repo

- Una issue por unidad de trabajo, con milestone (F1–F8) y en el Project «Relevos».
- Ramas `feat|fix|docs/<n>-slug` desde `main`; nunca push directo a `main`.
- Mensajes de commit y títulos de PR: `[#<issue>] <descripción corta>` (imperativo, sin punto
  final). El hook commit-msg los rechaza si no; solo se permite squash merge, así que el título
  de la PR acaba siendo el commit en `main`. PR con `Closes #n`.
- Estado en el Project: al empezar una issue, pasarla a «In Progress»; al abrir su PR, a
  «In Review». El cambio a «In Review» va después de `gh pr create`: el flujo «Pull request
  linked to issue» del Project puede devolverla a «In Progress» al enlazar la PR. «Done» lo pone
  el flujo «Item closed» al cerrarse la issue. Con `gh`:
  ```bash
  ITEM=$(gh project item-list 1 --owner @me --limit 500 --format json \
    --jq '.items[] | select(.content.number == <n>) | .id')
  gh project item-edit --project-id PVT_kwHOD2BL4s4Bn8_X --id "$ITEM" \
    --field-id PVTSSF_lAHOD2BL4s4Bn8_XzhmfPY0 --single-select-option-id <opción>
  ```
  Opciones del campo Status: `598481ae` = In Progress, `1fbc5e18` = In Review.
- PRs dependientes se apilan con `gh stack` (extensión gh-stack).
- Skills del proyecto en `.claude/skills/` (antislop: núcleo, comentarios de código y textos;
  ver su README). Aplican también a lo que se escribe en español. **Cárgalas siempre antes de
  escribir o editar**, sin esperar a que se pidan: `antislop` + `antislop-code` para código y
  comentarios; `antislop` + `antislop-copywriting` para docs, issues, PRs y commits.
- Plugin [superpowers](https://github.com/obra/superpowers), declarado en `.claude/settings.json`
  (Claude Code propone instalarlo al abrir el repo). Sus skills se siguen, salvo en lo que este
  fichero diga otra cosa:
  - Las ramas se integran siempre con PR y squash merge. En `finishing-a-development-branch`
    no se ofrece el merge local a `main`.
  - Specs y planes en español, en `docs/superpowers/`. Las decisiones siguen yendo a
    `docs/decisiones.md`.
  - `subagent-driven-development` y `dispatching-parallel-agents` solo cuando se pidan.
  - Para cuestionar una idea, `grilling` (una pregunta cada vez); `brainstorming` para diseñar
    algo nuevo.
  - Las PRs se revisan con `requesting-code-review`. Su plantilla es genérica, así que el
    prompt del revisor lleva siempre: la issue con sus criterios de aceptación,
    `docs/decisiones.md`, las convenciones de `CONTRIBUTING.md` (formato de rama y título,
    `Closes #n`), la regla de marcas de tiempo reales (nunca `índice / fps`), que no se suba
    nada de `data/` ni vídeos, y ejecutar `ruff check .` y `pytest`. Los comentarios en GitHub
    solo se publican si se piden.
- El repo es **público**: vídeos, sesiones y nombres reales van solo en `data/` (ignorado por
  git); en el repo solo alias (ATL1, ATL2…). `.gitignore` también excluye `*.mp4`, `*.mov`, `*.pt`.
- Consejos de grabación en `docs/protocolo.md`.
- Windows: `core.autocrlf=true` (no añadir `mixed-line-ending --fix=lf`); en Git Bash los
  acentos de la salida por tubería se ven mal, PowerShell los muestra bien.
