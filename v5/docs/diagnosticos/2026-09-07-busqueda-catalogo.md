# Búsqueda: transcript Atos, Kia K-2.7 y Twingo

## Evidencia y límites

Se consultaron el servicio `chatbot-odoo-v5`, sus registros y el inventario antes
de corregir la implementación. La revisión de partida fue `00079-6lb`.
La API de analítica devolvió cero conversaciones. Los registros confirman
`Almacén de eventos activo: memoria` y un reinicio a las 06:31 UTC. No se
recuperaron las llamadas originales del modelo; por tanto, el transcript del
usuario no se presenta como una traza recuperada.

El inventario contiene 49.454 productos. Se verificaron los nombres y
referencias exactos del tapizado (`81750 05500LM`), tapizado derecho
(`85740 05060LM`), bomba auxiliar (`0K60E 41920`) y boceles de estribo del Twingo
(`8200190304`, `8200190306`). Las columnas de modelo estaban vacías en estas
filas: el filtro debe reconocer el vehículo escrito en el nombre.

La carpeta de trabajo estaba seis commits por detrás de
`worktree-sustitucion-gti` (`7b1d9c10`). Se incorporaron sus cambios de código y
pruebas para conservar el arreglo de la correa y las correcciones del cierre.

## Causas reproducidas

1. El puntaje por cobertura empataba nombres completos y variantes; el stock
   desempató a favor de otra pieza. La selección exacta ahora tiene prioridad.
2. El filtro toleraba piezas distintas cuando había menos de tres coincidencias
   de tipo. Pedir tapizado podía incluir una tapa de baúl.
3. El inferidor no reconocía K-2.7 y el filtro descartaba la K por ser un token
   corto, permitiendo otros vehículos de motor 2.7.
4. El agente podía repreguntar un modelo ya recibido. Las respuestas claras a
   una pregunta pendiente ahora completan la consulta con el último repuesto
   solicitado. Un cambio de pieza no hereda el vehículo anterior.
5. En el catálogo completo, referencias de varios proveedores de una misma
   bomba principal desplazaban a la auxiliar. Se priorizan variantes distintas
   cuando tienen igual relevancia, sin eliminar proveedores.
6. Compartir el tipo «bocel» tampoco bastaba: entraban boceles de bomper para
   una consulta de estribo. Se prefieren descripciones completas a parciales.

## Verificación

La reproducción inicial dio `7 failed, 1 passed`, también sobre la base que
incluía el arreglo de la correa. Las regresiones quedaron en
`api/tests/test_transcript_atos_kia.py` y en la suite de catálogo por vehículo.

```bash
.venv/bin/python -m pytest -q api/tests/test_transcript_atos_kia.py
.venv/bin/python -m pytest -q
```

La suite completa pasó con 458 pruebas. Se reprodujeron además los turnos en
un backend local cargado mediante una lectura del inventario real. El proveedor
de IA de esa reproducción era simulado: preguntaba el modelo cuando faltaba,
mientras que las búsquedas y sus respuestas se ejecutaban con el código real.
No se enviaron mensajes a clientes ni se crearon pedidos con esa reproducción.
Sus precios son de lista: no se aplicó la ficha comercial de Juan.

No se pudo atribuir el texto cortado del transcript al proveedor o al canal
sin los eventos originales. Las respuestas directas verificadas se construyen
completas a partir del catálogo, sin generación de texto del modelo.

## Empaquetado

El primer archivo temporal de Cloud Build incluyó `.env` y `credentials.json`
porque la ruta relativa de `.gcloudignore` no se resolvió contra el directorio
esperado. La imagen los excluyó mediante `.dockerignore`. Se eliminó ese objeto
temporal de Cloud Storage y se reconstruyó desde un paquete de 59 archivos,
usando la ruta absoluta de exclusiones. Los originales locales se conservan y
permiten reconstruir el paquete. `desplegar.sh` incorpora esa ruta absoluta.

## Publicación

Build limpio: `1549fe23-169a-47f2-8a98-e191f37424a5` (SUCCESS).
Se activó `chatbot-odoo-v5-00080-65l` con el 100 % del tráfico, conservando las
variables de entorno y el máximo de una instancia. `/health` respondió 200 y
la lectura del inventario confirmó las 49.454 referencias y el tapizado exacto.
La consulta de errores de la nueva revisión no devolvió registros en el chequeo
posterior al despliegue. No se realizó una conversación con un cliente real.
