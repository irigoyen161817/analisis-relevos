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
el vídeo y leer cuánto mover la marca y por qué. Hay un ejemplo en el [README](../README.md).

**Principios que no se negocian**

- **Cualquier vídeo, sin preparar nada**: ni platillos, ni trípode, ni clics, ni datos (D-01).
- **Medidas con su error**: ante la duda, no se da cifra y se explica por qué (D-09).
- **Privacidad**: el repo es público. Vídeos y nombres reales solo en `data/`, con el
  consentimiento de cada atleta (protocolo §4).

**Fuera del alcance (por ahora)**: grabar corriendo junto a los atletas, varias cámaras, análisis en
directo y página web o aplicación móvil.

## 1. Estado actual

*Actualizado: 2026-12-25*

- **F1 Entorno**: terminada. Paquete, CLI, CI, hooks, plantillas y `relevos info`.
- **Cambio de enfoque** (#52): análisis automático sin platillos. Diseño en la
  [spec](superpowers/specs/2026-12-23-analisis-automatico-design.md).
- **F3 Cámara y pista** (#53, #54): `relevos pista` mide la pista y localiza la zona sin ayuda. Cumple
  el control de precisión en los dos primeros vídeos: al medir calles que no se usan en el ajuste, el
  peor fallo es de 0,17 m (vídeo 1) y 0,27 m (vídeo 2 entero, en la calle más alejada). Marcas anotadas a
  mano lo confirman.
- **Pista conocida** (#67, #68, #69): `relevos pista` prueba primero los planos de `pistas/`. Si ninguno encaja,
  usa el método de D-04 y dice por qué. Así salen los seis vídeos:

| Vídeo | Método | Error en la calle de los atletas | Número de calle | Tiempo |
|---|---|---|---|---|
| 1 | plano, 1.ª posta | 0,06 m | no seguro | 3 min 7 s |
| 2 | sin plano | 0,04 m | desde la cámara | 3 min 6 s |
| 3 | plano, 1.ª posta | 0,04 m | seguro | 2 min 5 s |
| 4 | plano, 1.ª posta | 0,14 m | seguro | 3 min 11 s |
| 5 | sin medida | sin dato | sin dato | 3 min 14 s |
| 6 | plano, 1.ª posta | 0,02 m | no seguro | 2 min 19 s |

- **Sin plano**, el ajuste sigue sin corregir la distorsión de la lente (#61, §5).
- **Siguiente**: acelerar los vídeos largos y en 4K (#74) y F4 Atletas (#22), que necesita su plan.
- **Vídeos**: hay seis en `data/`, grabados con el móvil en mano (cinco a 720p y 60 fps, y uno a 4K y
  30 fps). Al 2, el de 4K, se le quitan los 6 primeros segundos el 2026-12-25; lo que se dice de él antes de
  esa fecha es del vídeo entero, que queda en `data/originales/`. Los seis se han usado para diseñar el
  método: falta probarlo con uno nuevo (#7).

## 2. Hoja de ruta

| Fase | Contenido | Issues |
|---|---|---|
| F1 Entorno | Esqueleto, CI, hooks, plantillas, `relevos info` | #1-#4, #34, #37 (cerradas) |
| F2 Grabación | Más vídeos reales, con la marca apuntada en alguno | #7 |
| F3 Cámara y pista | Giro de la cámara, líneas, pista en metros, zona y pistas conocidas | #53, #54, #61, #63, #67-#69, #74 |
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
  cada fotograma se calcula con el fondo; los tramos en que falla se marcan como no fiables. Si el
  fondo se pierde y el vídeo queda partido, solo se usa la parte más larga, porque no se sabe cuánto
  giró la cámara entre una y otra. Si esa parte no llega a la mitad del vídeo, no hay medida. Se
  recomiendan 60 fps, pero un vídeo a 30 se analiza con aviso y más margen. En el código se usan
  siempre las marcas de tiempo reales (`InfoVideo.timestamps`), nunca `índice / fps`.
- **Motivo**: a 30 fps, el que llega avanza cerca de un pie por fotograma. Los móviles graban con
  frecuencia variable.
- **También se corrige** el arco que describe el móvil al girar el cuerpo (unos 0,4 m): sin eso, la
  curva y las distancias salen falseadas.
- **Cámara torcida** (#61): el giro calculado con el fondo se desvía cerca de 1° a lo largo del vídeo,
  y quien graba puede desplazarse varios decímetros. Al ajustar con las marcas se añade una corrección
  suave de giro y posición, con un nudo cada 12° girados. Va sujeta: con más libertad se adapta a las
  marcas usadas y falla en las demás calles. Con el plano de la pista se corrige cada fotograma, porque
  también cuentan los puntos del suelo y del fondo que se repiten entre fotogramas (D-12).
- **Descartado**: trípode; comparar cada vídeo con un fotograma de referencia.

### D-03 · Coordenadas de pista
#54

- **Decisión**: `s` son los metros a lo largo de la calle desde el inicio de la zona, en el sentido de
  carrera; `d`, los metros a lo ancho. Mientras no se conoce el sentido, el código usa `u` (a lo
  largo) y `v` (a lo ancho, alejándose de la cámara).
- **Motivo**: en curva la longitud depende de la calle, así que se mide sobre la calle de los atletas.

### D-04 · Metros a partir de las líneas de la pista
#54, #61

- **Decisión**: un solo ajuste con las líneas de todo el vídeo da la posición de la cámara y la forma
  de la pista (tramos rectos y curvos). La escala sale del ancho de calle, 1,22 m, y de las marcas de
  la zona: la línea central está a 20 m del inicio y a 10 m del final. Se ajusta con unas calles y se
  comprueba con las demás. El lado de 20 m da el sentido de carrera. Vale para cualquiera de las tres
  postas: no se supone el lugar, ni el color o la forma de las marcas.
  Este ajuste solo se usa si no hay plano de la pista o no encaja con el vídeo (D-12).
  Si al imponer las marcas las líneas de calle encajan bastante peor, no eran las de la zona y no hay
  medida. Tampoco la hay si no se puede saber el sentido, o si el giro del móvil es claro y contradice
  a las marcas: en una pista con las marcas anteriores a 2018 y la línea central borrada, los 20 y 10 m
  también salen, pero al revés. Si el móvil apenas gira, el sentido sale solo de las marcas y se avisa.
  Las marcas se buscan también en dos calles más de las que se distinguen, por si las líneas lejanas no
  se ven. En esas dos solo valen si el suelo tiene el color de alguna de las otras, aunque esté más
  apagado por la sombra o la bruma: si no, es césped, un seto o la acera. Un suelo de fuera con el mismo
  color que la pista no se distingue, y sus rayas siguen contando.
  Cada calle se acepta o se rechaza por separado (#63): se aparta del ajuste, se mide con las demás y no
  se da si falla más de 0,3 m. Una calle con un solo límite a la vista no se puede comprobar, y solo se
  da si cumplen todas las comprobadas. La medida es fiable si lo es alguna calle; si no, quedan los
  errores, los datos de la pista y los dibujos, para ver qué ha fallado. En la salida, la calle 1 es la
  más cercana a la cámara.
- **Qué comprueba el error**: que las calles coincidan entre sí. No detecta un fallo común a todas, como
  unas marcas a otra distancia. En escenas sintéticas, unas marcas a 18 y 9 m vistas desde 12 m pasan
  por buenas. Solo lo detectan las distancias anotadas a mano, que solo hay en los vídeos 2 y 3.
- **Motivo**: con solo el ancho de calle, un vídeo grabado a 15 m daba distancias un 20-40 % largas. El
  vídeo 3 se descartaba entero por la calle 3, cuando el cambio es por la 5 y esa se mide bien.
- **Descartado**: exigir los 0,3 m a todas las calles a la vez; homografía por tramos con platillos;
  usar la altura de los atletas como escala, que queda solo para decir «acercar» o «alejar» cuando no
  se vean las líneas.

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
- **Motivo**: responde a lo que se pregunta el atleta y no exige haber encontrado la marca.
- **Descartado**: dar la distancia total de la marca como respuesta principal.

### D-09 · Juicio de cada intento
#17, #18, #19, #21

- **Decisión**: si el receptor arrancó antes de que el que llega pisara la marca, o más de 0,4 s
  después, el fallo es de la salida y se recomienda repetir sin mover la marca. Solo hay cifra
  si el margen es de hasta 1,5 pies, el cambio lo supera y el receptor no frena antes del pase. Los
  demás casos y los datos que acompañan a la recomendación están en la
  [spec](superpowers/specs/2026-12-23-analisis-automatico-design.md), §5.5 a §5.7.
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
  copian a `.claude/skills/`, en modo *during*. El plugin superpowers (MIT) se instala completo y
  [CLAUDE.md](../CLAUDE.md) fija dónde manda el repo. La sección «Depende de» de cada issue es la
  fuente de las dependencias, y una Action las pasa al Project
  ([CONTRIBUTING.md](../CONTRIBUTING.md)).
- **Motivo**: evitar textos con pinta de IA en código, docs e issues, ver de un vistazo qué se
  puede empezar y que Claude trabaje con un método fijo (diseño antes de programar, TDD,
  verificar antes de dar algo por hecho).
- **Coste**: la Action necesita un token personal en el secret `PROJECT_TOKEN`, que hay que
  renovar cuando caduque.
- **Descartado**: instalar el plugin completo de antislop (trae skills de UI y un servidor MCP que
  el proyecto no usa). Con superpowers no se hace la copia selectiva, porque el hook que carga
  `using-superpowers` al empezar cada sesión solo llega con el plugin.

### D-12 · Pistas conocidas
#61, #67, #68, #69

- **Decisión**: si en una carpeta `pistas/` hay un plano que encaja con el vídeo, la forma de la pista no se
  ajusta: se toma del plano. Las marcas de cada posta y calle se calculan con el reglamento, y con ellas se
  comprueba el encaje. Si no encaja, se avisa del motivo y se usa el método de D-04. El detalle está en el
  [diseño](superpowers/specs/2026-12-24-pista-conocida-design.md).
- **Cuándo se acepta**: una calle vale si sus marcas quedan a 0,3 m o menos de su sitio, situado con las demás
  calles. Hacen falta tres calles comprobadas, que cumpla más de la mitad y que casen más marcas de las que
  sobran. Si otra posta o cuenta explica casi lo mismo y pone la zona en otro sitio, no se usa el plano. Tampoco
  si las calles no miden 1,22 m. Una marca nítida que no casa, pero queda a menos de 1,5 m de un sitio de su calle,
  cuenta como fallo de esa calle. La zona de una calle sin marcas claras sale solo del plano, y se avisa.
- **Número de calle**: con el plano, la calle 1 es la de dentro. Si otra cuenta encaja casi igual, las calles se
  cuentan desde la cámara, empezando por la primera que se mide, y se avisa. La zona es la misma en los dos casos.
- **Cuenta de calles**: las líneas que se ven tienen que caber en el plano. Entre las cuentas posibles, primero
  gana la que mejor explica las líneas y después, la que explica más marcas y las deja más cerca de su sitio. Que
  una posta lleve la cámara de una curva a una recta solo sirve para desempatar: en plena curva las líneas no
  dicen en qué punto se está, y descartarla por eso perdía la posta buena del vídeo 4.
- **Lado**: en plena recta, grabar desde dentro o desde fuera explica igual las líneas. Lo deciden las marcas.
- **Motivo**: los vídeos se graban siempre en la misma pista. Al ajustar la forma y la cámara a la vez, los
  errores de la cámara se convertían en rectas y curvas que no existen.
- **También**: con el plano se ajustan una focal y una distorsión de la lente para todo el vídeo. En el vídeo
  6, no tenerla en cuenta exageraba el giro unos 5°.
- **Privacidad**: el plano va en `data/`, y en el repo la pista solo tiene un alias.
- **Descartado**: medir solo en la pista conocida, y seguir mejorando solo la búsqueda genérica.

## 4. Ajustes y parámetros

Valores vigentes. Si cambian, se edita aquí y se explica en una decisión.

| Parámetro | Valor | Dónde / por qué |
|---|---|---|
| Frecuencia de grabación | 60 fps recomendados (aviso si < 50 fps reales) | D-02, `video.py` |
| Fotogramas con los que se calcula el giro | Uno cada 1/15 s, emparejado con el 1.º, 2.º y 5.º siguientes | D-02, `camara.py` |
| Parejas de puntos mínimas entre dos fotogramas | 80 | D-02, `camara.py` |
| Error máximo del giro para ser fiable | 2 px, con la imagen a 1280 px de ancho | D-02, `camara.py` |
| Nudos de la corrección de la cámara | Uno cada 12° girados | D-02, `pista.py` |
| Peso de la corrección de la cámara | 0,13 respecto a las líneas; por nudo, dudas de 1,5° y 0,3 m | D-02, `pista.py` |
| Parte mínima del vídeo con giro fiable | La mitad | D-02, `camara.py` |
| Ancho de calle | 1,22 m | D-04 |
| Longitud de la zona | 30 m, con la línea central a 20 m del inicio | D-04 |
| Desajuste admisible de las líneas con las marcas | 0,06 m o 1,8 veces el inicial, y nunca más de 0,15 m | D-04, `zona.py` |
| Error admisible al medir la zona | 0,3 m, en cada calle por separado | Control de precisión de F3 |
| Cambio de color admisible del suelo en las calles que no se distinguen | 3 (a y b de Lab), a 1,5 m a cada lado de la marca | D-04, `zona.py` |
| Color que puede perder el suelo por la sombra o la bruma | Hasta quedar en 0,6 veces el de otra calle | D-04, `zona.py` |
| Giro mínimo del móvil para saber el sentido | 20° | D-04, `zona.py` |
| Acierto mínimo de las líneas sobre el plano | 0,15 en el ajuste corto y 0,2 después; al azar no pasa de 0,08 | D-12, `encaje.py` |
| Lo que puede apartarse una marca de su sitio en el plano | 0,6 m al buscar la posta y 0,45 m al comprobar | D-12, `hipotesis.py` |
| Marcas mínimas para reconocer la posta | 3 | D-12, `hipotesis.py` |
| Distancia a la que una marca nítida contradice a su calle | 1,5 m | D-12, `hipotesis.py` |
| Calles comprobadas para aceptar el plano | 3, y que cumpla más de la mitad | D-12, `hipotesis.py` |
| Nota de cada posta y cuenta de calles | Peso de sus marcas, menor cuanto más se apartan, más 20 por el acierto de las líneas | D-12, `hipotesis.py` |
| Ventaja para dar por seguro el número de calle | 0,5 de nota | D-12, `hipotesis.py` |
| Cámaras y postas que se ajustan hasta el final | 4 y 4 | D-12, `encaje.py` e `hipotesis.py` |
| Punto del pase objetivo (`L`) | 20 m | D-08 |
| Zona objetivo del pase | 15-20 m | D-09 |
| Distancia libre objetivo (`d_libre`) | 1,2 m | D-08 |
| Reacción admisible | De 0 a 0,4 s (por ajustar) | D-09 |
| Margen máximo para dar cifra | 1,5 pies | D-09 |
| Pie por defecto | 30 cm | D-08 |

## 5. Preguntas abiertas

- ¿Se mantiene la precisión en otras pistas y postas? Los pesos del ajuste se eligieron con solo dos
  vídeos, de la misma pista. (#7)
- ¿Hay un sesgo común a todas las calles? En el vídeo 2 entero, los tres tramos de 10 m anotados a mano salen
  entre 0,07 y 0,13 m cortos; recortado, entre 0,03 y 0,05. En el otro no hay distancias anotadas. (#7)
- ¿Generaliza la corrección de la cámara? Su peso se ha elegido con los mismos cuatro vídeos, y empeora
  algo los que ya iban bien: 0,07 m a 0,14 en el 1 y 0,04 a 0,19 en el 3. (#7, #61)
- ¿Cómo corregir la lente cuando no hay plano de la pista? Con una distorsión de -0,03, el error en la calle
  de los atletas baja de 0,14 a 0,06 m en el vídeo 1 y de 0,19 a 0,03 en el 3. La calle 3 del vídeo 3 pasa de
  0,59 a 0,05. Pero el 3 solo se mide si se amplía de 0,6 a 0,8 m el margen para reconocer marcas, el 2 deja
  de medirse y el 4 da 0,12 m o nada, según se corrija la imagen o los puntos ya detectados: la búsqueda
  inicial cambia mucho con diferencias así de pequeñas. (#61)
- ¿Se puede medir desde lejos y a ras de pista? En el vídeo 5 el bordillo está a unos 10 m. En una escena
  sintética así, con solo las líneas, 30 m salen entre 27 y 29; con el bordillo a 4 m, salen 30,0. (#61)
  La lente no es la causa: con distorsiones de -0,03 y -0,06 las líneas encajan igual o peor. Que la pista
  quede demasiado lejos sigue siendo lo más probable, sin confirmar.
- ¿Se puede tardar menos? Son de 2 a 3 minutos y pico por vídeo, y eran casi 8 en el 2, que es 4K, con 12 segundos.
  Sin los 6 primeros tarda 3 min 6 s y mide las mismas calles. Falta ver si vale para otros vídeos. (#74)
- ¿Cuánto falsea las medidas que quien graba se desplace despacio? En un vídeo sintético, moverse 1 m
  en 4 s no se detecta y da 0,6° de error en el giro. En el vídeo 3, un mismo punto de la pista cambia
  23 cm a lo ancho entre el principio y la mitad del vídeo. (#54, #61)
- ¿Qué objeto es la marca de salida en cada vídeo, y a cuántos pies estaba? (#7, #24)
- ¿Cómo se elige la calle de los atletas? Contadas a mano, son la 4, la 7, la 5, la 7 y la 5 en los vídeos
  1 a 5. En el 2, el 3 y el 4 corren pegados a la línea de fuera y a ratos la pisan, así que un solo
  paso no basta. (#22)
- ¿Aguanta el seguimiento cuando los atletas se tapan en el pase? (#22)
- ¿Cuánto mide de verdad la pista conocida? La ortofoto da 36,1 m de radio y rectas de 85,5 m; un plano de
  2024, 36,50 y 84,4 m. Se decide midiendo entre los bordes interiores de las dos rectas: 72,2 o 73,0 m. (#61)
- ¿Se confunden los colores con el sol bajo? Una raya blanca con luz muy cálida puede salir amarilla. La
  referencia podría ser la línea de calle, que es blanca y sale en la misma imagen. (#69)
- ¿Por qué no encaja el plano en los vídeos 2 y 5? Son los grabados desde más lejos. En el 2 entero quedaban
  12 marcas sin sitio en el plano y casaban 10; recortado no se ven marcas suficientes. En el 5 solo cumple una calle de tres. (#7)
- ¿Cómo asegurar el número de calle si no se ven los bordes de la pista? En los vídeos 1 y 6 otra cuenta encaja
  casi igual. La zona no cambia, pero la calle se da contada desde la cámara. (#69)

## 6. Bitácora

- **2026-10-20** — F1 completa: esqueleto, CI, hooks, plantillas, `relevos info`. Protocolo de
  grabación (#6).
- **2026-11-01** — Se crea este documento y se añaden las skills de antislop (#41) y la Action que
  mantiene la disponibilidad de las issues (#43).
- **2026-11-07** — Diseño con rejilla de platillos y clics (#8, #46, #48), descartado el 2026-12-23.
- **2026-11-09** — Plugin superpowers; las PRs se revisan con `requesting-code-review` (#50).
- **2026-12-23** — Cambio de enfoque (#52): cualquier vídeo con el móvil en mano, sin platillos ni
  clics, automático desde el principio. La respuesta pasa a ser cuánto mover la marca. Se reescriben
  D-01 a D-05 y D-07 a D-10, y se ajusta D-06. Las líneas anteriores de la bitácora describen el
  enfoque con rejilla.
- **2026-12-23** — Giro de la cámara con el fondo (#53). La revisión encuentra que un corte del fondo
  de 0,5 s dejaba el resto del vídeo mal girado y marcado como fiable; ahora solo se usa la parte más
  larga (D-02).
- **2026-12-23** — Primer control de precisión (#54): el giro de la cámara es fiable, pero el ancho de
  calle no basta para medir a lo largo. El usuario aprueba usar los 20 y 10 m de la línea central, y
  recuerda que el vídeo puede ser de cualquier posta (D-04).
- **2026-12-23** — F3 cumple el control de precisión con las marcas de 20 y 10 m (#54). Se añaden al
  modelo el brazo de quien graba, la inclinación lateral de la pista y los tramos de distinto radio.
  Si las marcas valen para los dos sentidos, desempata el giro del móvil, que sigue a los atletas.
- **2026-12-24** — La revisión de #54 encuentra que unas marcas antiguas podían invertir la zona sin
  avisar, y que una calle mal pintada salía junto a un error bajo. Ahora no hay medida si el giro del
  móvil contradice a las marcas, y cada calle se comprueba por separado (D-04).
- **2026-12-24** — Tres vídeos nuevos (#61). Las rayas del seto dejan de contar como marcas de zona
  (D-04). El error de los vídeos 3 y 4 no baja con eso y la causa sigue abierta. En el 5, lo más
  probable es que la pista quede demasiado lejos para medir con las líneas, pero falta confirmarlo.
- **2026-12-24** — La revisión de #61 encuentra que una sombra o algo de bruma en las calles lejanas
  podía borrar marcas reales, sobre todo en una pista roja. Ahora se admite el mismo color más apagado,
  y el límite baja de 8 a 3 porque con 8 pasaban rayas de la acera (D-04).
- **2026-12-24** — Cada calle se acepta o se rechaza por separado (#63), porque el vídeo 3 se descartaba
  por calles en las que no corre nadie (D-04). El usuario confirma la calle 5 en el vídeo 3 y la 7 en
  el 4. El error que queda viene de la orientación de la cámara (#61).
- **2026-12-24** — El ajuste con marcas corrige la cámara de cada fotograma (#61, D-02), y el vídeo 4 pasa
  de 0,33 a 0,19 m en su calle. Las verticales de los edificios confirmaron el fallo, pero no se usan: el
  resultado es casi igual sin ellas y no siempre habrá edificios.
- **2026-12-24** — El vídeo 6 no se mide porque el ajuste inventa la forma de la pista. El usuario aprueba usar
  el plano de la pista conocida y dejar el método actual como alternativa (#61, D-12). En una prueba fuera
  del código, las nueve marcas nítidas del vídeo 6 quedan a 0,15 m o menos de donde las pone el plano.
- **2026-12-24** — Prueba del plano en los seis vídeos, fuera del código (#61, D-12): encaja en el 1, el 3, el 4
  y el 6, con 0,15 m de fallo como mucho. En el 2 y el 5 no, y ahí queda el método actual.
- **2026-12-24** — El tramo de curva cerrado de los vídeos 3 y 4 sale de no corregir la lente (#61): al
  corregirla, su radio pasa de unos 25 y 23 m a 35 y 37. No se cambia el ajuste, porque los vídeos 2 y 4
  pueden quedarse sin medida. El usuario decide cerrar la #61 y seguir con el plano de la pista (#67).
- **2026-12-24** — Con el plano se encuentra la cámara sin ayuda (#68): en cinco tomas sintéticas, las distancias
  fallan 0,02 m como mucho. En el vídeo 1 sale la misma cámara que en la prueba previa, sin usar aún las marcas.
  En una pista azul, una raya blanca nítida salía amarilla: ahora se descuenta cuánto aclara. La revisión
  encuentra que, con un solo tipo de marca a la vista, podía ir delante una posta que cambiaba la cámara de sitio.
- **2026-12-25** — `relevos pista` mide con el plano cuando encaja (#69, D-12): los vídeos 1, 3, 4 y 6. Al probarlo,
  el 4 se rechazaba por un filtro añadido en la revisión de #68, y el 1 elegía una cuenta con una calle de más. Se
  corrigen las dos cosas. En el vídeo 6, dos marcas anotadas a mano quedan a 0,09 m o menos de su sitio en el plano.
- **2026-12-25** — Se recorta el tiempo de búsqueda (#69). El vídeo 2 pasa aun así de 5 minutos: el usuario lo acepta
  y pide probar a cambiar la duración del vídeo en otra issue (#74).
- **2026-12-25** — La revisión de #69 encuentra que una calle con las marcas a más de 0,45 m de su sitio se daba por
  buena, como si no se pudiera comprobar. Ahora se descarta. También se avisa de las calles que salen solo del plano.
- **2026-12-25** — El usuario recorta los 6 primeros segundos del vídeo 2. Exportado a 720p, la zona solo sale en
  las calles 1 a 4 y falta la 7, la de los atletas. Con el mismo recorte en 4K salen las ocho, con 0,04 m de
  error en la 7, y tarda 3 min 6 s en vez de 7 min 48 s. Se queda el de 4K. No se ha separado si a la versión
  de 720p la estropea la resolución o la compresión.
