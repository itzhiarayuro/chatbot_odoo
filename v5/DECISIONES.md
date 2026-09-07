# Por qué está diseñado así

No hace falta leer esto para trabajar. Ábrelo cuando vayas a cambiar algo de
estas piezas y quieras saber qué problema resolvía.

---

## El origen: la demo que se cayó

El bot v2 llevaba días funcionando. En una presentación empezó a responder
*"Hubo un problema procesando tu solicitud"* una y otra vez. El error real, de Groq:

```
Bad request - please check your parameters
Failed to call a function. Please adjust your prompt. See 'failed_generation'
```

Cuatro causas, no una:

1. **Un solo proveedor de IA.** Si Groq falla, no hay a dónde ir.
2. **La memoria se envenenaba sola.** n8n guardaba el JSON de la llamada a
   herramienta (`[{"name":"consultar_stock",...,"type":"tool_call"}]`) como si
   fuera texto que el asistente había *dicho*. El modelo lo leía en el historial,
   aprendía a imitar ese formato como texto plano, y producía llamadas
   malformadas. Eso es literalmente lo que significa `failed_generation`.
3. **`consultar_stock` no filtraba.** Pedías "balatas" y devolvía las 5
   referencias del catálogo. Por eso el bot contestaba *"no tengo más balatas"*
   justo después de recibir una lista con filtros y bujías.
4. **El catálogo entero se repetía cada turno** y se quedaba 15 turnos en
   memoria. El prompt se inflaba y con él la probabilidad de error.

Y sonaba a robot: el mismo saludo textual tres veces, *"¿En qué puedo ayudarte
hoy?"* seis veces, el catálogo volcado en viñetas dos veces.

---

## Rotación de IA — `ia/rotador.py`

Todos los proveedores hablan el protocolo de OpenAI, así que es un solo cliente
cambiando `base_url`. Añadir uno es una entrada en `CATALOGO_PROVEEDORES`.

Estrategia, en orden:

1. Falla el proveedor → pasa al siguiente sin que el cliente lo note.
2. `429`, `5xx` o timeout → rota de una.
3. `400 failed_generation` → **un intento de reparación** en el mismo proveedor,
   inyectando una nota que corrige el formato, y luego rota.
4. Si todos fallan con herramientas → último intento **sin herramientas**. Un bot
   que responde de palabra es mejor que uno que dice "hubo un problema".
5. Si aun así nada → frase de emergencia de `persona.py`. Nunca un error crudo.

**Circuit breaker:** 3 fallos seguidos y ese proveedor queda fuera 120 s. El
castigo se multiplica según el tipo de fallo (un 429 castiga distinto que un 500).

Cada intento se registra con proveedor, latencia y error → trazabilidad.

### Presupuesto total de la rotación — `Config.ia_presupuesto_total_s`

Lo de arriba tiene un techo por LLAMADA (`ia_timeout_s`, 30 s), pero no tenía
techo para TODA la rotación. n8n espera como máximo 60 s por `/chat`
(`n8n/v2/01 — Canal de entrada.json`). Con varios proveedores en `IA_ORDEN`
más el reintento de reparación y el último intento sin herramientas, el
peor caso superaba esos 60 s con holgura: n8n se rendía y no le llegaba
nada al cliente, aunque el backend sí terminara componiendo una respuesta
— demasiado tarde. Reproducido y corregido el 2026-09-07 (ver
`docs/diagnosticos/2026-09-07-presupuesto-ia-n8n.md`): un cliente preguntó
por una balata, confirmó con "Sí" y se quedó sin respuesta.

`ia_presupuesto_total_s` (default 40 s) acota TODA la función
`Rotador.completar()`: se corta antes de empezar una llamada nueva (nunca a
mitad de una) y cada llamada se acota al tiempo que queda del presupuesto.
Detalle de httpx: `timeout=None` explícito significa "sin timeout"
(infinito), no "usa el del cliente" — el código nunca pasa `None`, usa el
centinela `httpx.USE_CLIENT_DEFAULT`.

## Memoria — `ia/agente.py`

`MemoriaConversaciones` guarda **solo `role` + `content` de texto**. Los
`tool_calls` y sus resultados viven únicamente dentro del turno en curso, en su
campo propio del mensaje. Nunca serializados en `content`.

Esto hace imposible por construcción el envenenamiento del punto 2.

El estado real (carrito, pedidos, envíos) **no depende de que el modelo se
acuerde**: se relee del backend cada turno y se inyecta en el mensaje de sistema.
Si se pierde la memoria, no se pierde nada.

Se poda por pares usuario/asistente para no cortar un intercambio a la mitad.

`aperturas_recientes()` devuelve las primeras líneas de las últimas respuestas y
se inyectan como "ya dijiste esto, no lo repitas". Es lo que mata la repetición.

## Validación de herramientas

Los argumentos se validan con Pydantic. Si vienen mal, el error **vuelve al
modelo como mensaje `tool`** para que se corrija solo, en vez de tumbar la
ejecución. Una herramienta que revienta tampoco tumba el chat: se captura y se
devuelve el error al modelo.

## Búsqueda — `herramientas/catalogo.py`

La lógica de búsqueda está en Python y usa RapidFuzz (`Indel`) para comparar
texto. Primero se aplican los filtros de vehículo; una referencia o un nombre
completo coincidente tiene prioridad sobre la búsqueda difusa. Si hay varias
referencias con ese mismo nombre se conservan como opciones de proveedor.

Para consultas descriptivas se consideran el tipo de pieza y sus complementos:
si hay coincidencias que cubren todos los términos (incluidos sus sinónimos),
no se ofrecen coincidencias parciales como un bocel de bomper para un estribo.
Entre resultados de igual relevancia se muestran nombres distintos antes de
repetir proveedores del mismo producto. Umbral difuso 0.34, máximo 5 resultados.

Las respuestas inequívocas al modelo pendiente (como «atos» o «k 2.7») y las
selecciones por nombre exacto ejecutan la consulta directamente. Los casos con
cantidades, negaciones o varias piezas continúan por el agente conversacional.
No se ha añadido un índice de embeddings: la recuperación semántica puede
complementar las descripciones libres, pero debe mantener estos filtros y leer
precio y disponibilidad del backend actual.

`comprometido()` calcula lo ya reservado en pedidos activos.
`productos_disponibles()` = `stock_real` − comprometido. Nunca se guarda en la
hoja, para que no quede desactualizado.

## Carrito — `herramientas/carrito.py`

`qty` es la cantidad **total deseada**, no un incremento. Si el cliente tenía 2 y
pide una más, el modelo manda 3. Ambigüedad menos, errores menos.

Valida disponibilidad antes de agregar y responde con el número real que hay.

## Pedidos — `herramientas/pedidos.py`

El stock se recalcula **justo antes de escribir**. v2 comprobaba que la
referencia existiera pero nunca que hubiera existencias: con un cliente no se
nota, con dos a la vez se vende dos veces lo mismo.

Si no alcanza, el pedido se rechaza con el detalle exacto de qué faltó, para que
el asesor pueda ofrecer ajustar cantidades.

El carrito se vacía al convertirse en pedido, para que no se pida doble.

## Facturación — `ciclo.py`

`FACTURACION=pdf` → motor propio. `FACTURACION=externo` → se llama al servicio
del cliente (Siigo, Alegra, Factus, Odoo de pago) con este contrato:

```
POST {FACTURA_EXTERNA_URL}
→ {"numero": "FV-123", "pdf_base64": "..."}
```

Si el servicio externo falla, **se emite la factura propia igual**. Que el
proveedor del cliente se caiga no puede dejar una venta sin soporte.

El resto del flujo no se entera: pago, envío y mensajes siguen idénticos.

## PDF — `documentos/pdf.py`

PDF 1.4 escrito a mano, sin dependencias. Helvetica + WinAnsiEncoding, que cubre
todo el español. Multipágina a 32 líneas por página.

Sin librerías = sin conflictos de versiones en el contenedor y arranque más rápido.

## Logística — `logistica/simulador.py`

Odoo gratis no trae Inventario, así que el envío se simula.

Dos propiedades que lo hacen fiable:

- Los estados salen del **tiempo transcurrido**, no de un contador en memoria. Si
  el servicio se durmió y se perdieron ticks, el siguiente se pone al día solo.
- Cada estado se avisa **una sola vez** (`estado_notificado`), así que repetir un
  tick no llena el chat de duplicados.

| Avance | Estado | Mensaje |
|---|---|---|
| 0 % | `CONFIRMADO` | "Pago confirmado, ya lo estamos alistando" |
| 10 % | `PREPARANDO` | "Está en alistamiento" |
| 25 % | `EN_RUTA` | "Salió de bodega, llega en ~X min" + mapa |
| 75 % | `CERCA` | "Ya casi, faltan X min" |
| 100 % | `ENTREGADO_PENDIENTE` | "¿Me confirma que lo recibió?" |

La posición del mapa se interpola en línea recta entre bodega y destino.
`DEMO_MINUTOS_ENTREGA` comprime días a minutos para que el ciclo quepa en una
presentación; en producción se pone en días y el mismo código sirve.

## Persona — `ia/persona.py`

Cada regla nació de leer la transcripción real del v2. Las importantes:

- Prohibido repetir un saludo ya usado.
- Prohibido volcar el catálogo en viñetas. Máximo tres productos, en prosa.
- No decir que es una IA, ni "funciono correctamente".
- Cierra: propone el siguiente paso concreto en vez de esperar.
- Si necesita el teléfono, responde empezando con `[PEDIR_TELEFONO]` y el sistema
  muestra el botón de compartir contacto.

## Hosting: Cloud Run

Elegido por encima de Render por una razón concreta: Render free duerme a los 15
minutos y tarda ~50 s en despertar — exactamente el modo de falla que hay que
evitar en una presentación. Cloud Run arranca en 2-5 s.

Además la cuenta de servicio de Sheets sale de la misma consola, así que la API
se autentica contra la hoja sin archivo de credenciales.

Cloud Scheduler cada minuto → `POST /logistica/tick` resuelve dos cosas: mantiene
la instancia caliente y avanza los envíos. Un solo job (el free tier da 3).

El `Dockerfile` es estándar: si mañana prefieres Render o Fly.io, corre igual.

## Dockerfile: `api/` como paquete dentro de la imagen

El código usa imports relativos (`from .config import ...`) porque así corren
igual en local (`uvicorn api.main:app`, `python -m api.demo_local`) y en los
tests (`pytest api/tests/`) — un solo estilo de import, no dos. El
`Dockerfile` copia el contenido de `api/` a `/app/api/` dentro de la imagen
(`COPY . ./api/`) y arranca con `uvicorn api.main:app`, en vez de aplanar el
código a `/app/*.py` y correr `main:app`. Aplanar rompe los imports
relativos con `ImportError: attempted relative import with no known parent
package` — ya pasó una vez en este proyecto (ver el commit
`d4d4c96` del historial, que "arregló" el Dockerfile cambiándolo al revés y
dejó el código de `api/` con dos estilos de import mezclados hasta que se
revirtió).

## Catálogo caliente en memoria (velocidad del chat)

Leer los ~2.000 productos de Google Sheets en vivo tarda 1-5 s, y esa lectura
estaba en el camino de cada búsqueda del chat — era la mayor parte de los ~6 s
que tardaba el bot en responder. El backend Sheets ya cachea por pestaña con
TTL, pero con lecturas espaciadas el caché expiraba y cada búsqueda volvía a
pagar la lectura lenta.

La solución: un *background task* en `api/main.py` (`_refrescar_catalogo`) que
cada 15 s llama `backend.refrescar_cache()` — relee el catálogo y renueva el
caché — más un precalentamiento al arrancar (antes de aceptar tráfico). Con el
caché siempre caliente, las búsquedas del chat leen de memoria en vez de
esperar a Sheets, y la respuesta baja de ~6 s a ~3 s. `refrescar_cache()` es
un no-op en los backends de memoria (no lo necesitan); solo Sheets lo
implementa. A 1 refresco cada 15 s son 4 lecturas/min, muy por debajo de la
cuota de Sheets.

## `_escribir_todo`: escribir y luego limpiar, nunca al revés

`BackendSheets._escribir_todo` reescribe una pestaña completa. Antes hacía
`clear(A:Z)` y luego `update(A1, …)` como dos llamadas separadas — y si el
`update` chocaba con la cuota (429), la hoja quedaba **completamente vacía**
(el clear ya había corrido). Eso vació el catálogo entero una vez en
producción. Ahora escribe **primero** y limpia el excedente **después**: si la
segunda llamada falla, la hoja queda con filas de más (que el siguiente flush
deduplica) en vez de vacía. Un fallo transitorio nunca debe destruir datos —
como máximo dejarlos un poco sucios y recuperables.

## `/stock/sync`: buffer + flush por lotes (no una escritura por webhook)

Odoo Online (plan free) sincroniza el stock mandando **un webhook por
producto** — con ~200 productos son ~200 POST casi seguidos cada ciclo.
Escribir a Google Sheets en cada uno rompe por dos lados: la cuota de Sheets
(60 lecturas/min y 60 escrituras/min) se agota en segundos, y si Cloud Run
levanta varias instancias para atender la ráfaga, dos instancias pueden
insertar la misma fila a la vez → catálogo duplicado.

La solución: `/stock/sync` **no escribe** — encola cada producto en un buffer
en memoria (`_stock_pendiente`, un dict por `default_code`) y responde al
instante. Un flush diferido con debounce (~8 s) vuelca **todo el buffer en una
sola escritura** (`reemplazar_productos`, que es 1 lectura + 1 clear+update).
Así la ráfaga entera de 200 webhooks cuesta 1 lectura + 1 escritura, muy por
debajo de la cuota. Como el flush reconstruye el catálogo como dict por
`default_code`, además **colapsa cualquier fila duplicada** que ya existiera.

Dos condiciones para que el buffer en memoria sea confiable:
- **Cloud Run con `--max-instances 1`**: el buffer vive en un solo proceso. Con
  varias instancias, cada una tendría un buffer parcial. A la escala de estos
  clientes (una demo / negocio chico) una instancia sobra; si el tráfico de
  `/chat` creciera mucho, habría que repensar esto (mover el estado fuera del
  proceso, o migrar a una base de datos real).
- **No se implementa locking distribuido**: Sheets no lo soporta y con una sola
  instancia el `asyncio.Lock` del proceso basta. Si un flush se pierde porque
  la instancia muere en la ventana de ~8 s (improbable con tráfico activo), el
  siguiente ciclo de Odoo (cada 15 min) reenvía todo el catálogo — la operación
  es idempotente.

El flush preserva lo que no vino en el payload: mezcla los pendientes contra
el catálogo actual por `default_code` (`_mezclar_catalogo`), así un push
parcial no borra el resto del inventario, y si Odoo manda solo activos y algo
se desactiva, esa fila deja de actualizarse en vez de desaparecer.

## Sheets: las lecturas también van bajo candado (httplib2 no es thread-safe)

El cliente de Google usa httplib2 por debajo, que **no es thread-safe**: si el
refresco de catálogo en segundo plano (`_refrescar_catalogo`, cada 15 s) y una
petición de `/chat` leen Sheets a la vez, comparten la misma conexión y la
corrompen → `AttributeError: 'NoneType' object has no attribute 'read'`, y en
Cloud Run eso escala a un SIGABRT que tumba el contenedor en el cold-start. Las
escrituras ya se serializaban con `self._candado`; se agregó el **mismo candado
(RLock) al path de lectura** (`_leer`) para que toda la I/O de Sheets pase por un
solo hilo. Costo de latencia nulo: las lecturas están cacheadas (TTL 45 s) y el
refresco mantiene el caché caliente, así que el chat casi nunca toca la red.

## `/stock/sync`: autenticación por header o query param

Acepta la clave de API tanto por header `x-api-key` como por query param
`?api_key=`. El query param no es un descuido de seguridad: existe porque el
Webhook nativo de Odoo Online (plan gratuito) no tiene campo de Headers
personalizados, y ese plan además bloquea `import requests` en Acciones de
Servidor por Python — así que sin el query param, ese plan de Odoo no tiene
forma de autenticar la llamada. Ver `DESPLIEGUE.md` sección D para el
detalle completo, incluyendo la alternativa con headers reales para Odoo de
pago.

## Aprobación de pago: panel HTML servido por la API, no un segundo bot

Con `PAGO_AUTOVALIDAR=false` (producción), la foto del comprobante deja el
pedido en `PAGO_EN_REVISION` y el vendedor lo aprueba. Se evaluó un segundo bot
de Telegram con botón inline, pero eso es más infraestructura (otro token, otro
flujo n8n, wiring de `callback_query`). En su lugar la propia API sirve un HTML
mínimo en `GET /panel` (mismo origen que Cloud Run → sin CORS ni hosting
aparte), que consume `GET /pagos/pendientes` y `POST /pagos/aprobar`. Aprobar
reusa exactamente el mismo camino que la autovalidación de demo
(`procesar_pago(..., aprobado=True)`): factura, despacha y manda la factura al
cliente. Los endpoints de datos exigen `API_TOKEN` (el HTML lo pide una vez y lo
guarda en localStorage); el HTML en sí no expone datos. Un archivo, sin
frameworks ni build: `api/panel.py`.

## Vigilante — `api/vigilante/`

Supervisor que detecta cuando algo se cae y, en modo `auto`, avisa solo.
Nace de la misma lección que el resto de este documento: nadie se enteraba
cuando el bot se colgaba hasta que un cliente lo reportaba (ver
`docs/diagnosticos/2026-09-07-busqueda-catalogo.md`, donde ni siquiera se
pudo reconstruir el transcript porque `EVENTOS=memoria` se evaporó en un
reinicio).

**Prerrequisito bloqueante — resuelto el 2026-09-07:** `EVENTOS=firestore` +
`GOOGLE_CLOUD_PROJECT=chatbot-odoo-505419`. La base Firestore `(default)`
no existía en el proyecto (las dos que había pertenecen a otras apps del
mismo cliente en el mismo proyecto GCP compartido — `ai-studio-*`); se creó
en `us-central1`. La cuenta de servicio `sheets-chatbot@...` no tenía
NINGÚN rol IAM en el proyecto (solo acceso al Sheet por fuera de GCP); se le
dio `roles/datastore.user`, acotado solo a Firestore.

**Capa 1 — detección (`deteccion.py`, funciones puras):**

- `MENSAJE_RECIBIDO` sin `RESPUESTA_ENVIADA` correlativa pasado un margen
  holgado (120 s — con `ia_presupuesto_total_s` de por medio, un turno sano
  no se acerca a eso). Es el detector del bug de arriba: si `/chat` revienta
  antes de responder, esto lo agarra.
- `ESCALAMIENTO_HUMANO` con motivo `entrega_fallida_n8n`,
  `notificador_no_configurado` o `ia_degradada` — no re-detecta nada, esos
  motivos YA los emite `main.py`; el Vigilante solo los persiste como
  incidente consultable.
- Todos los proveedores de IA en castigo a la vez (`Rotador.estado_salud()`).

Simplificación deliberada sobre el diseño original: sin `reglas.yaml`.
PyYAML no estaba en `requirements.txt` — se habría roto la imagen en
silencio. Los umbrales viven como constantes en `reglas.py`.

**Capa 2 — remediación automática (`remediacion.py`, `circuito.py`),
`VIGILANTE_MODO=auto`:** una sola acción en la whitelist — alertar de
inmediato en la PRIMERA detección de un incidente de severidad alta. No
reenvía mensajes ni PDFs perdidos: el evento solo guarda texto recortado
(`TOPE_TEXTO=500`), no el `Mensaje` completo, y reenviar con datos
incompletos es peor que no reenviar.

Aviso por un bot de Telegram DEDICADO (`VIGILANTE_ALERTA_TELEGRAM_TOKEN` /
`_CHAT_ID`, `@Alertaodoo_bot`), llamado directo a la API de Telegram — a
propósito por fuera de `N8N_NOTIFICAR_URL`: si n8n es lo que está fallando
(la propia regla `entrega_fallida_n8n`), avisar por el mismo camino roto no
avisa nada. Cae al `Notificador`/`VENDEDOR_DESTINO` de siempre si el bot
dedicado no está configurado.

`CircuitoRemediacion`: tope de `VIGILANTE_MAX_ALERTAS_HORA` (default 5) por
hora; al llegar ahí se abre y NO se cierra solo — reabrirlo es una decisión
humana, no automática. Prohibido por estructura: `remediacion.py` no
importa nada de `ciclo.py` ni los métodos de escritura de pedidos/pagos del
`Backend` — no puede aprobar un pago, tocar stock, ni escribir en
Odoo/Siigo aunque alguien se lo pida.

**Ejecución:** `POST /vigilante/tick`, mismo patrón que `/logistica/tick` y
`/reservas/tick` — Cloud Scheduler cada minuto (`tick-vigilante-v5`,
`us-central1`). Consecuencia de la plataforma, no del diseño: Cloud
Scheduler no baja de 1 minuto, así que una alerta de Capa 2 llega en
60-90 s, no antes. El bug real de arriba (timeout de IA) se resuelve mucho
más rápido que eso porque se autocorrige DENTRO del mismo request, sin
esperar ningún tick.

**Estado activo hoy:** `VIGILANTE_MODO=auto` en producción, sin la semana de
calibración en modo `observa` que el diseño original recomendaba — decisión
de Juan para la demo, con el volumen bajo de una demo como mitigante. Capa 3
(diagnóstico automático) no se construyó: se descartó a propósito que un
LLM se autodiagnostique con estado crítico (mismo principio que ya aplica
la rotación de proveedores — nunca confiarle a la IA el juicio sobre si
algo salió bien).

## Fuera de alcance (a propósito)

- **Factura electrónica con validez DIAN.** El PDF es soporte comercial; la
  validez fiscal la pone el servicio del cliente con `FACTURACION=externo`.
- **Rastreo real de transportadora.** El simulador ocupa ese lugar hasta que haya API.
- **Escribir en Odoo Ventas/Inventario.** El adaptador está escrito pero requiere
  plan de pago del cliente.
