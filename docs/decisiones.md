# Decisiones y estado del proyecto

Cuaderno del proyecto: **qué se ha decidido, por qué, con qué valores y en qué punto está**. Sirve
para retomar el plan sin depender de la memoria y para que Claude tenga el contexto al abrir una
sesión nueva.

**Cómo mantenerlo**

- [Decisiones](#3-decisiones) describe el estado vigente, agrupado por tema. Si una decisión
  cambia, se reescribe (con lo descartado en su apartado) y se añade una línea a la
  [Bitácora](#6-bitácora); el texto anterior queda en git. Un tema nuevo es una D-nn nueva.
- Cuando cambie un valor (fps, distancias, umbrales…), se actualiza
  [Ajustes](#4-ajustes-y-parámetros).
- Al cerrar una issue o terminar una sesión de trabajo, se actualiza [Estado](#1-estado-actual) y
  se añade una línea a la [Bitácora](#6-bitácora).
- Lo que va en otros documentos no se repite aquí, se enlaza: comandos y convenciones en
  [CLAUDE.md](../CLAUDE.md) y [CONTRIBUTING.md](../CONTRIBUTING.md), grabación en
  [protocolo.md](protocolo.md), diseño en [docs/superpowers/](superpowers/), detalle de cada
  tarea en su issue.
- El repo es público: nada de nombres reales ni datos de atletas, solo alias.

## Objetivo del proyecto

**Qué problema resuelve.** En el 4x100, la marca de salida del receptor (a cuántos pies de la zona
arranca) decide si la entrega sale bien: si sale tarde, el que llega se le echa encima y frena; si
sale pronto, el que llega no lo alcanza o el pase se hace al final de la zona o fuera de ella. Hoy
la marca se ajusta a ojo. `relevos` la analiza en vídeo y dice cuánto moverla.

**Qué se quiere conseguir.** Grabar un intento con el móvil en la mano, sin preparar la pista, subir
el vídeo y leer esto (cifras de ejemplo):

```
Aleja la marca 1,5 pies (±1)
El que llega alcanzó demasiado pronto al receptor: pase a 12 m, objetivo 15-20 m
El receptor salió a tiempo, así que el problema es la marca
```

**Principios que no se negocian**

- **Cualquier vídeo, sin preparar nada**: ni platillos, ni trípode, ni clics, ni datos (D-01).
- **Medidas con su error**: ante la duda, no se da cifra y se explica por qué (D-09).
- **Privacidad**: el repo es público. Vídeos y nombres reales solo en `data/`, con el
  consentimiento de cada atleta (protocolo §4).

**Fuera del alcance (por ahora)**: grabar corriendo junto a los atletas, varias cámaras, análisis en
directo y página web o aplicación móvil.

## 1. Estado actual

*Actualizado: 2026-12-23*

- **F1 Entorno**: terminada. Paquete, CLI, CI, hooks, plantillas y `relevos info`.
- **Cambio de enfoque** (#52): análisis automático sin platillos. Diseño en la
  [spec](superpowers/specs/2026-12-23-analisis-automatico-design.md).
- **En curso**: F3 Cámara y pista, con su
  [plan](superpowers/plans/2026-12-23-camara-y-pista.md). Termina con un control de precisión: si la
  pista no se mide con el error previsto en los vídeos reales, se para y se replantea.
- **Vídeos**: hay dos en `data/`, grabados con el móvil en mano (720p a 60 fps y 4K a 30 fps).

## 2. Hoja de ruta

| Fase | Contenido | Issues |
|---|---|---|
| F1 Entorno | Esqueleto, CI, hooks, plantillas, `relevos info` | #1-#4, #34, #37 (cerradas) |
| F2 Grabación | Más vídeos reales, con la marca apuntada en alguno | #7 |
| F3 Cámara y pista | Giro de la cámara, líneas, pista en metros y zona | #53, #54 |
| F4 Atletas | Detección, papeles, trayectorias y velocidad | #22, #23 |
| F5 Marca y eventos | Marca, arranque, pase y medidas de la entrega | #24, #17, #18 |
| F6 Recomendación y salida | Cuánto mover la marca y `relevos analizar` | #19, #21 |
| F7 Visualización | Vídeo anotado y gráfica de velocidad | #25, #26 |
| F8 Historial y extras | Ajuste entre intentos, historial, técnica, cronometraje | #20, #28-#30 |

## 3. Decisiones

Formato: **D-nn · título** · issues. Qué se ha decidido (estado vigente), por qué y qué se descartó.

### D-01 · Producto: cualquier vídeo, automático desde el principio
#52

- **Decisión**: se analiza cualquier vídeo de una entrega grabado con un móvil en mano. Todo se
  infiere: atletas, sentido de carrera, metros, zona, marca y eventos. La respuesta principal es
  cuánto mover la marca. Solo es opcional la longitud del pie. Se usa por línea de comandos.
- **Motivo**: preparar la pista en cada sesión no es realista, y los vídeos que ya se graban son así.
- **Descartado**: rejilla de platillos y cámara fija; una primera etapa con clics para señalar la
  zona y la marca; hoja de registro por intento.

### D-02 · Grabación: móvil en mano, girando desde un punto
#7, #52, #53

- **Decisión**: quien graba sigue a los atletas girando el móvil desde un punto casi fijo. El giro de
  cada fotograma se calcula con el fondo; los tramos en que falla se marcan como no fiables. Se
  recomiendan 60 fps, pero un vídeo a 30 se analiza con aviso y más margen. En el código se usan
  siempre las marcas de tiempo reales (`InfoVideo.timestamps`), nunca `índice / fps`.
- **Motivo**: a 30 fps, el que llega avanza cerca de un pie por fotograma. Los móviles graban con
  frecuencia variable.
- **Descartado**: trípode; comparar cada vídeo con un fotograma de referencia.

### D-03 · Coordenadas de pista
#54

- **Decisión**: `s` son los metros a lo largo de la calle desde el inicio de la zona, en el sentido de
  carrera; `d`, los metros a lo ancho. Mientras no se conoce el sentido, el código usa `u` (a lo
  largo) y `v` (a lo ancho, alejándose de la cámara).
- **Motivo**: en curva la longitud depende de la calle, así que se mide sobre la calle de los atletas.

### D-04 · Metros a partir de las líneas de la pista
#54

- **Decisión**: un solo ajuste con las líneas de todo el vídeo da la posición de la cámara y la forma
  de la pista (recta, arco o arco que pasa a recta). La escala sale del ancho de calle, 1,22 m. Los
  30 m de la zona no fijan la escala: sirven para comprobarla.
- **Motivo**: las líneas de calle están en cualquier pista. Una distancia conocida que no se usa en el
  ajuste delata los errores sin que nadie los revise.
- **Descartado**: homografía por tramos con platillos; usar la altura de los atletas como escala, que
  queda solo para decir «acercar» o «alejar» cuando no se vean las líneas.

### D-05 · Sin archivos de sesión
#52

- **Decisión**: cada vídeo se analiza por separado y se calibra solo. No hay `sesion.json`.
- **Motivo**: con el móvil en mano, ninguna calibración vale para dos vídeos.

### D-06 · Resultados junto al vídeo
#21, #25, #26, #28

- **Decisión**: cada análisis guarda `<nombre>.resultado.json`, `<nombre>.anotado.mp4` y
  `<nombre>.velocidad.png` al lado del vídeo, dentro de `data/`. Cuando haya historial, la pareja
  saldrá de la subcarpeta (`ATL1-ATL2` quiere decir que ATL1 entrega a ATL2).
- **Descartado**: SQLite para el historial.

### D-07 · Eventos automáticos
#24

- **Decisión**: el programa detecta el arranque del receptor (primer movimiento sostenido hacia
  delante), el pase (intervalo en que coinciden las muñecas) y la marca (objeto o cinta quietos en el
  suelo, antes de la zona). Si no puede identificar la marca, lo dice.
- **Motivo**: sin clics, un evento dudoso tiene que notarse en el resultado.

### D-08 · Cuánto mover la marca
#19

- **Decisión**: `cambio = s_llega(t_L) - (L - d_libre)`, con `L = 20 m` y `d_libre = 1,2 m`. `t_L` es el
  instante en que el receptor pasa por `L`, y `s_llega(t_L)`, dónde estaría entonces el que llega con
  la velocidad que traía antes del pase. Positivo: alejar la marca. Negativo: acercarla. Se da en
  pies del receptor o, si no se indica, de 30 cm, redondeado a medio pie.
- **Motivo**: responde a lo que se pregunta el atleta y no exige haber encontrado la marca. Es el
  mismo modelo de antes (`marca = v·T − L + d_libre`) escrito como diferencia.
- **Descartado**: dar la distancia total de la marca como respuesta principal.

### D-09 · Juicio de cada intento
#17, #18, #19, #21

- **Decisión**: si el receptor arrancó antes de que el que llega pisara la marca, o más de 0,4 s
  después, el fallo es de la salida y se recomienda repetir sin mover la marca. Si frenó antes del
  pase, o si el margen pasa de 1,5 pies, no hay cifra: se da la dirección si el cambio supera su
  margen y, si no, el resultado es «no concluyente». Si no frenó y el margen es de hasta 1,5 pies,
  un cambio que no lo supera significa «no muevas la marca». Si no se identifica la marca, la
  recomendación avisa de que solo vale si el receptor salió a tiempo. Debajo de la recomendación van
  el tiempo del testigo en la zona, las velocidades, la velocidad perdida, el punto del pase, los
  metros libres, la reacción, la aceleración del receptor y la duración del pase.
- **Motivo**: mover la marca tras una mala salida empeora el siguiente intento. Cuando el margen es
  mayor que el cambio, ni la dirección es segura.

### D-10 · Detección de atletas con YOLO-pose
#22, #23

- **Decisión**: ultralytics (YOLO-pose con seguimiento) en el extra `[deteccion]`, no en las
  dependencias base. El receptor es quien está parado en una calle y después arranca; el que llega,
  quien se acerca corriendo por esa calle desde atrás. Se ignora al resto.
- **Pendiente**: ultralytics es AGPL-3.0 y el repo no tiene licencia. Hay que decidirla antes de
  distribuir el programa.

### D-11 · Herramientas del repo
#41, #43, #50

- **Decisión**: las skills `antislop`, `antislop-code` y `antislop-copywriting` (v3.2.25, MIT) se
  copian a `.claude/skills/`, en modo *during*. El plugin superpowers (MIT) se instala completo,
  declarado en `.claude/settings.json`; sus skills no se tocan y `CLAUDE.md` fija dónde manda el
  repo (PR con squash merge, specs y planes en español en `docs/superpowers/`, subagentes en
  paralelo solo si se piden). Las PRs se revisan con su `requesting-code-review`. La sección «Depende de» de cada issue es la fuente
  de las dependencias: `scripts/disponibilidad.py`, desde la Action `disponibilidad.yml`, crea las
  dependencias nativas y rellena el campo «Disponibilidad» del Project (Lista / Bloqueada /
  Hecha). El flujo de ramas, commits y PRs está en [CONTRIBUTING.md](../CONTRIBUTING.md).
- **Motivo**: evitar textos con pinta de IA en código, docs e issues, ver de un vistazo qué se
  puede empezar y que Claude trabaje con un método fijo (diseño antes de programar, TDD,
  verificar antes de dar algo por hecho).
- **Coste**: la Action necesita un token personal en el secret `PROJECT_TOKEN`, que hay que
  renovar cuando caduque.
- **Descartado**: instalar el plugin completo de antislop (trae skills de UI y un servidor MCP que
  el proyecto no usa). Con superpowers no se hace la copia selectiva, porque el hook que carga
  `using-superpowers` al empezar cada sesión solo llega con el plugin.

## 4. Ajustes y parámetros

Valores vigentes. Si cambian, se edita aquí y se explica en una decisión.

| Parámetro | Valor | Dónde / por qué |
|---|---|---|
| Frecuencia de grabación | 60 fps recomendados (aviso si < 50 fps reales) | D-02, `video.py` |
| Ancho de calle | 1,22 m | D-04 |
| Longitud de la zona | 30 m | D-04 |
| Error admisible al medir la zona | 0,3 m | Control de precisión de F3 |
| Punto del pase objetivo (`L`) | 20 m | D-08 |
| Zona objetivo del pase | 15-20 m | D-09 |
| Distancia libre objetivo (`d_libre`) | 1,2 m | D-08 |
| Reacción admisible | De 0 a 0,4 s (por ajustar) | D-09 |
| Margen máximo para dar cifra | 1,5 pies | D-09 |
| Pie por defecto | 30 cm | D-08 |

## 5. Preguntas abiertas

- ¿Se mide la zona con 0,3 m de error o menos en los vídeos reales? (#54)
- ¿Las marcas amarillas de la pista de pruebas son los límites de la zona de 4x100? (#54)
- ¿Qué objeto es la marca de salida en cada vídeo, y a cuántos pies estaba? (#7, #24)
- ¿Aguanta el seguimiento cuando los atletas se tapan en el pase? (#22)

## 6. Bitácora

- **2026-10-20** — F1 completa: esqueleto, CI, hooks, plantillas, `relevos info`. Protocolo de
  grabación (#6). Se descarta la hoja de registro (D-001).
- **2026-11-01** — Se crea este documento y se añaden las skills de antislop (#41, D-013).
  Pestaña «Disponibilidad» en el Project y Action que la mantiene (#43, D-014).
- **2026-11-07** — Diseño de #8 cerrado: coordenadas y platillos sobre la línea (D-015),
  `sesion.json` con varias calibraciones (D-016) y regla de la fila interior (D-017). Los colores
  de pista pasan a #27 y el indicador a #18. Protocolo §5: platillos centrados sobre la línea.
- **2026-11-07** — Repaso del proyecto entero (#46): uso en casa y entre intentos en F6 (D-018),
  objetivos y juicio de cada intento (D-019), `v` y `tr` (D-020), clasificación y ajuste por
  sesión (D-021), pareja por subcarpeta y `resultado.json` (D-022), clics del MVP (D-023).
  Protocolo: carpeta por pareja y consentimiento.
- **2026-11-07** — Docs e issues puestas al día con D-015 a D-023 (#48). `CLAUDE.md` pide tener
  en cuenta este documento en cualquier tarea. #14 pasa a depender de la prueba de encuadre (#5).
  «Pista vacía» sin el que llega (D-024), pose y forma de la pista ajustadas a la vez (D-025) y
  roles con la calibración (D-026).
- **2026-11-07** — Decisiones simplificadas (#48): las 26 antiguas (D-001…D-026) se agrupan por tema
  en D-01…D-11 y pasan a describir el estado vigente. Equivalencias: D-01 ← 001, 002, 018;
  D-02 ← 003, 007, 011, 024; D-03 ← 004, 008, 015; D-04 ← 005, 006, 017, 025; D-05 ← 016 y
  parte de 022; D-06 ← resto de 022; D-07 ← 023; D-08 ← 009, 020 y parte de 019; D-09 ← resto
  de 019 y 021; D-10 ← 010, 026; D-11 ← 013, 014 (012 queda en `CONTRIBUTING.md`). Las líneas
  anteriores de la bitácora usan la numeración antigua.
- **2026-11-09** — Plugin superpowers en `.claude/settings.json`, con las reglas del repo en
  `CLAUDE.md`; las PRs se revisan con `requesting-code-review` y se borra el subagente
  `revisor-pr` (#50, D-11); `CLAUDE.md` fija qué contexto del repo lleva el revisor.
  `CONTRIBUTING.md` y `CLAUDE.md` piden mover cada issue a «In Progress» al empezarla y a
  «In Review» al abrir su PR. `.worktrees/` va a `.gitignore`.
- **2026-12-23** — Cambio de enfoque (#52): cualquier vídeo con el móvil en mano, sin platillos ni
  clics, automático desde el principio. La respuesta pasa a ser cuánto mover la marca. Se reescriben
  D-01 a D-05 y D-07 a D-10, y se ajusta D-06. Las líneas anteriores de la bitácora describen el
  enfoque con rejilla.
- **2026-12-23** — Revisión de la PR de #52: D-09 y la spec separan «no muevas la marca» de «no
  concluyente», según el margen, y D-09 recoge el aviso cuando no se identifica la marca. D-06 añade
  la gráfica de velocidad.
