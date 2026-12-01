# Leer una captura con Clef (ejemplo mínimo)

Este repo es un ejemplo didáctico: un script corto que toma una o varias capturas, se las pasa a Clef (el modelo de decisión de Cloudflare, que corre en Workers AI) y guarda en un CSV la opción que gana y su probabilidad.

No es el pipeline del estudio de Black Friday de Cacerola. Las preguntas de acá son un recorte de tres, para que veas el formato. En el estudio las preguntas van fijas para todas las marcas y no las publicamos todavía en este ejemplo.

Licencia MIT. Nada se publica en GitHub hasta que haya un OK explícito.

## Qué hace

1. Lee una imagen local (PNG, JPEG o WebP). Si le pasas una URL http(s), el script la descarga y la convierte a base64. Clef no acepta URLs remotas: eso está en la ficha del modelo, las imágenes van embebidas.
2. Llama a `@cf/cloudflare/clef` por la API REST de Workers AI, con tres preguntas cerradas:
   - `descuento_arriba` (noul, sí/no): ¿se ve un descuento arriba, sin bajar?
   - `cuenta_regresiva` (noul, sí/no): ¿hay una cuenta regresiva visible?
   - `destino_boton` (choice): ¿el botón parece llevar a un producto, a una campaña, a una categoría, o no se ve?
3. Escribe un CSV, una fila por imagen, con la opción ganadora y su probabilidad.

Clef no escribe texto libre. Recibe el estado, las imágenes y las preguntas tipadas, y devuelve una probabilidad por cada opción. Por eso calza con una planilla.

## Cómo correrlo (5 pasos)

Necesitas Python 3.9 o más nuevo. El script solo usa la librería estándar, no hay que instalar paquetes.

1. Clona este repo y entra a la carpeta.
2. Crea un token en Cloudflare: dashboard, Workers AI, Use REST API. El token necesita permiso de Workers AI. Copia también tu Account ID.
3. Exporta las credenciales en la terminal, nunca en el código:

```bash
export CLOUDFLARE_ACCOUNT_ID="tu-account-id"
export CLOUDFLARE_API_TOKEN="tu-token"
```

   El ejemplo oficial en Python de la ficha de Clef usa el nombre `CLOUDFLARE_AUTH_TOKEN`. El script acepta los dos, con preferencia por `CLOUDFLARE_API_TOKEN`.

4. Corre el script con una o más imágenes:

```bash
python3 leer_capturas.py fixtures/ejemplo-landing.png --salida salida.csv
python3 leer_capturas.py foto1.png foto2.jpg --salida salida.csv
```

5. Abre el CSV. Cada fila es una imagen.

Para ver el formato sin gastar una llamada ni tener credenciales:

```bash
python3 leer_capturas.py --help
python3 leer_capturas.py --self-test
python3 leer_capturas.py --dry-run fixtures/ejemplo-landing.png --salida ejemplos/salida-ejemplo.csv
```

`--dry-run` no llama a Clef. Reutiliza `fixtures/respuesta-ejemplo.json`, que es una salida ilustrativa.

## Cómo se ve la planilla

Esta fila salió de `--dry-run` con la imagen sintética y la respuesta ilustrativa. No es una corrida real de Clef ni un dato del estudio.

```text
archivo,descuento_arriba,descuento_arriba_prob,descuento_arriba_noul,cuenta_regresiva,cuenta_regresiva_prob,cuenta_regresiva_noul,destino_boton,destino_boton_prob,destino_boton_confianza
fixtures/ejemplo-landing.png,si,0.9300,0.9300,si,0.8100,0.8100,campana,0.7100,0.6200
```

Cómo leerla:

- En las preguntas sí/no (`noul`), Clef devuelve solo la probabilidad de que la respuesta sea sí, un número entre 0 y 1. No devuelve "sí" ni "no". El script anota `si` si esa probabilidad es 0.5 o más, y `no` si es menor. Esa regla del 0.5 es nuestra, no de Cloudflare. El campo `_noul` guarda el número original.
- En `destino_boton`, `campana` es la opción de mayor probabilidad (0.71). `destino_boton_confianza` es el `confidence` que devuelve Clef. Según la documentación, sale de la forma de la distribución, no es una verificación independiente.

La imagen de `fixtures/ejemplo-landing.png` también es sintética: un hero inventado a 1440×810, con un "hasta 50%", un contador falso y un botón que dice "Ver la campaña". No es una captura del estudio ni de una marca real.

## Límites y letra chica (todo sale de la documentación de Cloudflare)

- Modelo: `@cf/cloudflare/clef` (27B, multimodal). En el cuerpo de la petición hay que mandar además `"model": "clef"`.
- Endpoint: `POST https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/@cf/cloudflare/clef`, con `Authorization: Bearer {token}`.
- Imágenes: hasta 4 por llamada, PNG, JPEG o WebP, embebidas. Tope de 4 MiB y 16 megapíxeles cada una, 8 MiB en total decodificadas, y 13 MiB el cuerpo de la petición. Este ejemplo manda una imagen por llamada, para que cada fila del CSV sea una captura.
- Preguntas: entre 1 y 64 por llamada, de tipo `noul`, `choice` o `score`.
- La guía REST de Workers AI envuelve la salida del modelo en `{ "result": {...}, "success": true, "errors": [], "messages": [] }`. El script lee `result`.
- Clef se puede equivocar. Una respuesta bien tipada no es una respuesta correcta. Antes de usarlo en serio, pruébalo con capturas que tú ya hayas etiquetado.
- Este script no captura bibliotecas de anuncios ni landings. Solo lee imágenes que tú ya tienes.

## Qué no está verificado acá

No corrí el script contra la API real de Workers AI (no hay credenciales en este ejemplo). El parseo está armado con los esquemas publicados y con la envoltura de la guía REST. Si al correrlo de verdad la respuesta viniera en otra forma, habría que ajustar `llamar_clef`.

Tampoco documenté acá el precio de Workers AI: mira la página de precios de Cloudflare, porque cambia.

## Fuentes

- Ficha del modelo: https://developers.cloudflare.com/workers-ai/models/clef/
- Esquema de entrada: https://developers.cloudflare.com/workers-ai/models/clef/schema-input.json
- Esquema de salida: https://developers.cloudflare.com/workers-ai/models/clef/schema-output.json
- Guía REST de Workers AI: https://developers.cloudflare.com/workers-ai/get-started/rest-api/
- Conceptos de los modelos de decisión: https://developers.cloudflare.com/workers-ai/concepts/decision-models/
- Anuncio: https://blog.cloudflare.com/clef-decision-models/
