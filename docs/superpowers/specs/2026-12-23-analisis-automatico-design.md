# Análisis automático de una entrega grabada con el móvil en mano

Estado: aprobado el 2026-12-23.

Las líneas marcadas con **(propuesta)** no las ha pedido el usuario: son decisiones de diseño que
puede cambiar.

## 1. Qué se quiere y por qué

Subir cualquier vídeo de una entrega de 4x100, grabado con un móvil en mano y sin platillos ni
preparación, y saber **cuánto mover la marca de salida** para el siguiente intento. El programa sigue
a los dos atletas, localiza la marca y analiza la entrega sin pedir nada.

## 2. Alcance

**Objetivos**

- `relevos analizar VIDEO` da la recomendación, sin clics ni datos obligatorios.
- Cada cifra lleva su margen de error.
- Un vídeo anotado permite comprobar de un vistazo qué ha detectado el programa.

Lo que queda fuera está en [decisiones.md](../../decisiones.md).

**Sería un fracaso** dar una cifra equivocada con apariencia de fiable. Ante la duda, el programa no
da cifra y explica por qué.

## 3. Qué se sabe de los vídeos

Hay dos vídeos reales en `data/`. Los tiempos están leídos a ojo.

| | Vídeo 1 | Vídeo 2 |
|---|---|---|
| Formato | 720p, 60 fps, VFR | 4K, 30 fps |
| Cámara | Gira siguiendo a los atletas | Gira siguiendo a los atletas |
| Arranque del receptor | ~4,8 s | ~7,1 s |
| Pase | ~7,0-7,4 s | ~9,6-10,1 s |

Comprobado: el fondo permite calcular el giro de la cámara. Al comparar el movimiento encadenado con
el directo en tramos de 1/3 s, con la imagen a 1280 px de ancho, la diferencia no pasa de 1,1 px en
el vídeo 2. En el vídeo 1 no llega a 1 px con la cámara casi quieta y sube a 6,2 px en el giro más
rápido. Eso mide la coherencia del cálculo, no su error en metros.

Candidatos a marca de salida, sin confirmar: el objeto blanco junto a la valla (vídeo 1) y el amarillo
o el azul junto al seto (vídeo 2).

## 4. Enfoques

Todo automático desde el principio, elegido por el usuario. Los motivos y lo descartado están en D-01
y D-04 de [decisiones.md](../../decisiones.md). Es el enfoque más difícil, y un error de detección
puede pasar inadvertido; por eso la pista se mide y se comprueba antes que el resto (§8).

## 5. Cómo funciona

```
vídeo -> cámara -> pista (píxel a metros) -> atletas -> eventos -> recomendación -> salida
```

Se conserva `video.py`. Los tiempos salen siempre de `InfoVideo.timestamps`, nunca de
`índice / fps`.

### 5.1 Cámara (`camara.py`)

Calcula, para cada fotograma, hacia dónde apunta el móvil. Empareja puntos del fondo entre
fotogramas cercanos, descarta los que caen sobre personas y ajusta una rotación y una focal. Se
supone que quien graba gira desde un punto casi fijo.

- Entrada: fotogramas y máscaras de personas. Salida: rotación, focal y calidad por fotograma.
- Si el emparejamiento falla o la cámara se desplaza, el tramo queda marcado como no fiable.

### 5.2 Pista (`pista.py`)

Convierte un píxel del suelo en coordenadas de pista: `s`, metros a lo largo de la calle desde el
inicio de la zona, y `d`, metros a lo ancho. Se mantiene la convención actual: `s` crece en el
sentido de carrera.

1. Detecta las líneas de calle y las marcas transversales en todos los fotogramas.
2. Ajusta a la vez la posición de la cámara y la forma de la pista: tramos rectos y curvos, con
   calles paralelas de 1,22 m. Las líneas de todo el vídeo cuentan en un único ajuste.
3. Busca en cada calle las marcas de la zona. Por reglamento, la línea central está a 20 m del
   inicio y a 10 m del final.
4. Repite el ajuste obligando a que se cumplan esos 20 y 10 m en las calles donde se ven.

El tercer paso da también el sentido de carrera: el lado de 20 m es el del inicio. Si el giro del móvil
es claro y dice lo contrario, no hay medida.

El vídeo puede ser de cualquiera de las tres postas. No se supone el lugar, ni si la zona está en
curva, en recta o entre las dos, ni el color o la forma de las marcas.

**Cambio del 2026-12-23**: al principio la escala salía solo del ancho de calle. En el vídeo grabado
a unos 15 m, eso daba distancias un 20-40 % largas, porque un error mínimo del horizonte cambia mucho
la escala a lo largo. Para poder comprobar la medida, se ajusta con unas calles y se comprueba con
las demás. Eso detecta que las calles no coinciden, pero no un fallo común a todas. Si no hay marcas
suficientes, no hay medida en metros.

### 5.3 Atletas (`atletas.py`)

YOLO-pose con seguimiento, en el extra `[deteccion]`. La detección se hace a resolución nativa por
recortes, porque en el vídeo 2 los atletas son pequeños.

- **Receptor**: la persona que está parada en una calle y después arranca.
- **El que llega**: quien se acerca corriendo por esa misma calle desde atrás.
- Se ignora al resto. Durante el pase, la identidad se mantiene con la trayectoria y el color de la
  ropa.

La posición en `s` sale del pie de apoyo y se suaviza. De ahí se obtienen las velocidades.

### 5.4 Marca y eventos (`eventos.py`)

- **Arranque del receptor**: primer movimiento sostenido hacia delante, no un balanceo.
- **Pase**: tramo en que la muñeca del que llega y la del receptor coinciden, con el testigo si se
  distingue. Se da como intervalo.
- **Marca**: objeto pequeño o cinta en el suelo, quieto, en la calle o en su borde y antes de la
  zona. Si hay varios candidatos, o ninguno, se dice que la marca no se ha identificado.

### 5.5 Recomendación (`marca.py`)

La pregunta es dónde estaría el que llega cuando el receptor alcanza el punto ideal del pase:

```
cambio = s_llega(t_L) - (L - d_libre)
```

- `L`: punto ideal del pase, 20 m desde el inicio de la zona (vigente en D-08).
- `d_libre`: separación entre ambos en el pase, 1,2 m (D-08).
- `t_L`: instante en que el receptor pasa por `L`. Si el vídeo acaba antes, se extrapola.
- `s_llega(t_L)`: posición del que llega en ese instante, prolongando la velocidad que traía antes
  del pase, porque después frena.

Si el cambio es positivo, el que llega va adelantado y hay que **alejar** la marca para que el
receptor salga antes. Si es negativo, hay que **acercarla**. No hace falta haber detectado la marca.

Ejemplo: `L = 20`, `d_libre = 1,2`. Si al pasar el receptor por 20 m el que llega estaría en 19,3 m,
el cambio es 19,3 - 18,8 = 0,5 m: alejar unos 1,7 pies de 30 cm.

El cálculo supone que el receptor repetirá la misma salida. Por eso:

- **Marca identificada**: se mide el tiempo entre el paso del que llega por la marca y el arranque.
  Si es negativo o mayor de 0,4 s **(propuesta, por ajustar)**, el fallo es de la salida. El programa
  lo dice y recomienda repetir sin mover la marca.
- **Marca no identificada**: da el cambio y avisa de que solo vale si el receptor salió a tiempo.
- **El receptor frena antes del pase**: no hay cifra; como mucho, la dirección (§5.7).

El margen de error combina el de la posición, el de la velocidad y el de medio fotograma en el
arranque. La cifra se redondea a medio pie. El pie vale 30 cm salvo que se indique otro.

### 5.6 Otros datos de la entrega

Van debajo de la recomendación, cada uno con su margen. El que no se pueda medir se omite y se dice.

| Dato | Cómo se mide |
|---|---|
| Tiempo del testigo en la zona | Desde que el que llega cruza el inicio hasta que el receptor cruza el fin |
| Velocidad de cada uno en el pase | Media en 0,3-0,5 s alrededor del pase |
| Velocidad perdida por el que llega | Entre su máximo antes del pase y el momento del pase |
| Punto del pase y metros libres | `s` en el pase y separación entre los dos |
| Reacción del receptor | Desde que el que llega pisa la marca hasta el arranque; exige haberla identificado |
| Aceleración del receptor | Tiempo desde el arranque hasta recorrer 10 y 20 m |
| Duración del pase y tiempo con la mano atrás | Con las muñecas y los codos |

También se guarda una gráfica con la velocidad de los dos a lo largo de la zona. Los intentos fallidos
de pase, mirar atrás y el tipo de pase quedan para más adelante.

### 5.7 Cuándo se da cifra

| Situación | Salida |
|---|---|
| Margen de hasta 1,5 pies **(propuesta)** y cambio mayor que el margen | Cifra con margen |
| Margen de hasta 1,5 pies y cambio que no lo supera | «No muevas la marca» |
| Margen de más de 1,5 pies y cambio mayor que el margen | «Acercar» o «alejar», y el motivo |
| Margen de más de 1,5 pies y cambio que no lo supera | «No concluyente», y el motivo |
| El receptor frena | «Acercar» o «alejar» si el cambio supera el margen; si no, «no concluyente» |
| Pista no medida | Tiempos, y la dirección si la escala por altura la deja clara |
| No se encuentran los dos atletas | Error con el motivo |

Si el receptor frena, su fila manda sobre las cuatro primeras.

Si el cambio no supera su margen, no se sabe ni hacia dónde mover la marca. Con un margen pequeño eso
indica que está casi en su sitio; con uno grande, que el vídeo no permite decidir.

## 6. Salida

`relevos analizar VIDEO [--json] [--pie CM]` imprime la recomendación, los motivos y los avisos, y
guarda junto al vídeo:

- `<nombre>.resultado.json`: medidas, márgenes, eventos y avisos.
- `<nombre>.anotado.mp4`: atletas con su rol, calle, zona, marca, arranque y pase.
- `<nombre>.velocidad.png`: velocidad de los dos a lo largo de la zona.

Los tres archivos quedan en `data/`, que git ignora. Los fallos esperados usan excepciones propias y
código de salida 1, como `ErrorVideo`. Un vídeo por debajo de 50 fps se analiza con aviso y con un
margen mayor.

## 7. Pruebas

- **Sintéticas, en el repo**: una pista dibujada con una cámara virtual que gira, con posiciones
  conocidas. Prueban la cámara, la pista y la recomendación en recta y en curva.
- **Reales, solo en local**: Claude anota a mano, en `data/`, los eventos y varios puntos de cada
  vídeo. Son una referencia de desarrollo y el producto nunca los pide. Estas pruebas se omiten si
  no hay vídeos.
- **Medida externa**: si se conoce la marca usada en algún intento, se compara con la detectada. Es
  la única comprobación del todo independiente, así que conviene apuntarla en próximas grabaciones.

## 8. Orden de trabajo

1. **Cámara y pista.** Va primero porque es lo más incierto. Se da por buena si, en los dos vídeos,
   la zona mide 30 m con un error de hasta 0,3 m y las marcas reservadas para comprobar quedan a
   menos de 0,3 m de su sitio.
   **Si no se consigue, se para** y se decide con el usuario antes de seguir.
2. **Atletas.** Los dos seguidos sin cambios de identidad en ambos vídeos, comprobado en el vídeo
   anotado.
3. **Marca y eventos.** Arranque a 2 fotogramas o menos de la referencia anotada.
4. **Recomendación y `relevos analizar`.**

Dos vídeos no bastan para afirmar que funciona con cualquiera. Los que se añadan se usan primero como
prueba, antes de ajustar nada con ellos.

## 9. Cambios en el proyecto

Se aplican con la #52.

- **Issues que se cierran**: #5, #8, #9, #10, #11, #12, #13, #14, #15, #16 y #27.
- **Issues que se reescriben**: #7, #17, #18, #19, #21, #22, #23, #24, #25 y #26.
- **Issues que se aplazan**: #20, #28, #29 y #30.
