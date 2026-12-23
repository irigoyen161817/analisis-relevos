# Cámara y pista: plan de implementación

> **Para agentes:** SUB-SKILL OBLIGATORIA: usar superpowers:executing-plans (o
> superpowers:subagent-driven-development si el usuario la elige) para seguir este plan tarea a
> tarea. Los pasos llevan casillas (`- [ ]`).

**Objetivo:** convertir píxeles en metros de pista en un vídeo con el móvil en mano, sin clics, y medir
el error antes de construir el resto.

**Arquitectura:** `camara.py` calcula la rotación y la focal de cada fotograma con el fondo.
`lineas.py` extrae puntos de las líneas del suelo y `pista.py` ajusta con todos ellos una sola pista.
`zona.py` une el suelo en una ortofoto, donde se buscan los límites de la zona. `relevos pista` lo
ejecuta y enseña el resultado.

**Tecnología:** Python >= 3.10, OpenCV, NumPy, SciPy (`least_squares`), pytest. Sin dependencias nuevas.

**Spec:** [2026-12-23-analisis-automatico-design.md](../specs/2026-12-23-analisis-automatico-design.md)

## Qué cubre este plan

La fase 1 de la spec (§8) y la puesta al día del proyecto (§9). Las fases siguientes tendrán su plan
cuando se supere el control de la Tarea 7, porque dependen de la precisión que salga aquí:

| Plan | Contenido | Entrega |
|---|---|---|
| 1 (este) | Cámara, pista y zona | `relevos pista` y el error medido |
| 2 | Atletas: detección, papeles y trayectorias | Vídeo con los dos atletas seguidos |
| 3 | Marca y eventos | Arranque, pase y marca en el vídeo |
| 4 | Recomendación y salida | `relevos analizar` |

## Restricciones globales

- Código, identificadores, textos y commits en español. Líneas de 100 caracteres como máximo.
- Tiempos siempre de `InfoVideo.timestamps`, nunca `índice / fps`.
- Ancho de calle 1,22 m. Longitud de la zona 30 m. `s = 0` en el inicio de la zona, creciente en el
  sentido de carrera.
- La distancia de 30 m comprueba la escala; nunca se usa para fijarla.
- El producto no pide clics ni datos. Las anotaciones a mano son solo para desarrollo.
- Vídeos, fotogramas, ortofotos y anotaciones se quedan en `data/`. Nada de eso va al repo.
- Errores esperados con excepción propia; la CLI los muestra en stderr y devuelve 1.
- `--json` con `ensure_ascii=False, allow_nan=False`.
- Commits `[#<n>] <descripción>` y PR con `Closes #<n>`. `.claude/settings.json` tiene un cambio
  local ajeno a este trabajo: no incluirlo en ningún commit.

## Foco de revisión

1. **Quien graba camina o el móvil se desplaza**: el tramo se marca como no fiable, no se da una
   medida falsa (Tarea 3).
2. **Atletas grandes que tapan buena parte del fondo**: no arrastran el cálculo de la cámara
   (Tarea 3).
3. **Zona a caballo entre curva y recta**, habitual en el 4x100: el ajuste elige la forma correcta
   (Tarea 5).
4. **Vídeo donde casi no se ven líneas**: `ErrorPista` con el motivo (Tarea 5).
5. **Pista roja o de otro color**: las líneas se detectan por contraste, no por el azul (Tarea 4).

## Archivos

| Archivo | Responsabilidad |
|---|---|
| `src/relevos/geometria.py` | Pista y cámara ideales: de metros a píxel y al revés |
| `src/relevos/camara.py` | Rotación y focal de cada fotograma |
| `src/relevos/lineas.py` | Puntos de líneas en un fotograma |
| `src/relevos/pista.py` | Ajuste de la pista a los puntos |
| `src/relevos/zona.py` | Ortofoto y límites de la zona |
| `src/relevos/cli.py` | Subcomando `pista` |
| `tests/sintetico.py` | Vídeos de una pista dibujada con posiciones conocidas |
| `tests/test_reales.py` | Comprobaciones con `data/`; se omiten si no hay vídeos |

---

### Tarea 1: Poner al día el proyecto

**Archivos:** modificar `docs/decisiones.md`, `docs/protocolo.md`, `README.md`, `CLAUDE.md`; añadir la
spec y este plan.

- [ ] **Paso 1:** crear la issue «Rehacer el proyecto con análisis automático sin platillos» y la rama
  `docs/<n>-analisis-automatico`. Pasar la issue a «In Progress».
- [ ] **Paso 2:** cargar `antislop` y `antislop-copywriting`. Aplicar la §9 de la spec a los cuatro
  documentos. En la bitácora, una línea del 2026-12-23 con lo que cambia y por qué.
- [ ] **Paso 3:** renombrar los milestones: F3 «Cámara y pista», F4 «Atletas», F5 «Marca y eventos», F6
  «Recomendación y salida». Mantener F7 y F8 para lo aplazado.
- [ ] **Paso 4:** cerrar como «not planned» #5, #8-#16 y #27, con un comentario que enlace la spec.
  Reescribir #7, #17, #18, #19, #21, #22, #23, #24, #25 y #26 según la spec, con su milestone y su
  «Depende de». Pasar #20 a F8.
- [ ] **Paso 5:** crear las issues «Calcular el giro de la cámara con el fondo» (Tareas 2 y 3) y «Medir
  la pista con sus líneas» (Tareas 4 a 7), en F3. La segunda depende de la primera.
- [ ] **Paso 6:** comprobar que no quedan restos: `grep -rniE "platillo|sesion\.json|solvePnP" README.md
  CLAUDE.md docs/*.md` solo debe dar líneas de la bitácora o de «Descartado».
- [ ] **Paso 7:** commit `[#<n>] Rehacer el proyecto con análisis automático sin platillos` y PR.

### Tarea 2: Geometría y vídeo sintético

**Archivos:** crear `src/relevos/geometria.py`, `tests/sintetico.py`, `tests/test_geometria.py`.

**Convenio.** El origen del mundo es el suelo bajo la cámara, con `z` hacia arriba y `+y` hacia el
punto más cercano de la línea de referencia, que pasa por `(0, distancia)` con tangente `+x`. `u` es la
longitud de arco sobre esa línea y `v` la separación lateral, positiva al alejarse de la cámara. Las
demás líneas están en `v = k · 1,22`. Así no hace falta estimar un rumbo aparte.

**Interfaces (produce):**

```python
ANCHO_CALLE = 1.22


@dataclass(frozen=True)
class FormaPista:
    distancia: float  # m, de la cámara a la línea de referencia
    curvatura: float  # 1/m con signo; positiva si el centro está al otro lado de la línea
    transicion: float | None  # u donde se juntan curva y recta; None si todo es igual
    recta_despues: bool = True  # la recta está en u > transicion

    def a_mundo(self, uv: np.ndarray) -> np.ndarray: ...  # (N,2) -> (N,2)
    def a_pista(self, xy: np.ndarray) -> np.ndarray: ...  # inversa
    def longitud(self, u0: float, u1: float, v: float) -> float: ...  # arco medido a separación v


@dataclass(frozen=True)
class Camara:
    altura: float
    rotacion: np.ndarray  # (3,3), mundo -> cámara (x derecha, y abajo, z al frente)
    focal: float  # px
    centro: tuple[float, float]

    def proyectar(self, xyz: np.ndarray) -> np.ndarray: ...  # (N,3) -> (N,2); NaN si queda detrás
    def al_suelo(self, px: np.ndarray) -> np.ndarray: ...  # (N,2) -> (N,2); NaN sobre el horizonte
```

`tests/sintetico.py` produce:

```python
@dataclass
class Escena:
    ruta: Path
    forma: FormaPista
    camaras: list[Camara]
    u_inicio: float
    u_fin: float
    calle: int


def crear_escena(
    ruta,
    *,
    curvatura=1 / 40,
    transicion=None,
    color_pista=(150, 110, 70),
    giro_grados=70,
    fps=60,
    segundos=2.0,
    tamano=(1280, 720),
    atletas=False,
    desplazamiento=0.0,
    lineas=True,
) -> Escena: ...
```

Dibuja la pista con 6 calles y marcas amarillas de zona separadas 30 m en cada calle, un fondo con
textura a más de 40 m y ruido de imagen. `atletas=True` añade dos rectángulos de 1,8 m que corren.
`desplazamiento` son los metros que se mueve la cámara de lado.

- [ ] **Paso 1:** escribir los tests.

```python
@pytest.mark.parametrize(
    "forma",
    [
        FormaPista(12, 0.0, None),
        FormaPista(12, 1 / 40, None),
        FormaPista(12, -1 / 40, None),
        FormaPista(12, 1 / 40, 5.0),
        FormaPista(12, 1 / 40, -5.0, recta_despues=False),
    ],
)
def test_ida_y_vuelta_pista(forma):
    uv = np.array([[-20, 0], [0, 1.22], [4.9, 2.44], [5.1, 2.44], [18, 6.1]], float)
    assert np.allclose(forma.a_pista(forma.a_mundo(uv)), uv, atol=1e-6)


def test_longitud_en_curva_depende_de_la_calle():
    forma = FormaPista(12, 1 / 40, None)  # centro al otro lado: v positivo acorta el radio
    assert forma.longitud(0, 30, 0) == pytest.approx(30)
    assert forma.longitud(0, 30, 4) == pytest.approx(27)


def test_ida_y_vuelta_camara():  # cámara a 1,6 m, inclinada 5° hacia abajo, focal 1000
    assert np.allclose(cam.al_suelo(cam.proyectar(suelo_xyz)), suelo_xyz[:, :2], atol=1e-6)


def test_sobre_el_horizonte_es_nan(): ...  # assert np.isnan(cam.al_suelo(px_del_cielo)).all()


def test_escena_se_lee_con_info_video(tmp_path):
    assert info_video(crear_escena(tmp_path / "e.mp4").ruta).fotogramas == 120
```

- [ ] **Paso 2:** `pytest tests/test_geometria.py -q`. Debe fallar por no existir `relevos.geometria`.
- [ ] **Paso 3:** implementar `geometria.py` y `sintetico.py`. En `a_pista`, resolver por separado el
  tramo curvo y el recto y quedarse con el que cumple su lado de `transicion`.
- [ ] **Paso 4:** repetir el comando. Todo en verde; `ruff check . && ruff format --check .` limpio.
- [ ] **Paso 5:** commit `[#<n>] Añadir la geometría de la pista y las escenas sintéticas`.

### Tarea 3: Giro de la cámara

**Archivos:** crear `src/relevos/camara.py`, `tests/test_camara.py`.

**Interfaces:** consume `InfoVideo` y `crear_escena`. Produce:

```python
class ErrorCamara(Exception): ...


@dataclass
class GiroCamara:
    rotaciones: np.ndarray  # (N,3,3), de la cámara en el fotograma 0 a la del fotograma i
    focales: np.ndarray  # (N,), px a resolución nativa
    residuos: np.ndarray  # (N,), mediana en px a 1280 de ancho
    fiable: np.ndarray  # (N,), bool


def estimar_giro(
    info: InfoVideo, mascaras: Callable[[int], np.ndarray] | None = None
) -> GiroCamara: ...
```

`mascaras` devuelve, para un fotograma, los píxeles que hay que ignorar. La usará el plan 2.

**Algoritmo.** SIFT a 1280 px de ancho en fotogramas clave cada 1/15 s, medidos con `timestamps`.
Emparejar cada clave con las 1, 2 y 5 siguientes (razón 0,75) y filtrar con MAGSAC a 2 px. Después,
un ajuste global con `least_squares` (pérdida `soft_l1`) de una rotación por clave y su focal, con las
focales atraídas a un valor común. Las rotaciones intermedias se interpolan con `Slerp` según
`timestamps`. Un fotograma no es fiable con menos de 80 parejas válidas o residuo mayor de 2 px. Si más
de la mitad no lo son, `ErrorCamara`.

- [ ] **Paso 1:** escribir los tests. `error_angular` compara con las rotaciones reales de la escena.

```python
def test_recupera_giro_y_focal(tmp_path):
    esc = crear_escena(tmp_path / "e.mp4"); g = estimar_giro(info_video(esc.ruta))
    assert error_angular(g, esc).max() < 0.15              # grados, en un giro de 70
    assert np.allclose(g.focales, esc.camaras[0].focal, rtol=0.02)
    assert g.fiable.all()

def test_los_atletas_no_arrastran_el_giro(tmp_path):       # atletas=True
    assert error_angular(g, esc).max() < 0.2

def test_camara_que_se_desplaza_no_es_fiable(tmp_path):    # desplazamiento=6.0
    # vale lanzar ErrorCamara o marcar como no fiable al menos el 30 % de los fotogramas

def test_sin_textura_da_error(tmp_path):                   # vídeo gris liso
    with pytest.raises(ErrorCamara): ...

def test_usa_las_marcas_de_tiempo(tmp_path):
    # con timestamps en los que el segundo tramo dura el doble, los claves siguen a 1/15 s reales
```

- [ ] **Paso 2:** `pytest tests/test_camara.py -q`. Falla por no existir `relevos.camara`.
- [ ] **Paso 3:** implementar.
- [ ] **Paso 4:** repetir el comando: todo en verde.
- [ ] **Paso 5:** ejecutar `estimar_giro` en los dos vídeos de `data/` y anotar en la PR el residuo
  mediano, el máximo y el porcentaje fiable, sin imágenes. Si menos del 90 % es fiable, corregirlo
  antes de seguir.
- [ ] **Paso 6:** commit `[#<n>] Calcular el giro de la cámara con el fondo` y PR (Tareas 2 y 3).

### Tarea 4: Puntos de las líneas

**Archivos:** crear `src/relevos/lineas.py`, `tests/test_lineas.py`.

**Interfaces (produce):**

```python
@dataclass
class PuntosLinea:
    px: np.ndarray  # (N,2) a resolución nativa, centro de la línea
    direccion: np.ndarray  # (N,2) unitario, a lo largo de la línea


def detectar_puntos(imagen: np.ndarray, ignorar: np.ndarray | None = None) -> PuntosLinea: ...
```

**Algoritmo.** Buscar crestas claras de 2 a 25 px de ancho: más claras que los dos lados, y con los dos
lados de color parecido entre sí (distancia Lab menor de 15). Esa segunda condición descarta el
bordillo, el césped y los bordes de los carteles sin fijar el color de la pista. La dirección sale del
tensor de estructura. Quedarse con un punto cada 8 px y un máximo de 1500 por imagen.

- [ ] **Paso 1:** escribir los tests.

```python
@pytest.mark.parametrize("color", [(150, 110, 70), (50, 60, 170), (90, 90, 90)])  # azul, roja, gris
def test_encuentra_las_lineas_en_cualquier_pista(tmp_path, color):
    # distancia de cada punto detectado bajo el horizonte a la línea proyectada más cercana
    assert np.median(dist) < 1.0 and np.mean(dist < 3) > 0.8


def test_direccion_sigue_la_linea(tmp_path): ...  # error angular mediano < 3 grados
def test_ignora_la_mascara(tmp_path): ...  # ningún punto dentro de `ignorar`
def test_borde_entre_dos_colores_no_es_linea(): ...  # mitad verde, mitad azul: 0 puntos
```

- [ ] **Paso 2:** `pytest tests/test_lineas.py -q`. Falla por no existir `relevos.lineas`.
- [ ] **Paso 3:** implementar.
- [ ] **Paso 4:** repetir el comando: todo en verde.
- [ ] **Paso 5:** dibujar los puntos sobre 6 fotogramas de cada vídeo real en `data/depuracion/` y
  mirarlos: tienen que cubrir al menos 3 líneas de calle en los fotogramas del pase.
- [ ] **Paso 6:** commit `[#<n>] Detectar los puntos de las líneas de la pista`.

### Tarea 5: Ajuste de la pista

**Archivos:** crear `src/relevos/pista.py`, `tests/test_pista.py`.

**Interfaces:** consume `GiroCamara`, `PuntosLinea`, `FormaPista` y `Camara`. Produce:

```python
class ErrorPista(Exception): ...


@dataclass
class PistaMedida:
    forma: FormaPista
    camaras: list[Camara]  # una por fotograma
    fiable: np.ndarray  # (N,), heredado de GiroCamara
    residuo_m: float  # mediana de |v - línea más cercana| en fotogramas no usados

    def a_pista(self, fotograma: int, px: np.ndarray) -> np.ndarray: ...  # (N,2) px -> (u, v)


def ajustar_pista(
    giro: GiroCamara, puntos: dict[int, PuntosLinea], tamano: tuple[int, int]
) -> PistaMedida: ...
```

**Algoritmo**, en tres pasos porque la escala y la orientación no se pueden buscar a la vez:

1. **Orientación y forma sin escala.** Con altura 1, proyectar los puntos al suelo y minimizar el
   ángulo entre su dirección y la tangente de la pista. Incógnitas: inclinación, alabeo y rumbo de la
   cámara 0, distancia y curvatura. Partir de una malla: inclinación de -20° a 10° cada 5°, rumbo cada
   20°, y curvatura 0 y ±1/40 (reescalada con la altura).
2. **Altura.** Recorrer de 1,0 a 8,0 m cada 2 cm y elegir la que mejor deja los `v` en múltiplos de
   1,22 m. Conservar las 3 mejores, porque la mitad o el doble también encajan en parte.
3. **Ajuste completo** de todas las incógnitas desde esas candidatas, con la distancia a la línea más
   cercana y pérdida `soft_l1` de 5 cm. Probar recta, arco y arco con transición en los dos sentidos.
   Elegir por BIC, así la forma compleja solo gana si aporta.

Uno de cada cinco fotogramas se reserva para `residuo_m`. Se lanza `ErrorPista` si hay menos de 3
líneas de calle, si el residuo supera 0,15 m o si el radio cae fuera de 25-60 m en una curva.

- [ ] **Paso 1:** escribir los tests, con puntos proyectados directamente (0,7 px de ruido y un 20 % de
  puntos falsos) para que sean rápidos.

```python
@pytest.mark.parametrize(
    "curvatura,transicion", [(0, None), (1 / 40, None), (-1 / 40, None), (1 / 40, 4.0)]
)
def test_mide_distancias_a_lo_largo(curvatura, transicion):
    # dos puntos del suelo separados 30 m por la calle 3, vistos en fotogramas distintos
    assert abs(separacion_medida - 30) < 0.15
    assert pista.residuo_m < 0.05


def test_elige_la_forma_con_transicion(): ...  # forma.transicion == pytest.approx(4.0, abs=2.0)
def test_altura_no_se_confunde_con_el_doble(): ...  # altura real 1.6; medida abs=0.1
def test_pocas_lineas_da_error():  # solo una línea visible
    with pytest.raises(ErrorPista, match="líneas"):
        ...


def test_todo_el_recorrido_desde_un_video(tmp_path): ...  # escena completa: separación a 0.3 m
```

- [ ] **Paso 2:** `pytest tests/test_pista.py -q`. Falla por no existir `relevos.pista`.
- [ ] **Paso 3:** implementar.
- [ ] **Paso 4:** repetir el comando: todo en verde.
- [ ] **Paso 5:** commit `[#<n>] Ajustar la pista a las líneas de calle`.

### Tarea 6: Ortofoto y zona

**Archivos:** crear `src/relevos/zona.py`, `tests/test_zona.py`.

**Interfaces:** consume `PistaMedida`. Produce:

```python
@dataclass
class Ortofoto:
    imagen: np.ndarray  # vista cenital, 2 cm por píxel; columnas = u, filas = v
    vista: np.ndarray  # bool, píxeles con datos
    u0: float
    v0: float


@dataclass
class Zona:
    calle: int  # la calle k va de v = k·1,22 a (k+1)·1,22
    u_a: float
    u_b: float  # u_a < u_b; el sentido de carrera lo decide el plan 2
    separacion: float  # medida a 0,20 m de la línea interior de la calle


def crear_ortofoto(info: InfoVideo, pista: PistaMedida) -> Ortofoto: ...
def buscar_zonas(orto: Ortofoto, pista: PistaMedida) -> list[Zona]: ...
```

La ortofoto usa la mediana de varios fotogramas, con lo que desaparecen los atletas. La línea interior
de una calle es la más cercana al centro de la curva; en recta pura se usa la más cercana a la cámara,
porque ahí la longitud no cambia.

`buscar_zonas` localiza en cada calle marcas transversales por color y contraste y devuelve las parejas
separadas entre **28,5 y 31,5 m**. El margen es ancho a propósito: con ±0,3 m, el control de la Tarea 7
se cumpliría siempre. Si en una calle hay varias parejas, solo se devuelven las de marcas del mismo
color y forma; si aún hay varias, se devuelven todas y quien llama las trata como ambiguas.

- [ ] **Paso 1:** escribir los tests.

```python
def test_encuentra_la_zona_de_cada_calle(tmp_path):
    assert all(abs(z.separacion - 30) < 0.3 for z in zonas) and len({z.calle for z in zonas}) >= 3


def test_los_atletas_no_salen_en_la_ortofoto(
    tmp_path,
): ...  # diferencia media con y sin atletas < 5
def test_sin_marcas_devuelve_lista_vacia(tmp_path): ...  # lineas=True y sin marcas de zona
def test_pareja_de_colores_distintos_no_es_zona(): ...  # marca amarilla y azul a 30 m: []
```

Para el tercer test, añadir a `crear_escena` el parámetro `zonas: bool = True`.

- [ ] **Paso 2:** `pytest tests/test_zona.py -q`. Falla por no existir `relevos.zona`.
- [ ] **Paso 3:** implementar.
- [ ] **Paso 4:** repetir el comando: todo en verde.
- [ ] **Paso 5:** commit `[#<n>] Localizar la zona de entrega en una vista cenital`.

### Tarea 7: `relevos pista` y control de precisión

**Archivos:** modificar `src/relevos/cli.py`; crear `tests/test_cli_pista.py`, `tests/test_reales.py`;
actualizar `docs/decisiones.md`.

**Interfaces:** `comando_pista(args) -> int`, con `relevos pista VIDEO [--json]`. Imprime la forma de la
pista, el residuo, las zonas y los avisos. Guarda junto al vídeo `<nombre>.pista.png` (ortofoto con
calles y zonas) y `<nombre>.pista.mp4` (vídeo con las líneas dibujadas encima). Claves del JSON:
`forma`, `altura_m`, `residuo_m`, `fiable_pct`, `zonas`, `avisos`.

- [ ] **Paso 1:** escribir los tests de la CLI.

```python
def test_pista_json(tmp_path, capsys):
    assert main(["pista", str(esc.ruta), "--json"]) == 0
    assert set(json.loads(capsys.readouterr().out)) == {
        "forma",
        "altura_m",
        "residuo_m",
        "fiable_pct",
        "zonas",
        "avisos",
    }
    assert (tmp_path / "e.pista.png").is_file() and (tmp_path / "e.pista.mp4").is_file()


def test_pista_sin_lineas_devuelve_1(tmp_path, capsys):  # lineas=False
    assert main(["pista", str(esc.ruta)]) == 1
    assert capsys.readouterr().err.startswith("Error:")
```

- [ ] **Paso 2:** `pytest tests/test_cli_pista.py -q`. Falla: no existe el subcomando.
- [ ] **Paso 3:** implementar y repetir hasta que esté en verde.
- [ ] **Paso 4:** anotar a mano, en `data/referencias/<nombre>.json`, el píxel y el fotograma de cada
  límite de zona visible y de otras 5 marcas del suelo, cada una en dos fotogramas separados al menos
  0,5 s. Formato: `{"marcas": [{"id": "zona_c3_a", "vistas": [{"fotograma": 310, "px": [812, 455]}]}]}`.
  Anotar sin mirar la salida del programa.
- [ ] **Paso 5:** escribir `tests/test_reales.py`, que recorre `data/referencias/*.json` y se omite si no
  hay ninguno. Comprueba que las dos vistas de cada marca caen a menos de 0,3 m y que los límites de
  zona anotados de cada calle están a 30 ± 0,3 m.
- [ ] **Paso 6:** ejecutar `relevos pista` en los dos vídeos, mirar los `.pista.mp4` enteros y ejecutar
  `pytest tests/test_reales.py -v`.
- [ ] **Paso 7: control.** Enseñar al usuario una tabla con el error de cada vídeo y las dos ortofotos.
  - **Cumple en los dos vídeos:** registrar la precisión en `docs/decisiones.md`, hacer el commit
    `[#<n>] Añadir relevos pista y medir su precisión`, abrir la PR y escribir el plan 2.
  - **No cumple:** parar. Explicar cuánto falla y la causa, y decidir con el usuario. No subir el umbral
    para que pase.

Si las marcas amarillas resultan no ser los límites de la zona de 4x100, los 30 m no saldrán aunque la
pista esté bien medida. Antes de dar el control por fallido, comprobarlo con las vistas repetidas de
cada marca y con el usuario.
