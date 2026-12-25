# Pista conocida: plan de implementación

> **Para agentes:** SUB-SKILL OBLIGATORIA: usar superpowers:executing-plans (o
> superpowers:subagent-driven-development si el usuario la elige) para seguir este plan tarea a
> tarea. Los pasos llevan casillas (`- [ ]`).

**Objetivo:** que `relevos pista` mida la zona con el plano de una pista conocida cuando encaja con el vídeo,
y con el método actual cuando no.

**Arquitectura:** `conocidas.py` lee los planos y calcula dónde está cada marca. `encaje.py` busca desde dónde
se graba con la forma fija, y `hipotesis.py` decide la posta y el número de calle y pasa el control.
`medida.py` prueba primero los planos y después el método actual, que sigue en `pista.py` y `zona.py`.

**Tecnología:** Python >= 3.10, OpenCV, NumPy, SciPy, pytest. Sin dependencias nuevas.

**Spec:** [2026-12-24-pista-conocida-design.md](../specs/2026-12-24-pista-conocida-design.md)

**Prototipo:** `data/prototipo_plano/` (solo en local) tiene los scripts de la prueba y sus resultados. Resuelven
lo mismo que las tareas 3 a 6: sirven de guía para el algoritmo, no para copiarlos.

## Restricciones globales

- Una pista solo aparece en el repo con su alias. Los planos reales van en `data/pistas/`.
- Sin planos, los resultados son los de ahora.
- Solo se usan `InfoVideo.timestamps`, nunca `índice / fps`.
- Ancho de calle 1,22 m. La línea central está a 20 m del inicio y a 10 m del final.
- Una calle vale si sus marcas quedan a 0,3 m o menos (`ERROR_ADMISIBLE`).
- El plano se acepta con tres calles comprobadas o más, si cumple más de la mitad y casan más marcas de las que
  quedan sin casar.
- Como mucho, cuatro procesos a la vez.
- Código, docstrings y mensajes en español. Cargar `antislop` y `antislop-code` antes de escribir código.

## Foco de revisión

1. **Un vídeo grabado en otra pista** con planos en la carpeta: no da metros con el plano (Tarea 6).
2. **Un JSON mal escrito**: aviso con el nombre del archivo, y el vídeo se mide igual (Tareas 1 y 7).
3. **Una sola calle con marcas**: no se acepta el plano (Tarea 6).
4. **Un vídeo 4K**: los umbrales en píxeles están pensados para 1280 de ancho y se escalan (Tarea 3).
5. **Ruta con acentos o vídeo en una subcarpeta** (`data/ATL1-ATL2/`): se encuentra la carpeta `pistas/` de más
   arriba (Tarea 1).

## Archivos

| Archivo | Responsabilidad |
|---|---|
| `src/relevos/conocidas.py` (nuevo) | Planos: leerlos, forma de la pista y sitio de cada marca |
| `src/relevos/encaje.py` (nuevo) | Cámara de cada fotograma con la forma fija |
| `src/relevos/hipotesis.py` (nuevo) | Posta, número de calle, posición y control |
| `src/relevos/medida.py` (nuevo) | `medir_video`: primero los planos y después el método actual |
| `src/relevos/geometria.py` | `Camara` admite distorsión |
| `src/relevos/pista.py` | Función pública `semillas` |
| `src/relevos/zona.py` | `preparar` y `medir_sin_plano`, sacadas de `medir_video` |
| `src/relevos/cli.py` | Campos nuevos de la salida |
| `tests/sintetico_plano.py` (nuevo) | Tomas sintéticas de un plano, sin pasar por un vídeo |

## Antes de empezar

- [x] Las PR 62, 64 y 66 están integradas en `main`.
- [x] Issues creadas, una por PR: #67 (tareas 1 y 2), #68 (3 a 5) y #69 (6 a 8). Cada una sale de `main` con la rama
  `feat/<n>-<slug>` y, si la anterior no está integrada, se apila con `gh stack`. La PR de la #67 lleva también el
  diseño, este plan y los cambios de `docs/decisiones.md`.

---

### Tarea 1: Planos y sitio de las marcas

**Archivos:** crear `src/relevos/conocidas.py` y `tests/test_conocidas.py`.

**Produce:**

```python
class ErrorPlano(Exception): ...

@dataclass(frozen=True)
class PistaConocida:
    alias: str
    radio: float              # del borde interior
    recta: float
    calles: int = 8
    ancho_calle: float = ANCHO_CALLE
    meta: float = 0.0         # metros del comienzo de la primera curva a la meta
    colores: tuple[str, str, str] | None = None   # inicio, centro y fin

    @property
    def vuelta(self) -> float                      # por el borde interior
    def a_calles(self, xy) -> tuple[np.ndarray, np.ndarray]     # (s, v)
    def a_mundo(self, s, v) -> np.ndarray
    def marca(self, calle: int, posta: int, limite: int) -> float      # s; calle y posta desde 1, limite 0, 1 o 2
    def forma_desde(self, s: float, lado: int, distancia: float = 5.0) -> FormaPista

def leer_plano(ruta: Path) -> PistaConocida
def buscar_planos(video: Path) -> tuple[list[PistaConocida], list[str]]        # planos y avisos
```

`s` va por el borde interior en sentido antihorario, con 0 al comenzar la primera curva y módulo `vuelta`; `v`
crece hacia fuera desde ese borde. El origen del mundo es el centro de la pista. `lado` es 1 si se graba desde
fuera y -1 desde dentro. `forma_desde` devuelve la forma tal como la usa el resto del código: `u = 0` en el punto
más cercano a la cámara y `v` alejándose de ella, con la línea de referencia en el borde exterior o interior,
según el lado. Lleva los tramos que hay a 100 m a cada lado.

- [x] **Paso 1: tests.** Con `PLANO = PistaConocida("PRUEBA", 36.5, 84.39)`:

```python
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


def test_ida_y_vuelta_entre_mundo_y_calles():
    s, v = np.meshgrid(np.arange(0, PLANO.vuelta, 7.3), [-3.0, 0.0, 5.0, 12.0])
    s2, v2 = PLANO.a_calles(PLANO.a_mundo(s, v))
    assert v2 == pytest.approx(v)
    assert np.mod(s2 - s + 1, PLANO.vuelta) == pytest.approx(1)


@pytest.mark.parametrize("lado", [1, -1])
@pytest.mark.parametrize("s", [30.0, 110.0, 150.0, 310.0])
def test_la_forma_es_la_del_plano_vista_desde_la_camara(s, lado):
    forma = PLANO.forma_desde(s, lado)
    u, v = (x.ravel() for x in np.meshgrid(np.linspace(-60, 60, 25), [0.0, 4.88, 9.76]))
    # La línea de referencia es el borde de la calle 8 desde fuera y el de la 1 desde dentro.
    borde = 8 * ANCHO_CALLE if lado > 0 else 0.0
    local = forma.a_mundo(np.column_stack([u, v]))
    _, medido = PLANO.a_calles(al_plano(local, s, lado, PLANO, forma.distancia))
    assert medido == pytest.approx(borde - lado * v, abs=1e-6)
    assert forma.a_mundo(np.array([0.0, 0.0])) == pytest.approx([0.0, forma.distancia])
```

  `al_plano`, en el propio test, pasa del mundo de la cámara (x a la derecha, y hacia la pista) al del plano: la
  cámara está en `PLANO.a_mundo(s, borde + lado * distancia)` y mira hacia dentro si `lado` es 1 y hacia fuera si
  es -1.

  Además: `test_lee_un_plano` (el JSON del §5.1 de la spec, con acentos en la ruta),
  `test_un_plano_mal_escrito_se_avisa_y_no_impide_leer_los_demas` (JSON roto, falta `radio`, `radio` negativo y
  `calles` 0: un aviso que contiene el nombre del archivo), `test_busca_la_carpeta_mas_cercana` (vídeo en
  `data/ATL1-ATL2/v.mp4` y planos en `data/pistas/`) y `test_sin_carpeta_no_hay_planos` (`([], [])`).

- [x] **Paso 2:** `pytest tests/test_conocidas.py -q`. Falla: no existe `relevos.conocidas`.
- [x] **Paso 3: implementar.** La calle 1 se mide a 30 cm del borde y las demás a 20 cm de su línea interior.
  Posición por la calle: `meta + vuelta_de_la_calle - (400 - 100 * posta) + (-20, 0, 10)[limite]`, con `meta` pasada antes a metros de
  esa calle. En curva,
  esos metros pasan a `s` multiplicando por `radio / radio_de_la_calle`; en recta, tal cual. `v` es la distancia
  al segmento que une los centros de las curvas menos el radio.
- [x] **Paso 4:** el mismo `pytest`, en verde, y `ruff check .`.
- [x] **Paso 5: commit** `[#67] Leer los planos de las pistas conocidas`.

### Tarea 2: Cámara con distorsión

**Archivos:** modificar `src/relevos/geometria.py` (`Camara`) y `tests/test_geometria.py`.

**Produce:** `Camara.distorsion: float = 0.0`, último campo. Un punto de la imagen a `r` del centro, en unidades
de focal, se ve en la dirección `r * (1 + distorsion * r**2)`.

- [x] **Paso 1: tests.**

```python
@pytest.mark.parametrize("k", [-0.1, -0.035, 0.0, 0.05])
def test_la_distorsion_se_deshace(k):
    camara = Camara(1.6, rotacion_mirando(0.3, -0.1, 0.02), 1100.0, (640.0, 360.0), (0.2, 0.1), k)
    px = np.array([[640.0, 700.0], [20.0, 600.0], [1260.0, 500.0]])
    suelo = camara.al_suelo(px)
    assert camara.proyectar(np.column_stack([suelo, np.zeros(3)])) == pytest.approx(px, abs=0.01)


def test_la_distorsion_no_depende_de_la_escala():
    camara = Camara(
        1.6, rotacion_mirando(0.3, -0.1, 0.02), 1100.0, (640.0, 360.0), distorsion=-0.04
    )
    punto = np.array([[1.0, 9.0, 0.0]])
    esperado = (camara.proyectar(punto) + 0.5) / 2 - 0.5
    assert camara.a_escala(0.5).proyectar(punto) == pytest.approx(esperado)


def test_lo_que_cae_muy_fuera_de_la_imagen_no_se_proyecta():
    # Con distorsión negativa, un rayo muy abierto volvería a entrar en la imagen.
    camara = Camara(1.6, rotacion_mirando(0.0, 0.0, 0.0), 1100.0, (640.0, 360.0), distorsion=-0.04)
    assert np.isnan(camara.proyectar(np.array([[30.0, 1.0, 0.0]]))).all()
```

- [x] **Paso 2:** `pytest tests/test_geometria.py -q`. Falla: `Camara` no admite el sexto argumento.
- [x] **Paso 3: implementar.** `proyectar` invierte la fórmula con ocho vueltas de Newton y da NaN si el rayo
  pasa de 1,5 focales del centro, o de donde la fórmula deja de tener inversa, **solo cuando hay distorsión**; con 0, el resultado es idéntico al actual.
- [x] **Paso 4:** `pytest -n 4 -m "not lento"`, todo en verde.
- [x] **Paso 5: commit** `[#67] Admitir la distorsión de la lente en la cámara`.

### Tarea 3: Ajuste de la cámara con la forma fija

**Archivos:** crear `src/relevos/encaje.py`, `tests/sintetico_plano.py` y `tests/test_encaje.py`.

**Usa:** `PistaConocida`, `Camara.distorsion`, `GiroCamara`, `PuntosLinea`, `Fotos`.

**Produce:**

```python
@dataclass
class Datos:
    fotogramas: np.ndarray
    rotaciones: np.ndarray        # las de GiroCamara en esos fotogramas
    focal: float
    tamano: tuple[int, int]
    lineas: _Lineas               # píxel, dirección y número de fotograma de cada punto
    suelo: np.ndarray             # n x 6: x, y en uno, x, y en otro y los números de los dos fotogramas
    fondo: np.ndarray             # igual

@dataclass
class Encaje:
    plano: PistaConocida
    lado: int
    s: float
    v: float
    altura: float
    focal: float
    distorsion: float
    brazo: float
    peralte: float
    rotaciones: np.ndarray        # mundo local -> cámara, una por fotograma
    movimientos: np.ndarray       # metros que se ha movido quien graba, (n, 2)
    acierto: float                # parte de los puntos que caen en una línea del plano, de 0 a 1

def emparejar(fotos: Fotos, fotogramas, saltos=(1, 2, 4)) -> np.ndarray
def reunir(giro, puntos, parejas, tamano, inicial: np.ndarray) -> Datos
def ajustar(encaje: Encaje, datos: Datos, usados: range, topes, final: bool = False) -> Encaje
```

`tests/sintetico_plano.py`: `toma_plano(plano, s, v, *, giro=100, n=30, altura=1.65, distorsion=0.0, brazo=0.3,
camina=0.0, torcido=0.0, semilla=3) -> Toma`, con `giro`, `puntos`, `parejas`, `camaras` y `tamano` como los
daría un vídeo de 1280x720 con focal 1150. `giro` lleva el error `torcido` en grados y `camina` son metros de
desplazamiento. Las parejas del suelo salen de puntos al azar entre 2 y 12 m, y las del fondo, a 80 m. Ruido de
0,4 px en todo.

- [x] **Paso 1: tests**, marcados `lento`. Se parte del encaje verdadero con `s` corrida 0,3 m, `v` corrida 0,2 m,
  altura 1,5 m y distorsión 0:

```python
CASOS = [(100.0, -2.5), (100.0, 12.8), (113.0, -2.0), (160.0, -3.0), (200.0, 14.0)]     # s, v

@pytest.mark.parametrize(("s", "v"), CASOS)
def test_recupera_la_camara(s, v):
    toma = toma_plano(PLANO, s, v, distorsion=-0.035, camina=0.3, torcido=1.0)
    encaje = ajustar_desde_cerca(toma, s, v)
    assert encaje.altura == pytest.approx(1.65, abs=0.03)
    assert encaje.v == pytest.approx(v, abs=0.05)
    assert encaje.distorsion == pytest.approx(-0.035, abs=0.01)
    assert error_a_lo_largo(encaje, toma) < 0.1

def test_4k_da_lo_mismo():
    # La misma toma con píxeles, focal y tamaño por 3.
```

  `error_a_lo_largo` proyecta 12 puntos del plano a menos de 15 m, los devuelve al suelo con el encaje, resta la
  mediana en `s` (la posición la fijan las marcas) y da el máximo.

- [x] **Paso 2:** `pytest tests/test_encaje.py -q`. Falla: no existe `relevos.encaje`.
- [x] **Paso 3: implementar.** `least_squares` con `jac_sparsity`, y siete incógnitas comunes más cinco por
  fotograma (tres giros y dos desplazamientos). Residuos, todos por `e / sqrt(1 + e²)`:

| Término | Error esperado | Peso |
|---|---|---|
| Línea del plano más cercana, fijada antes de cada vuelta | `hypot(0,7 px en metros, 0,025 m) * 1,5` | 1 |
| Un punto del suelo en dos fotogramas | `2 * (0,03 + 0,0012 r²)` m | 1 |
| Un punto del fondo en dos fotogramas | 2 px | 0,6 |

  Previos: cambio de giro entre fotogramas seguidos 0,5°, 0,5° y 1° (peso 0,3); cambio de posición 0,05 m; posición
  0,3 m; brazo 0,4 ± 0,2 m; peralte 0,007 ± 0,003; altura 1,6 ± 0,4 m; `v` ± 1 m; `s` ± 3 m. Con `final=True`:
  distorsión -0,04 ± 0,02 y focal 1,05 ± 0,06 veces la de `giro`; si no, distorsión ± 0,2 y focal ± 25 %.
  Un punto cuenta como línea si mira al suelo, está a menos de 25 m, su dirección es la de la calle, las líneas se
  separan más de 7 px y cae a menos del tope. `reunir` reparte las parejas con la orientación inicial: suelo por
  debajo de -0,12 y fondo por encima de 0 en la componente vertical del rayo, cada grupo filtrado con
  `cv2.findHomography` (`USAC_MAGSAC`) y 22 parejas como mucho por cada dos fotogramas. Todos los píxeles se
  pasan a 1280 de ancho al entrar.
- [x] **Paso 4:** los tests, en verde. Anotar cuánto tardan.
- [x] **Paso 5: commit** `[#68] Ajustar la cámara con la forma de la pista fija`.

**Cambios al hacerla:** antes del primer tope se tantea la altura con la que las líneas quedan a múltiplos del
ancho de calle, porque con un 9 % de error las lejanas caían en la de al lado. El test compara la `v` del móvil,
no la de quien graba: el brazo y un paso hacia la pista se ven igual.

### Tarea 4: Punto de partida sin ayuda

**Archivos:** modificar `encaje.py`, `pista.py` y `tests/test_encaje.py`.

**Produce:** `pista.semillas(giro, puntos, tamano) -> list[tuple[float, np.ndarray, tuple[float, float]]]`, que
envuelve lo que hoy hacen `_repartir`, `_juntar` y `_semillas`, y
`encaje.encajar(plano, giro, puntos, parejas, tamano, procesos=1) -> list[Encaje]`, de mejor a peor acierto y sin
repetidos. Lista vacía si no hay ninguna semilla.

- [x] **Paso 1: tests**, `lento`:

```python
@pytest.mark.parametrize(("s", "v"), CASOS)
def test_encuentra_la_camara_sin_ayuda(s, v):
    toma = toma_plano(PLANO, s, v, distorsion=-0.035, camina=0.3, torcido=1.0)
    encaje = encajar(PLANO, toma.giro, toma.puntos, toma.parejas, toma.tamano)[0]
    assert encaje.lado == (1 if v > 0 else -1)
    assert encaje.altura == pytest.approx(1.65, abs=0.05)
    assert error_a_lo_largo(encaje, toma) < 0.15

def test_sin_lineas_no_hay_encaje():
    # Puntos al azar: lista vacía, sin excepción.
```

  `v` puede salir corrida un número entero de calles: eso lo resuelve la Tarea 5.

- [x] **Paso 2:** fallan por falta de `encajar`.
- [x] **Paso 3: implementar.**
  1. Por cada semilla, su altura y, si pasa de 2,4 m, también la mitad.
  2. Lado según el signo de la curvatura; los dos si el radio pasa de 90 m.
  3. `s` de partida: 20, 57 y 93 en curva; 57, 118, 137, 156, 175 y 194 si puede ser recta. Con otras medidas,
     en proporción a la curva y la recta. Media vuelta basta por simetría.
  4. Ajuste corto del sector de la semilla. Pasan los diez mejores, dos como mucho por semilla, lado y tipo.
  5. Crecer de tres en tres fotogramas por cada lado (tope 0,35 m). Un fotograma nuevo hereda la corrección de su
     vecino. Al final, todo junto con topes 0,35, 0,2 y 0,12 y `final=True`.
- [x] **Paso 4:** en verde.
- [x] **Paso 5: commit** `[#68] Encontrar desde dónde se graba con el plano`.

**Cambios al hacerla:** `encajar` corre la cuenta de calles hasta la que mejor explica las líneas, con
`lineas_vistas`, que por eso está en `encaje.py`. Con tres calles de más, las distancias fallaban cerca de 1 m. En
plena recta, dentro y fuera de la pista dan el mismo acierto: el lado lo deciden las marcas en la tarea 6.

### Tarea 5: Color de las marcas e hipótesis

**Archivos:** crear `src/relevos/hipotesis.py` y `tests/test_hipotesis.py`.

**Usa:** `Encaje`, `zona.buscar_marcas`, `zona.crear_ortofoto`, `PistaConocida.marca`.

**Produce:**

```python
@dataclass(frozen=True)
class MarcaVista:
    calle: int          # número contado desde dentro, según la cuenta que se prueba
    s: float
    fuerza: float
    color: str | None   # "amarillo", "blanco" o None si no está claro

@dataclass
class Hipotesis:
    posta: int
    corre: int                                   # calles que se corre la cuenta del encaje
    desplazamiento: float                        # visto menos previsto, en s
    pares: list[tuple[MarcaVista, int]]          # marca y límite (0, 1 o 2)
    sueltas: list[MarcaVista]

def color_de_marca(orto: Ortofoto, marca: Marca) -> str | None
def lineas_vistas(encaje: Encaje, datos: Datos) -> tuple[int, int]
def casar(marcas, plano, posta, corre, tolerancia=0.35, alcance=None) -> Hipotesis
def ordenar_hipotesis(marcas, plano, lineas: tuple[int, int]) -> list[Hipotesis]
```

- [x] **Paso 1: tests**, rápidos, con marcas inventadas a partir de `PLANO.marca`:

```python
@pytest.mark.parametrize("posta", [1, 2, 3])
def test_reconoce_la_posta(posta):
    marcas = marcas_de(posta, calles=range(2, 7), corridas=0.8, ruido=0.05)
    mejor = ordenar_hipotesis(marcas, PLANO, (0, 8))[0]
    assert (mejor.posta, mejor.corre) == (posta, 0)
    assert mejor.desplazamiento == pytest.approx(0.8, abs=0.05)

def test_el_color_distingue_el_final_de_la_linea_central():
    # Posta 3, solo finales amarillos: sin color casarían con el centro.
    marcas = marcas_de(3, calles=range(1, 8), limites=[2])
    assert {n for _, n in ordenar_hipotesis(marcas, CON_COLORES, (0, 8))[0].pares} <= {0, 2}

def test_las_lineas_vistas_limitan_la_cuenta():
    # Con ocho calles y líneas de la -1 a la 6, solo caben las cuentas 1 y 2.
    assert {h.corre for h in ordenar_hipotesis(marcas_de(1), PLANO, (-1, 6))} <= {1, 2}

def test_una_marca_suelta_no_arrastra_a_las_demas():
    # Cinco marcas buenas y una fuerte a 1,5 m de su sitio: queda en `sueltas`.
```

  Para `color_de_marca`, una ortofoto pintada con `Ortofoto(...)`: raya amarilla, blanca y sombra sobre pista azul
  dan `"amarillo"`, `"blanco"` y `None`.

- [x] **Paso 2:** fallan por falta de módulo.
- [x] **Paso 3: implementar.** Color: diferencia de la `b` de Lab entre la raya (3 columnas) y los lados (de 6 a 14
  columnas); más de 5 es amarillo, y menos de 2 con fuerza mayor de 5, blanco. Peso de una marca:
  `clip(fuerza / 10, 0.3, 1)`. `casar` prueba como desplazamiento el de cada pareja posible y se queda con el que
  suma más peso; el definitivo es la mediana. Sin `colores` en el plano, no se mira el color. Se descartan las
  marcas de calles sin línea vista a los dos lados. Una línea cuenta como vista con el 7 % de los puntos de la que
  más tiene, y se admite un hueco de una.
- [x] **Paso 4:** en verde.
- [x] **Paso 5: commit** `[#68] Reconocer la posta y el número de calle con el plano`.

**Cambios al hacerla:** el color descuenta lo que subiría la `b` una raya blanca, porque sobre una pista azul el
blanco nítido salía amarillo. Hacen falta tres marcas casadas y cada sitio se queda con una sola.

### Tarea 6: Control y resultado

**Archivos:** modificar `hipotesis.py`, `zona.py` (`Medida`) y `tests/test_hipotesis.py`.

**Produce:**

```python
@dataclass
class Toma:                           # en zona.py
    info: InfoVideo
    giro: GiroCamara
    fotos: Fotos
    puntos: dict[int, PuntosLinea]
    tamano: tuple[int, int]

def preparar(info: InfoVideo) -> Toma                 # en zona.py: el principio del `medir_video` actual

@dataclass(frozen=True)
class PlanoUsado:                     # en zona.py
    alias: str
    posta: int
    numeros: dict[int, int] | None    # calle interna -> número de calle; None si no es seguro

Medida.plano: PlanoUsado | None = None

def errores_por_calle(hipotesis: Hipotesis, plano) -> dict[int, float]
def cumple(hipotesis: Hipotesis, errores: dict[int, float]) -> bool
def medir_con_plano(plano, toma: Toma, procesos=1) -> tuple[Medida | None, str]     # medida, o el motivo
```

- [x] **Paso 1: tests** del control, rápidos:

```python
def test_el_error_de_una_calle_no_la_tiene_en_cuenta():
    # Cuatro calles exactas y la 3 corrida 0,5 m: su error es 0,5 y el de las demás, 0.

@pytest.mark.parametrize(("buenas", "malas", "sueltas", "vale"), [
    (3, 0, 2, True), (2, 0, 0, False), (2, 2, 0, False), (3, 2, 1, True), (3, 0, 12, False),
])
def test_cuando_se_acepta_el_plano(buenas, malas, sueltas, vale): ...

def test_en_la_medida_con_plano_solo_faltan_las_calles_que_no_cumplen():
    # zonas_fiables: todas las calles del plano a la vista menos las de error > 0,3.
```

  Y con `toma_plano` y marcas pintadas, `lento`:
  `test_la_zona_queda_en_su_sitio` (las cinco `CASOS` y sus postas: inicio, centro y fin a menos de 0,15 m),
  `test_otra_pista_no_se_acepta` (toma de un plano con radio 30 y recta 104,8, medida con `PLANO`: `None` y un
  motivo) y `test_sin_borde_a_la_vista_no_se_da_el_numero` (líneas 2 a 6: `numeros is None`).

- [x] **Paso 2:** fallan.
- [x] **Paso 3: implementar.**
  - El error de una calle es lo que más se apartan sus marcas nítidas (fuerza mayor de 5) tras quitar el
    desplazamiento común de las **demás** calles.
  - `medir_con_plano`: `emparejar` y `encajar`; con los tres mejores encajes, ortofoto y `ordenar_hipotesis`; las
    cuatro mejores hipótesis distintas se refinan, hasta tres vueltas o un desplazamiento menor de 5 cm. Al
    cambiar la cuenta de calles, se parte del encaje ya ajustado y se mueve `v` un ancho de calle.
  - Gana la que suma más `peso + 20 * acierto`. `numeros` es `None` si otra cuenta de la misma posta se queda a
    menos de 0,5 de esa nota.
  - Para tener una `Camara` por fotograma, se interpolan la corrección de giro y el desplazamiento entre los del
    encaje. `PistaMedida` lleva `incognitas=np.zeros(0)`.
  - `Medida.zonas` son las del plano, no las vistas. Con plano, `sentido` es `lado`.
- [x] **Paso 4:** en verde, y `pytest -n 4 -m "not lento"`.
- [x] **Paso 5: commit** `[#69] Medir la zona con el plano y comprobarla`.

**Cambios al hacerla:** los tests usan 16 fotogramas, no 30, porque tardaban 8 minutos. Una solución casi empatada
que ponga la zona en otro sitio anula la medida. No se usa el plano si las calles no miden 1,22 m.

### Tarea 7: `medir_video` prueba primero los planos

**Archivos:** crear `src/relevos/medida.py` y `tests/test_medida.py`; modificar `zona.py`, `cli.py`,
`tests/test_zona.py`, `tests/test_cli.py` y `tests/test_reales.py` (de dónde se importa).

**Usa:** `Toma`, `preparar` y `medir_con_plano` (Tarea 6), `buscar_planos` (Tarea 1).

**Produce:** en `zona.py`, `medir_sin_plano(toma: Toma) -> Medida`, el resto del `medir_video` actual. En `medida.py`,
`medir_video(info: InfoVideo) -> Medida`.

- [x] **Paso 1: tests**, sustituyendo `preparar`, `medir_con_plano` y `medir_sin_plano` con `monkeypatch`:
  - `test_sin_planos_se_usa_el_metodo_actual`: `medir_con_plano` no se llama.
  - `test_si_el_plano_encaja_no_se_busca_mas`: `medir_sin_plano` no se llama.
  - `test_si_no_encaja_se_avisa_y_se_usa_el_metodo_actual`: un aviso con el alias y el motivo.
  - `test_un_plano_roto_no_impide_medir`: el aviso de `buscar_planos` llega a `Medida.avisos`.
  - `test_si_fallan_los_dos_se_explican`: `ErrorPista` cuyo mensaje lleva los dos motivos.
- [x] **Paso 2:** fallan.
- [x] **Paso 3: implementar.** Procesos: `min(4, os.cpu_count() // 2)`, con mínimo 1.
- [x] **Paso 4:** `pytest -n 6`, todos.
- [x] **Paso 5: commit** `[#69] Probar los planos antes que el método actual`.

### Tarea 8: Salida, vídeos reales y documentación

**Archivos:** modificar `cli.py`, `tests/test_cli.py`, `tests/test_reales.py`, `README.md`,
`docs/decisiones.md`, `docs/protocolo.md` y `CLAUDE.md` (arquitectura).

- [x] **Paso 1: tests de la salida.** Con plano, el JSON añade `"pista": "PISTA1"`, `"posta": 1` y
  `"numeracion": "pista"`, y `calle` es el número contado desde dentro. Sin plano: `"desconocida"`, `null` y
  `"camara"`, y el resto, idéntico a ahora. Con `numeros` a `None`: `"camara"` y el aviso «El número de calle no es
  seguro: se cuentan desde la cámara.». El texto añade la línea `Lugar:        PISTA1, primera posta`.
- [x] **Paso 2:** fallan; se implementa en `cli.py`; en verde. Commit `[#69] Mostrar la pista y la posta`.
- [x] **Paso 3: vídeos reales, de uno en uno.** Anotar antes las marcas del vídeo 6 en `data/referencias/` y
  ejecutar, vídeo a vídeo, `RELEVOS_REALES=1 pytest tests/test_reales.py -s -k <vídeo>`. Se espera:

| Vídeo | Método | Posta | Error en la calle de los atletas |
|---|---|---|---|
| 1, 3 y 4 | plano | 1.ª | 0,2 m o menos |
| 6 | plano | 1.ª | marcas nítidas a 0,2 m o menos |
| 2 | actual | sin dato | 0,08 m, como ahora |
| 5 | sin medida | sin dato | el motivo del rechazo |

  Si alguno no sale así, **se para** y se decide con el usuario.
- [x] **Paso 4: tiempo.** Apuntar lo que tarda cada vídeo. Si alguno pasa de 5 minutos, se consulta al usuario antes
  de abrir la PR.
- [x] **Paso 5: documentación.** `decisiones.md` (estado, D-02, D-04, D-12, parámetros, preguntas y bitácora),
  el formato del plano en el README, «grabar a menos de 5 m de la pista si se puede» en el protocolo y los módulos
  nuevos en `CLAUDE.md`. Commit `[#69] Documentar las pistas conocidas`.

**Cambios al hacerla:** los vídeos 4 y 1 no salían a la primera, y el usuario aprobó corregirlo. Llevar la cámara de
una curva a una recta ya no descarta una posta, solo desempata, y la nota baja cuanto más se apartan las marcas de su
sitio. También se recortó el tiempo: la vista cenital solo proyecta lo que se ve, la búsqueda deja pronto las cámaras
con poco acierto y no se sigue afinando una posta si sobran más marcas de las que casan. El vídeo 2 tarda 7 min 48 s:
el usuario lo acepta y se sigue en la #74.

## Qué queda fuera

- El segundo intento de las marcas borrosas (§5.4 de la spec): con la cámara bien ajustada, `buscar_marcas` ya
  encuentra finales en los vídeos 3 y 4.
- Los vídeos 2 y 5 con el plano. Se retoman con más vídeos grabados de lejos.
- Una prueba independiente: hace falta un vídeo que no se haya usado para diseñar esto.
