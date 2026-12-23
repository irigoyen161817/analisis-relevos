# Cómo grabar

`relevos` está pensado para vídeos normales de una entrega de 4x100, grabados con el móvil en la mano
y sin preparar la pista. Estos consejos no son obligatorios, pero mejoran la medida.

## 1. Al grabar

- **Gira, no camines.** Quédate en un punto y sigue a los atletas girando el móvil. El programa mide a
  partir de ese giro.
- **Que se vea el suelo.** Hacen falta las líneas de las calles y, si se puede, el inicio y el fin de
  la zona. De ahí salen los metros.
- **Empieza antes de que arranque el receptor** y sigue hasta que los dos salgan de la zona.
- **Que se vea al que llega** cuando pasa por la marca, además del receptor.
- No uses el zoom durante el vídeo ni cambies de lente.
- En horizontal, y mejor con el sol a la espalda o de lado.
- Desde un sitio algo elevado, como las primeras filas de la grada, se mide mejor que a ras de pista.
  No subas a más de 8 m sobre la pista: el programa no busca alturas mayores.

## 2. Ajustes del iPhone

En **Ajustes → Cámara → Grabar vídeo**:

| Ajuste | Valor | Por qué |
|---|---|---|
| Resolución | 4K o 1080p, a **60 fps** | A 30 fps el que llega avanza cerca de un pie por fotograma |
| FPS automáticos | Desactivado | Si no, baja a 30 fps con poca luz |
| Bloquear cámara | Activado | Evita que cambie de lente durante el vídeo |
| Modo Acción | Desactivado | Deforma la imagen al estabilizarla |

## 3. Pasar el vídeo al ordenador

1. Usa el archivo original: por cable, con *Ajustes → Fotos → Transferir a Mac o PC → Mantener
   originales*. WhatsApp y otras aplicaciones lo recomprimen y pueden cambiar los fps.
2. Guárdalo en `data/`, que no se sube al repositorio.
3. Compruébalo con `relevos info data/IMG_1202.MOV`.

Si recuerdas a cuántos pies estaba la marca, apúntalo aparte: el programa no lo necesita, pero sirve
para comprobar si acierta.

Para dar el resultado en pies del atleta hace falta la longitud de su pie. Sin ella se usan pies de
30 cm. Se indicará con `--pie` al usar `relevos analizar`, que aún no existe. El programa no sabe quién
es cada atleta; para no volver a medirlos, apunta sus pies en `data/atletas.csv`
([plantilla](plantillas/atletas.csv)).

## 4. Privacidad

- En el repositorio solo hay plantillas vacías y ejemplos con alias (ATL1, ATL2…).
- Los vídeos y, si se usan, los nombres reales se guardan solo en `data/`, que no se sube.
- Antes de grabar, pide **consentimiento** a cada atleta (a sus padres o tutores si es menor).
  Cuéntale que los vídeos solo se usan para analizar las entregas y que no se publican.
- Si un atleta lo pide, se borran sus vídeos y sus resultados.
