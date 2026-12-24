# Medir la zona con el plano de una pista conocida

Estado: aprobado el 2026-12-24. Paso 1 del §8 cumplido; el paso 2, solo en parte (§3.3).

Amplía el §5.2 del [diseño general](2026-12-23-analisis-automatico-design.md). Las líneas marcadas con
**(propuesta)** no las ha pedido el usuario: son decisiones de diseño que puede cambiar.

## 1. Qué se quiere y por qué

Todos los vídeos se graban en la misma pista. El usuario pide usar su forma real para que el programa
deje de equivocarse al deducirla de las líneas, y basarla en planos oficiales además de en fotos.

Hoy el programa deduce a la vez la cámara y la forma de la pista. Cuando la cámara está mal calculada,
el ajuste lo compensa inventando rectas y curvas. Con la forma fija, ese error queda a la vista y se
puede corregir en la cámara.

## 2. Alcance

**Objetivos**

- Medir la zona en los vídeos de una pista conocida, incluidos el 5 y el 6, que hoy no dan medida.
- Reconocer la pista sin preguntar nada.
- Saber en qué posta y en qué calles está la zona.
- Mantener el método actual para cualquier otra pista.

**Fuera de este diseño**: elegir la calle de los atletas (#22), una herramienta para medir pistas nuevas
y reconocer el lugar por los edificios.

**Sería un fracaso** encajar el plano en una pista que no es la suya y dar metros con apariencia de
fiables.

## 3. Qué se sabe

### 3.1 La pista

| | Ortofoto del IGN | Plano de un proyecto de 2024 |
|---|---|---|
| Radio del borde interior | 36,1 m | 36,50 m |
| Longitud de las rectas | 85,5 m | 84,4 m |
| Vuelta, a 30 cm del borde | 399,8 m | 400,0 m |

- Las curvas son semicírculos y hay ocho calles de 1,22 m.
- El plano no lleva cotas de la pista. Sus medidas son las de la pista estándar, así que puede ser un
  dibujo de catálogo. Puestas sobre la ortofoto, dejan las rectas unos 40 cm fuera de sitio.
- **(propuesta)** Se empieza con las de la ortofoto. Lo decide una cinta métrica: entre los bordes
  interiores de las dos rectas habrá unos 72,2 m si vale la ortofoto y 73,0 m si vale el plano.

### 3.2 El vídeo 6

Pruebas hechas con scripts sueltos, fuera del repo:

- El método actual falla antes de llegar a la zona. Da un giro total de 97,8° y mete un tramo recto de
  unos 4 m en plena curva.
- Con la forma fija, y ajustando juntos las líneas, los puntos del suelo y los del fondo, el giro queda
  entre 92 y 93° y la lente sale con distorsión (coeficiente cercano a -0,04).
- El fondo por sí solo no basta: al emparejar fotogramas, varias mezclas de focal y distorsión encajan
  igual de bien y dan giros que difieren hasta un 10 %.
- Las líneas tampoco dicen en qué punto de la curva se graba. Con 2° de diferencia, el encaje es el
  mismo.
- Las marcas de la primera posta, calculadas solo con el plano y el reglamento, caen a unos 30 cm de las
  que se ven en las calles 1 a 6, medido a ojo. La posición en la curva se tomó de dos rayas que se ven
  también en la ortofoto.
- Las marcas solas no dan el número de calle. De una calle a la siguiente se adelantan 3,8 m, así que contar
  una de más y desplazar todo 3,8 m las explica igual. Hace falta ver el borde de la pista o el final de la
  curva.

**Resultado del paso 1**: al contar bien las calles, el ajuste había caído en un mínimo local, con 0,43 de
acierto en las líneas. Partiendo de una solución buena sube a 0,65. Con la posición a lo largo de la curva
ajustada a las marcas, las nueve nítidas que da `buscar_marcas` quedan a 0,15 m o menos de su sitio, en siete
calles. Hay otra a 0,50 m, muy débil (3,2), que no cuenta como nítida. Con las medidas del plano, el peor
fallo es de 0,24 m: el vídeo no basta para decidir entre las dos.

La cuenta con una calle más explica las mismas nueve, como se esperaba. Las otras dos postas explican seis.

### 3.3 Los seis vídeos

Con un script que solo recibe el vídeo y el plano. El fallo es la distancia de cada marca a su sitio.

| Vídeo | Posta | Marcas que casan | Sin casar | Mayor fallo | Calle de los atletas |
|---|---|---|---|---|---|
| 1 | 1.ª | 8 | 3 | 0,08 m | 0,06 m |
| 3 | 1.ª | 11 | 8 | 0,13 m | 0,04 m |
| 4 | 1.ª | 11 | 8 | 0,15 m | 0,12 m |
| 6 | 1.ª | 6 | 1 | 0,05 m | sin anotar |
| 2 | 2.ª | 11 | 14 | 0,51 m | no vale: cuenta una calle de menos |
| 5 | 3.ª | 3 | 12 | 0,29 m | no vale: la cámara queda mal ajustada |

- **Paso 2**: lo cumplen el 1, el 3 y el 4. El 2, no, y se queda con el método actual.
- La cámara se desplaza unos 30 cm en el vídeo 3. Sin tenerlo en cuenta, las distancias salían un 2,5 %
  cortas.
- La distorsión ronda -0,03 en los vídeos a 720p que encajan. En el 2, a 4K, sale cerca de -0,06.
- Las amarillas son el inicio y el final, y la blanca, el centro. Sin mirar el color, el vídeo 5 confundía
  unas con otras.
- La cuenta de calles sale de las líneas que se ven a cada lado. Sin eso, el vídeo 1 tomaba como marcas
  cosas de la valla.

Estos cambios se han hecho mirando los seis vídeos, así que la tabla no es una prueba independiente. Hace falta
algún vídeo nuevo.

## 4. Enfoques

- **A. Pista conocida, con el método actual como alternativa. Elegido por el usuario.** Sirve para
  cualquier vídeo y mejora los de casa. Obliga a mantener dos caminos.
- **B. Solo la pista conocida.** Más simple, pero no mediría nada en una competición fuera.
- **C. Seguir mejorando la búsqueda genérica.** No depende del lugar, pero la forma y la cámara se siguen
  compensando entre sí, que es la causa del fallo del vídeo 6.

## 5. Cómo funciona

```
giro inicial (camara.py)
  -> por cada pista conocida: encajar el plano
       si pasa el control -> zona en metros
  -> si ninguna lo pasa: método actual
```

### 5.1 El archivo de la pista

Un JSON por pista, en una carpeta `pistas/` junto al vídeo o en cualquiera de las que lo contienen. Con
los vídeos en `data/`, es `data/pistas/`, que git ignora.

```json
{"alias": "PISTA1", "radio": 36.1, "recta": 85.5, "calles": 8, "ancho_calle": 1.22,
 "meta": 0.0, "colores": {"inicio": "amarillo", "centro": "blanco", "fin": "amarillo"},
 "origen": "ortofoto"}
```

- `radio` es el del borde interior y `meta`, los metros desde el comienzo de la primera curva hasta la
  línea de meta, en el sentido de carrera.
- El repo es público, así que en el código, los tests y la documentación solo aparece el alias.
- El archivo se prepara una vez por pista, no por sesión, y no contradice D-05.
- Sin carpeta `pistas/`, el programa se comporta como ahora.

### 5.2 Dónde está cada marca

La línea central de cada zona está a 300, 200 y 100 m de la meta, medidos por la propia calle: a 30 cm
del borde en la calle 1 y a 20 cm de la línea interior en las demás. El inicio queda 20 m antes y el
final, 10 m después. Con eso, `marcas_de_zona(calle, posta)` da la posición de las 72 marcas de una pista
de ocho calles.

Siempre se corre en sentido antihorario. El sentido sale del plano y deja de depender del giro del
móvil o de cuál es el lado de 20 m.

### 5.3 Encajar el plano (`encaje.py`, nuevo)

Se ajustan a la vez:

- La altura y la posición de la cámara, con el arco que describe el brazo.
- Una focal y un coeficiente de distorsión para todo el vídeo.
- La orientación de cada fotograma clave, partiendo del giro que da `camara.py`, y un desplazamiento pequeño y
  suave de quien graba.
- La caída lateral de la pista, sujeta al valor típico que ya usa `pista.py`.

La forma de la pista no se ajusta. Cuentan tres cosas: que las líneas detectadas caigan sobre líneas del
plano, que un mismo punto del suelo no se mueva entre fotogramas y que los puntos lejanos solo giren.

Quedan por decidir la posta, el número de la primera calle visible, si se graba desde dentro o desde
fuera y la posición a lo largo de la pista. Se resuelven por hipótesis:

1. Encajar las líneas desde varios puntos de partida, repartidos por la curva y la recta, y con la
   cámara dentro y fuera. Al probar otra cuenta de calles se parte del mejor encaje y se cambia el radio
   poco a poco: si se empieza de cero, las líneas se confunden con las de al lado.
2. En cada encaje bueno, contar las líneas que se ven a cada lado, para limitar los números de calle posibles,
   y buscar marcas entre ellas con `buscar_marcas`.
3. Probar cada posta y cada número de calle, casando cada marca solo con las de su color, y quedarse con lo que
   explique más marcas. Basta con comparar posiciones, sin repetir el ajuste.
4. Repetir el ajuste con las marcas reconocidas.

El número de calle se decide con el borde interior o exterior, si se ve, y con el final de la curva. Si aun
así quedan dos cuentas posibles que ponen la zona en el mismo sitio de la imagen, se da la medida y se avisa
de que el número de calle no es seguro. Si la zona cambia de sitio, no hay medida con el plano. Tampoco la
hay si no se ven marcas suficientes: las líneas solas no fijan la posición.

El resultado se devuelve como `PistaMedida` y `Zona`, en las mismas coordenadas `u` y `v` que ahora. Así
`dibujo.py`, la CLI y las fases siguientes no distinguen de qué método viene.

### 5.4 Marcas borrosas

Aplazado. La idea era buscar otra vez, con un umbral menor, alrededor de cada sitio previsto. Con la cámara bien
ajustada no ha hecho falta: `buscar_marcas` ya encuentra finales en los vídeos 3 y 4.

### 5.5 Cuándo se acepta

1. Cada calle con marcas nítidas se aparta del ajuste y se mide con las demás, como en D-04. Vale si sus
   marcas quedan a 0,3 m o menos de donde las pone el plano.
2. Hacen falta tres calles con marcas nítidas y que cumplan más de la mitad **(propuesta)**.
3. Tienen que casar más marcas de las que quedan sin casar **(propuesta)**. Sin esto, el vídeo 5 pasaría con
   solo tres de quince.
4. Si no se cumple todo, se descarta el plano y se usa el método actual, con un aviso.

Este control es más exigente que el actual. Hoy solo se comprueba que las calles coincidan entre sí; con el
plano, cada marca tiene un sitio fijado de antemano.

Las demás calles también se dan, porque su posición la fija el plano, con un aviso si no se han podido
comprobar.

### 5.6 La salida

`relevos pista` añade la pista usada (alias o «desconocida»), la posta y la calle contada desde dentro. Con
el método actual la calle 1 seguiría siendo la más cercana a la cámara; para no mezclar las dos cuentas,
el JSON lleva un campo `numeracion` con `pista` o `camara`. Si el número no es seguro, se usa `camara`.

## 6. Qué se reutiliza

| Módulo | Cambio |
|---|---|
| `conocidas.py` (nuevo) | Leer y validar los JSON, forma de la pista y posición de las marcas |
| `encaje.py` (nuevo) | Cámara de cada fotograma con la forma fija |
| `hipotesis.py` (nuevo) | Posta, número de calle, posición y control |
| `medida.py` (nuevo) | `medir_video`: primero los planos y después el método actual |
| `geometria.py` | `Camara` admite distorsión; con 0 se comporta como ahora |
| `zona.py`, `pista.py` | Siguen siendo el método alternativo; se separa lo que comparten los dos |
| `cli.py` | Mostrar los campos nuevos |

## 7. Pruebas

**Sintéticas, en el repo**

- Las marcas calculadas para una pista estándar coinciden con cuentas hechas a mano.
- Una cámara con distorsión y brazo, en curva, en recta y en el paso entre las dos, desde dentro y desde
  fuera: el encaje recupera la zona con menos de 0,1 m de error.
- Un vídeo de una pista con otro radio no se acepta como conocida.
- Marcas de una sola calle, o ninguna: no hay medida con el plano.
- Sin el borde ni el final de la curva a la vista: hay zona y aviso de que el número de calle no es seguro.
- Sin carpeta `pistas/`, los resultados son los de ahora.

**Reales, solo en local**

- Los seis vídeos, con las marcas ya anotadas y las del vídeo 6, que hay que anotar.
- El 6 ha servido para diseñar esto. Los demás se usan como prueba antes de ajustar nada con ellos.

## 8. Orden de trabajo

1. **Aclarar el ajuste del vídeo 6** con las calles bien contadas, todavía con scripts. Tiene que dejar las
   líneas tan bien encajadas como antes y las marcas nítidas a 0,3 m o menos.
   **Si no se consigue, se para** y se decide con el usuario.
2. **Probar el mismo script en los vídeos 1 a 5.** Se sigue si los cuatro que ya se miden no empeoran más
   de 0,05 m en la calle de los atletas **(propuesta)**.
3. `conocidas.py`, con sus tests.
4. `geometria.py` y `camara.py`: distorsión y parejas.
5. `encaje.py`: ajuste, hipótesis y control.
6. `medida.py` y la salida.

Los pasos 1 y 2 se hacen antes de escribir código definitivo porque todo depende de ellos.

El código parte de lo que hay en las PR 62, 64 y 66, así que espera a que se integren. El objetivo es no
pasar de los 2-4 minutos por vídeo actuales.

## 9. Cambios en las decisiones

Al aprobarse, en `docs/decisiones.md`:

- **D-01**: se mantiene. Sigue valiendo cualquier vídeo y no se pide nada al usuario.
- **D-02**: la cámara lleva distorsión cuando hay plano.
- **D-04**: «no se supone el lugar» pasa a «si el plano de una pista conocida encaja, se usa; si no, no se
  supone el lugar».
- **D-12, nueva**: pistas conocidas, con el motivo y lo descartado (B y C).
- **Preguntas abiertas**: las medidas reales de la pista. La distorsión explica también el tramo cerrado de
  los vídeos 3 y 4, comprobado al cerrar la #61.

## 10. Riesgos

- **Las medidas de la pista.** Un 1 % en el radio son hasta 20 cm en los 20 m de la zona. Se cambian en el
  JSON, sin tocar el código.
- **La distorsión de otros móviles.** Solo se ha visto en el vídeo 6. Se ajusta en cada vídeo.
- **Repintados.** Si las marcas cambian de sitio, el control rechaza el plano y se vuelve al método actual.
