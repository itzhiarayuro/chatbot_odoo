# Chatbot Odoo v4 — Motor propio en Python, n8n como tubería

## Qué es

Bot de ventas de repuestos automotrices. Funciona por WhatsApp o Telegram.

**El cliente llega y:**

1. Busca un producto → el bot encuentra lo que tienes en stock (no devuelve todo el catálogo)
2. Agrega al carrito → valida disponibilidad real
3. Confirma → recibe comprobante PDF con datos de pago
4. Envía foto del pago → se valida (demo aprueba solo, producción lo revisa el vendedor)
5. Recibe factura → PDF numerado automático, o integrado con tu servicio (Siigo, Alegra, Odoo, etc.)
6. Sigue el envío → ve en tiempo real dónde está, recibe un mapa interactivo, confirma entrega

**Todo bajo demanda** — cambias una línea en `.env` y pasas de Google Sheets a Odoo, de factura propia a servicio externo, de Telegram a WhatsApp.

---

## Por qué existe v4

El bot v2 cayó en medio de una presentación con el error:

```
Failed to call a function. Please adjust your prompt. See 'failed_generation'
```

Cuatro causas reales (no síntomas):

1. **Un solo proveedor de IA.** Si Groq falla, no hay alternativa.
2. **Envenenamiento de memoria.** n8n guardaba las llamadas a herramienta como texto plano; el modelo lo leía, aprendía a imitar ese formato, y producía llamadas malformadas.
3. **`consultar_stock` sin filtro.** Pedir "balatas" devolvía todo el catálogo.
4. **Tono robótico.** El mismo saludo tres veces, el catálogo en viñetas dos veces.

v4 arregla todo eso y mueve **toda la lógica de negocio a Python**, donde es fácil corregir un bug sin tocar once flujos de n8n.

---

## Arquitectura

```
Telegram / WhatsApp
        │
        ▼
   n8n  (5 flujos delgados, CERO lógica de negocio)
        │  POST /chat
        ▼
   API Python (FastAPI)  ←── el cerebro
        ├── Rotación de IAs      Groq → NVIDIA → respaldo
        ├── Herramientas         catálogo, carrito, pedido, pago, factura, envío
        ├── Simulador logístico  estados por tiempo, mapa interpolado
        └── Backend intercambiable
                ├── SheetsBackend  (hoy, gratis)
                └── OdooBackend    (cuando compren)
```

**n8n no decide nada.** Recibe mensajes, los manda a la API, y envía lo que la API le diga.

---

## Los switches — el argumento de venta

Todo en un `.env`. Cambiar de canal, de backend o de facturación es cambiar **una línea**:

| Variable | Valores | Qué cambia |
|---|---|---|
| `CANAL` | `telegram` \| `whatsapp` | Canal por defecto |
| `BACKEND` | `sheets` \| `odoo` \| `memoria` | Dónde viven stock, pedidos y envíos |
| `FACTURACION` | `pdf` \| `externo` | PDF propio, o el servicio que ya tenga el cliente |
| `LOGISTICA` | `simulada` \| `odoo` | Simulador de demo vs. Inventario real de Odoo |
| `DEMO_MINUTOS_ENTREGA` | `10` | Comprime días a minutos para la demo |
| `PAGO_AUTOVALIDAR` | `true` \| `false` | Demo aprueba solo; producción lo revisa el vendedor |
| `IA_ORDEN` | `groq,nvidia,groq_respaldo` | Orden de rotación de proveedores de IA |

### Cómo cambiar cada switch

#### 1. **Facturación** — PDF propio vs. servicio externo

**Opción A: PDF propio** (por defecto, gratis)
```bash
FACTURACION=pdf
FACTURA_NUMERADOR=1000        # Número de factura inicial
FACTURA_LEYENDA="Documento de venta"
```
El bot genera PDFs numerados automático. Cada factura es una serie (FV-1000, FV-1001, etc.).

**Opción B: Tu servicio de facturación** (Siigo, Alegra, Factus, Odoo, etc.)
```bash
FACTURACION=externo
FACTURA_EXTERNA_URL=https://tu-servicio.com/api/facturas
```
El bot llama a tu servicio con:
```json
POST /api/facturas
{
  "numero": "FV-1000",
  "cliente": "Juan García",
  "items": [...],
  "total": 150000,
  "pdf_base64": "JVBERi0xLjQ..."
}
```
Tu servicio devuelve:
```json
{
  "numero": "FV-1000",
  "validez": "fiscal",
  "pdf_base64": "..."
}
```
Si tu servicio falla, **el bot igual emite la factura propia** y sigue adelante. El cliente no se entera.

#### 2. **Logística** — Demo vs. Real

**Opción A: Simulador** (para demostración)
```bash
LOGISTICA=simulada
DEMO_MINUTOS_ENTREGA=10      # Todo el ciclo cabe en 10 minutos reales
```
Los estados avanzan por tiempo transcurrido:
- 0 min: "Confirmado, lo estamos alistando"
- 1 min (10% del tiempo): "En alistamiento"
- 2.5 min (25%): "Salió de bodega" + mapa
- 7.5 min (75%): "Ya casi"
- 10 min (100%): "Llegó, ¿confirmas?"

El cliente ve un mapa en tiempo real interpolado entre bodega y destino.

**Opción B: Odoo Inventario real** (cuando compren el plan de pago)
```bash
LOGISTICA=odoo
BACKEND=odoo
ODOO_URL=https://tu-odoo.com
ODOO_DB=base_de_datos
ODOO_USUARIO=api_user
ODOO_CONTRASENA=api_password
```
El bot lee envíos reales de Odoo y los estados se actualizan por los cambios en Inventario.

#### 3. **WhatsApp** — Cómo activar

**Paso 1: Cambiar el canal**
```bash
CANAL=whatsapp
```

**Paso 2: Conectar Meta WhatsApp Cloud API**

En n8n, el flujo `02-enviar-mensaje.json` detecta el canal y enruta así:

- **Telegram**: escribe cuando quiera, sin restricciones
- **WhatsApp**: dentro de la ventana de 24 h → mensaje normal
- **WhatsApp fuera de 24 h**: solo plantillas aprobadas por Meta (templates)

**Paso 3: Configurar credenciales en n8n**
```
Meta API Token: Tu token de WhatsApp Cloud
Teléfono ID: ID de tu número de negocio
```

**Paso 4: Verificar que el flujo ruta bien**

El flujo 02 tiene un nodo "Si canal" que envía a:
- `Telegram Send` → usa la API de Telegram
- `WhatsApp Send` → usa la API de Meta

En producción, diferencia entre:
- `tipo: "texto"` → mensaje normal (dentro de 24 h)
- `tipo: "plantilla"` → template aprobada (fuera de 24 h)

Para fuera de 24 h, crea una plantilla en Meta:

```
Hola {{1}},

Tu pedido #{{2}} está en camino.
Estimado de entrega: {{3}} min.

Ver envío: {{4}}
```

Luego en el código, cuando pase 24 h desde el último mensaje del cliente:
```python
mensaje = Mensaje(
    tipo="plantilla",
    template_name="pedido_en_ruta",
    parametros=["Juan", "PED-1000", "15", "maps.google.com/..."]
)
```

---

## Qué falta (pendientes de implementación)

### Código pendiente

- [ ] **WhatsApp nativo** — Actualmente es un stub en el flujo 02. Necesita la integración real con Meta Cloud API.
- [ ] **Proactivo** (configuración existe, no implementado):
  - Carrito quieto 2 h → mensaje de retoma
  - Cotización sin respuesta 24 h → seguimiento
  - Pedido entregado → pedir reseña
- [ ] **`PAGO_LEER_COMPROBANTE`** — Modelo de visión que lee el monto del comprobante y lo compara con el total del pedido (validación automática del pago).
- [ ] **BackendOdoo** contra instancia real — Está escrito pero nunca se ha ejecutado en Odoo. Falta pruebas contra un servidor Odoo vivo.

### Configuración requerida (no código)

- [ ] Importar los 5 JSON de `v4/n8n/` en la instancia de n8n
- [ ] Variables en n8n:
  - `API_URL` → URL de tu Cloud Run
  - `API_TOKEN` → token de autenticación
  - `N8N_WEBHOOK_ENVIAR_URL` → webhook del flujo 02
- [ ] Credenciales:
  - **Telegram**: `TELEGRAM_BOT_TOKEN` (de BotFather)
  - **WhatsApp**: Meta API token y teléfono ID
  - **Google Sheets**: `SHEETS_DOCUMENTO_ID` (ID del documento compartido)
  - **Groq**: `GROQ_API_KEY` (de https://console.groq.com)
  - **NVIDIA NIM** (opcional): `NVIDIA_API_KEY`
  - **Odoo**: URL, usuario, contraseña (si usas BACKEND=odoo)

### Despliegue

- [ ] Cloud Run: `gcloud run deploy ...` (ver paso a paso abajo)
- [ ] Cloud Scheduler: Job que POST a `/logistica/tick` cada minuto (o usar flujo n8n 05)

---

---

## Despliegue — Google Cloud Run (paso a paso)

Cloud Run arranca en 2-5 s (vs. ~50 s de Render free). La cuenta de servicio para Sheets sale de la misma consola.

### 0. Requisitos previos

1. **Tener Google Cloud Console abierta** — https://console.cloud.google.com
2. **Crear un proyecto** o usar uno existente
3. **Instalar gcloud CLI** — https://cloud.google.com/sdk/docs/install
4. **Autenticarse:**
   ```bash
   gcloud auth login
   gcloud config set project MI_PROYECTO_ID
   ```

### 1. Preparar el archivo `.env`

```bash
cd chatbot_odoo/v4/api

# Editar .env con tus valores reales
cat > .env << 'EOF'
# Configuración básica
BACKEND=sheets              # o memoria, odoo
CANAL=telegram              # o whatsapp
FACTURACION=pdf             # o externo
LOGISTICA=simulada          # o odoo
DEMO_MINUTOS_ENTREGA=10

# IAs
IA_ORDEN=groq,nvidia,groq_respaldo
GROQ_API_KEY=gsk_...        # Tu API key de Groq
NVIDIA_API_KEY=              # Opcional

# Telegram
TELEGRAM_BOT_TOKEN=123456:ABC...

# Google Sheets (si BACKEND=sheets)
SHEETS_DOCUMENTO_ID=1abc...xyz
GOOGLE_APPLICATION_CREDENTIALS=/path/o/variable

# Pagos
PAGO_AUTOVALIDAR=true       # false en producción

# n8n webhook
N8N_WEBHOOK_ENVIAR_URL=https://tu-n8n.app.n8n.cloud/webhook/...

# API
API_TOKEN=tu-token-secreto-aqui
PORT=8080
EOF
```

### 2. Construir la imagen Docker

```bash
# Desde chatbot_odoo/v4/
gcloud builds submit --tag gcr.io/TU_PROYECTO_ID/chatbot-odoo api/

# Esto:
# - Sube el código a Cloud Build
# - Construye la imagen usando el Dockerfile
# - La guarda en Container Registry
# - Tarda ~2 minutos la primera vez
```

### 3. Desplegar a Cloud Run

```bash
gcloud run deploy chatbot-odoo \
  --image gcr.io/TU_PROYECTO_ID/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --timeout 3600 \
  --set-env-vars "BACKEND=sheets,CANAL=telegram,FACTURACION=pdf,..." \
  --update-env-vars GROQ_API_KEY=gsk_...,TELEGRAM_BOT_TOKEN=123...,etc
```

**O más simple**, si tienes el `.env` configurado:

```bash
# Convertir .env a variables para Cloud Run
ENV_VARS=$(cat api/.env | grep -v '^#' | grep -v '^$' | tr '\n' ',' | sed 's/,$//')

gcloud run deploy chatbot-odoo \
  --image gcr.io/TU_PROYECTO_ID/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "$ENV_VARS"
```

**Después del deploy:**
- gcloud te dará la URL: `https://chatbot-odoo-xxx.run.app`
- El servicio está vivo inmediatamente
- Prueba: `curl https://chatbot-odoo-xxx.run.app/health`

### 4. Configurar Cloud Scheduler (para logística)

El `/logistica/tick` debe correr cada minuto para avanzar los envíos:

```bash
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" \
  --uri "https://chatbot-odoo-xxx.run.app/logistica/tick" \
  --http-method GET \
  --headers "x-api-key=TU_API_TOKEN" \
  --location us-central1
```

Si no funciona la primera vez:
```bash
# Probar manualmente
gcloud scheduler jobs run tick-logistica --location us-central1

# Ver logs
gcloud scheduler jobs list
```

### 5. Conectar Telegram

En BotFather en Telegram:
```
/setwebhook
https://chatbot-odoo-xxx.run.app/chat
```

O si n8n es tu intermediario, configurar n8n para que:
- Reciba de Telegram
- POST a `https://chatbot-odoo-xxx.run.app/chat`
- Devuelva la respuesta

### 6. Conectar Odoo (webhook de stock)

En Odoo, crear acción automatizada que POST a:
```
https://chatbot-odoo-xxx.run.app/stock/sync
```

Con el payload de producto:
```json
{
  "default_code": "AMO-JT-TR",
  "name": "Amortiguador trasero Jetta",
  "qty_available": 12.0,
  "list_price": 890.0
}
```

### 7. Ver logs en tiempo real

```bash
# Últimas líneas
gcloud run logs read chatbot-odoo --limit 50

# O en tiempo real
gcloud run logs read chatbot-odoo --follow
```

### Troubleshooting despliegue

**Error: "Archivo .env no encontrado en build"**
- gcloud solo copia lo que está en git
- Asegúrate de que `.env` está gitignored (no queremos secretos en git)
- Las variables van con `--set-env-vars`, no en `.env`

**Error: "Memory out of bounds"**
- Cloud Run free = 256 MB
- Si tu imagen es más grande, usa `--memory 512Mi` (paga)

**El bot no responde**
- Ver logs: `gcloud run logs read chatbot-odoo --limit 50`
- Verificar token de Telegram: `TELEGRAM_BOT_TOKEN` correcto
- Verificar URL en BotFather matches Cloud Run

---

## Despliegue — Google Cloud Run (resumen rápido)

```bash
# 1. Construir
gcloud builds submit --tag gcr.io/MI_PROYECTO/chatbot-odoo v4/api/

# 2. Desplegar
gcloud run deploy chatbot-odoo \
  --image gcr.io/MI_PROYECTO/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "BACKEND=sheets,CANAL=telegram,..." 

# 3. Cloud Scheduler (logística)
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" \
  --uri "https://TU-URL/logistica/tick"
```

### Alternativa — Render / Fly.io

El `Dockerfile` es estándar. Solo cambia las variables de entorno en el dashboard.
Para el tick de logística, activar el flujo n8n `05-tick-logistica.json`.

---

---

## Primeros pasos

### 1. Clonar y configurar localmente

```bash
git clone https://github.com/itzhiarayuro/chatbot_odoo.git
cd chatbot_odoo/v4

# Copiar ejemplo de configuración
cp api/.env.ejemplo api/.env

# Instalar dependencias
pip install -r api/requirements.txt
```

### 2. Ver el bot en acción (sin credenciales)

```bash
# Demo local — ciclo completo sin Telegram, sin Sheets, sin IA real
MODO_SIMULADO=true python -m api.demo_local
```

Te pedirá:
```
¿Qué buscas?
> balatas versa
```

Verás el flujo completo: búsqueda, carrito, pedido, pago, factura, envío simulado.

### 3. Ejecutar tests

```bash
# 27 tests en verde (sin credenciales)
pytest api/tests/ -v

# Tests específicos
pytest api/tests/test_catalogo.py -v     # búsqueda difusa
pytest api/tests/test_logistica.py -v    # máquina de estados
pytest api/tests/test_pdf.py -v          # generación de PDFs
```

### 4. Servidor local para desarrollo

```bash
# Edita api/.env con tus valores:
# GROQ_API_KEY=gsk_...
# BACKEND=memoria (o sheets/odoo)

uvicorn api.main:app --reload --env-file api/.env
```

El servidor corre en `http://localhost:8000`.

Endpoints:
- `POST /chat` → conversación
- `POST /pagos/comprobante` → valida foto de pago
- `GET /logistica/tick` → avanza envíos
- `GET /stock/sync` → sincroniza inventario
- `GET /health` → status del servidor

### 5. Conectar n8n localmente (opcional)

1. Levanta n8n: `docker run -it -p 5678:5678 n8n`
2. En n8n, crea credenciales HTTP:
   - URL base: `http://localhost:8000`
   - Token: el que pusiste en `API_TOKEN`
3. Importa los 5 flujos de `v4/n8n/*.json`
4. Prueba: abre Telegram, manda un mensaje al bot

---

## Desarrollo local

```bash
cd v4

# Sin llaves de IA (demo directa)
MODO_SIMULADO=true python -m api.demo_local

# Con llaves de IA
MODO_SIMULADO=true GROQ_API_KEY=gsk_... python -m api.demo_local

# Tests
pip install -r api/requirements.txt
pytest api/ -v

# Servidor local
uvicorn api.main:app --reload --env-file api/.env
```

---

## Flujos n8n

Importar en este orden desde `v4/n8n/`:

| Archivo | Qué hace |
|---|---|
| `01-canal-entrada.json` | Trigger Telegram → POST /chat → responde |
| `02-enviar-mensaje.json` | Switch Telegram/WhatsApp (portado de v3) |
| `03-pago-comprobante.json` | Foto del pago → POST /pagos/comprobante |
| `04-notificar-proactivo.json` | La API empuja mensajes proactivos |
| `05-tick-logistica.json` | Alternativa a Cloud Scheduler (opcional) |

Variables de entorno en n8n:
- `API_URL` — URL de Cloud Run (ej. `https://chatbot-odoo-xxx.run.app`)
- `API_TOKEN` — el mismo que `API_TOKEN` del `.env`
- `N8N_WEBHOOK_ENVIAR_URL` — URL del webhook del flujo 02

---

---

## Guion de demo (10 minutos)

Perfecto para ruedas de negocios, presentaciones o validación con clientes.

1. **Catálogo** — *"¿qué balatas tienen para Nissan Versa?"*
   - Bot responde con 2 opciones, en prosa, no en lista
   - Muestra disponibilidad real

2. **Carrito** — *"deme 2 balatas delanteras"*
   - Carrito guardado localmente
   - Bot confirma: "Tengo 2 en stock, van a quedar 1 disponible"

3. **Pedido** — *"confirmo"*
   - Comprobante PDF en el chat con los datos de pago
   - Número de pedido, cliente, items, total, cta. bancaria

4. **Pago** — envía una foto del comprobante
   - En demo aprueba automático (PAGO_AUTOVALIDAR=true)
   - Factura PDF generada en segundos

5. **Logística** — *"¿cuándo llega?"*
   - Bot responde con estado (alistamiento, en ruta, etc.)
   - Envía enlace de Google Maps con posición en tiempo real
   - Avanza en tiempo real

6. **Entrega** — después de DEMO_MINUTOS_ENTREGA minutos
   - Bot pregunta: "¿me confirmas que lo recibiste?"
   - Cliente confirma → ciclo cerrado

### Switches en vivo (para impresionar)

Pausa la demo y edita `api/.env`:

```bash
# ANTES
PAGO_AUTOVALIDAR=true
DEMO_MINUTOS_ENTREGA=10

# DESPUÉS
PAGO_AUTOVALIDAR=false      # Ahora el vendedor aprueba pagos manualmente
DEMO_MINUTOS_ENTREGA=1      # El pedido "llega" en 60 segundos
FACTURACION=externo         # Factura desde tu servicio (si lo tienes)
CANAL=whatsapp              # Bot contesta por WhatsApp (si está configurado)
```

Reinicia el servidor y el cliente ve los cambios sin rediseño.

---

## Troubleshooting

Errores comunes y soluciones. Para casos más específicos, ver `TROUBLESHOOTING.md`.

### "ModuleNotFoundError: No module named 'api'"
```bash
# Asegúrate de estar en v4/
cd chatbot_odoo/v4
python -m api.demo_local      # ✓ Correcto
```

### "GROQ_API_KEY not found"
```bash
# En demo, no lo necesitas
MODO_SIMULADO=true python -m api.demo_local

# En producción, agrégalo a api/.env
GROQ_API_KEY=gsk_...
```

### "Tests fallan con 'no such table'"
```bash
# Los tests corren en memoria, sin Sheets ni Odoo
# Si falla, probablemente hay un cambio que rompió la interfaz Backend
# Revisa:
cat api/tests/conftest.py      # Configuración de test
pytest api/tests/ -v           # Ejecuta todos
```

### "El bot responde con 'Hubo un error'"
1. Revisa logs: `cat logs/bot.log` (si está configurado)
2. Verifica que Groq/NVIDIA estén UP
3. Si todos los proveedores fallan, ve a `ia/persona.py` para la frase de emergencia

### "n8n no se conecta a la API"
```bash
# En n8n, verifica la URL y token
# Si corres localmente:
API_URL=http://localhost:8000
API_TOKEN=<el mismo de api/.env>

# Si desplegaste:
API_URL=https://tu-cloud-run.run.app
API_TOKEN=<el mismo de api/.env>

# Prueba conectividad:
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"usuario":"test","mensaje":"hola"}'
```

---

## Documentación profunda

- **`DECISIONES.md`** — Por qué está diseñado así (arquitectura, trade-offs, historias de bugs)
- **`TROUBLESHOOTING.md`** — Errores concretos y cómo debuggearlos
- **`../AGENTS.md`** — Estructura del proyecto, comandos, switches (siempre leer primero)
- **`../AIMemory/ESTADO.md`** — Estado actual, qué funciona, qué falta

---

## Estructura de archivos

```
v4/
  api/
    main.py                 Endpoints FastAPI
    config.py               Todos los switches
    modelos.py              Modelos de dominio
    ia/
      rotador.py            Failover entre proveedores + circuit breaker
      agente.py             Loop de tool-calling con auto-reparación
      persona.py            Personalidad del asesor
    herramientas/           catalogo, carrito, pedidos, envios, recomendaciones
    backends/
      base.py               Interfaz común
      memoria.py            Demo sin credenciales
      sheets.py             Google Sheets (hoy)
      odoo.py               XML-RPC (cuando compren)
    documentos/
      pdf.py                Motor PDF puro Python
      generador.py          Cotización, comprobante, factura
    logistica/
      simulador.py          Máquina de estados por tiempo
    canales/
      notificador.py        Empuja mensajes a n8n
    tests/                  pytest — corre sin credenciales
    Dockerfile
    requirements.txt
    .env.ejemplo
  n8n/
    01-canal-entrada.json
    02-enviar-mensaje.json
    03-pago-comprobante.json
    04-notificar-proactivo.json
    05-tick-logistica.json
  README.md
```
