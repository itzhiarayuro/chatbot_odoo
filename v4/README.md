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

## Despliegue a producción — guía completa para principiantes

Esta sección existe para que **no necesites ayuda externa** la próxima vez. Cada paso
incluye el error real que puede salir y cómo se resuelve — todos ocurrieron la primera
vez que se desplegó este proyecto.

Sigue los pasos **en este orden exacto**. No te saltes ninguno.

### Paso 0 — Requisitos previos

1. Cuenta de Google Cloud con un proyecto creado (o créalo en
   https://console.cloud.google.com/projectcreate)
2. `gcloud` CLI instalado — https://cloud.google.com/sdk/docs/install
3. Autenticarte:
   ```bash
   gcloud auth login
   ```

### Paso 1 — Averiguar tu PROJECT_ID

**No lo inventes.** Lo ves así:

```bash
gcloud projects list
```

O si ya hiciste `gcloud auth login`, aparece en el mensaje de bienvenida:
```
Your current project is [chatbot-odoo-505419].
```

Ese `chatbot-odoo-505419` es tu `PROJECT_ID`. Úsalo tal cual en todos los comandos
siguientes — **reemplaza `TU_PROYECTO_ID` por el tuyo real**.

```bash
gcloud config set project TU_PROYECTO_ID
```

### Paso 2 — Google Sheets (solo si `BACKEND=sheets`)

Si vas a usar Google Sheets como base de datos (recomendado para arrancar, es gratis),
necesitas una **Service Account** — es una cuenta robot que el bot usa para leer/escribir
tu hoja sin que tú tengas que dar tu contraseña personal.

**2.1 — Activar las APIs**

En [Google Cloud Console](https://console.cloud.google.com) → **APIs & Services → Library**,
activa:
- **Google Sheets API**
- **Google Drive API**

**2.2 — Crear la Service Account**

```bash
gcloud iam service-accounts create sheets-chatbot \
  --display-name="Chatbot Odoo Sheets"
```

**2.3 — Descargar la clave JSON**

```bash
gcloud iam service-accounts keys create credentials.json \
  --iam-account=sheets-chatbot@TU_PROYECTO_ID.iam.gserviceaccount.com
```

Esto crea `credentials.json` en tu carpeta actual. **Muévelo a `v4/api/`:**

```bash
mv credentials.json v4/api/credentials.json
```

**2.4 — Compartir tu Google Sheet con la Service Account**

Abre el JSON y copia el valor de `"client_email"`:
```
sheets-chatbot@TU_PROYECTO_ID.iam.gserviceaccount.com
```

Abre tu Google Sheet → **Compartir** → pega ese email → dale rol **Editor** → **Enviar**
(puedes desmarcar "Notificar a las personas").

**2.5 — Para uso local:** en `v4/api/.env` agrega:
```env
SHEETS_DOCUMENTO_ID=el-id-de-tu-hoja-en-la-url
GOOGLE_APPLICATION_CREDENTIALS=./credentials.json
```

**⚠️ Para producción en Cloud Run, NO uses ese archivo directo** — sigue el paso 3.

### Paso 3 — Guardar las credenciales en Secret Manager (producción)

Nunca subas `credentials.json` a git ni al contenedor de Docker. En Cloud Run se monta
como **secret**.

```bash
# 1. Activar el servicio (una sola vez por proyecto)
gcloud services enable secretmanager.googleapis.com

# 2. Subir el JSON como secret
gcloud secrets create sheets-credentials \
  --replication-policy="automatic" \
  --data-file=./v4/api/credentials.json

# 3. Crear la service account que usará Cloud Run
gcloud iam service-accounts create chatbot-odoo \
  --display-name="Chatbot Odoo Cloud Run"
```

**Trampa conocida:** el siguiente comando puede fallar con
`Service account ... does not exist` aunque acabes de crearla — es un delay de
propagación de IAM. Espera 10-15 segundos y reinténtalo:

```bash
sleep 15

gcloud secrets add-iam-policy-binding sheets-credentials \
  --member=serviceAccount:chatbot-odoo@TU_PROYECTO_ID.iam.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor
```

Este secret se monta en el paso 6, al desplegar.

### Paso 4 — Preparar `v4/api/.env`

```bash
cd v4/api
cp .env.ejemplo .env
```

Edítalo con tus valores reales:

```env
# Switches
BACKEND=sheets               # sheets | odoo | memoria
CANAL=telegram                # telegram | whatsapp
FACTURACION=pdf                # pdf | externo
LOGISTICA=simulada             # simulada | odoo
DEMO_MINUTOS_ENTREGA=10
PAGO_AUTOVALIDAR=true          # false en producción real

# IA
IA_ORDEN=groq,nvidia,groq_respaldo
GROQ_API_KEY=gsk_...            # https://console.groq.com

# Telegram — token de BotFather
TELEGRAM_BOT_TOKEN=123456:ABC...

# Google Sheets (si BACKEND=sheets, ver Paso 2)
SHEETS_DOCUMENTO_ID=1abc...xyz
GOOGLE_APPLICATION_CREDENTIALS=./credentials.json

# n8n — déjalo comentado hasta el Paso 8
# N8N_WEBHOOK_ENVIAR_URL=

# API — genera tu propio token, no lo dejes con el valor de ejemplo
API_TOKEN=
PORT=8080
```

**`API_TOKEN`** — lo inventas tú, protege tu API para que nadie más la llame. Genera uno
seguro así:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```
Copia el resultado y pégalo en `API_TOKEN=`.

**`N8N_WEBHOOK_ENVIAR_URL`** — no existe todavía. Se genera cuando importes el flujo
`02-enviar-mensaje.json` en n8n (Paso 8). Déjalo comentado por ahora — el bot funciona
sin él para pruebas directas.

### Paso 5 — Construir la imagen Docker

```bash
# Desde la raíz del repo (chatbot_odoo/)
cd v4
gcloud builds submit --tag gcr.io/TU_PROYECTO_ID/chatbot-odoo api/
```

Tarda 2-3 minutos la primera vez. Debe terminar con `SUCCESS`.

**Trampa conocida:** el `CMD` del `Dockerfile` corre `uvicorn main:app`, no
`uvicorn api.main:app`. Como el build se hace apuntando a la carpeta `api/`, dentro del
contenedor los archivos quedan directo en `/app`, sin subcarpeta `api/`. Si ves en los
logs de Cloud Run:
```
ModuleNotFoundError: No module named 'api'
```
es exactamente esto — ya está corregido en el `Dockerfile` de este repo, pero si lo
modificas revisa que el `CMD` diga `main:app`.

### Paso 6 — Desplegar a Cloud Run

Arma la lista de variables desde tu `.env`:

```bash
ENV_VARS=$(cat api/.env | grep -v '^#' | grep -v '^$' | tr '\n' ',' | sed 's/,$//')
```

Y despliega **montando el secret de Google Sheets** (si aplica):

```bash
gcloud run deploy chatbot-odoo \
  --image gcr.io/TU_PROYECTO_ID/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --service-account=chatbot-odoo@TU_PROYECTO_ID.iam.gserviceaccount.com \
  --set-env-vars "$ENV_VARS" \
  --set-secrets="/app/credentials.json=sheets-credentials:latest"
```

Si **no** usas Google Sheets (por ejemplo `BACKEND=memoria` para probar), omite
`--service-account` y `--set-secrets`.

**Después del deploy**, gcloud imprime la URL:
```
Service URL: https://chatbot-odoo-xxx-uc.a.run.app
```
Guárdala, la necesitas en los siguientes pasos.

Prueba que arrancó:
```bash
curl https://chatbot-odoo-xxx-uc.a.run.app/health
```

### Paso 7 — Configurar Cloud Scheduler (mantiene vivo el envío/logística)

```bash
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" \
  --uri "https://chatbot-odoo-xxx-uc.a.run.app/logistica/tick" \
  --http-method GET \
  --headers "x-api-key=TU_API_TOKEN" \
  --location us-central1
```

### Paso 8 — Importar flujos en n8n y conectar Telegram

1. Entra a tu instancia de n8n (ej. `https://demo-odoo-dispartes.app.n8n.cloud/`)
2. Importa en orden los 5 archivos de `v4/n8n/*.json`
3. Configura variables de entorno en n8n:
   - `API_URL` = tu URL de Cloud Run
   - `API_TOKEN` = el mismo del `.env`
4. Activa el flujo `02-enviar-mensaje.json` → copia su URL de webhook →
   ponla en `.env` como `N8N_WEBHOOK_ENVIAR_URL` → redespliega (Paso 6 otra vez)
5. En Telegram con BotFather, apunta el webhook del bot al flujo `01-canal-entrada.json`

### Paso 9 — Conectar Odoo (sincronizar stock)

En Odoo, en la acción automatizada que antes apuntaba a n8n, cambia la URL del webhook a:
```
https://chatbot-odoo-xxx-uc.a.run.app/stock/sync
```
El payload de producto se queda igual (no cambia nada del lado de Odoo).

### Ver logs (para debuggear cualquier paso)

```bash
gcloud run services logs read chatbot-odoo --limit 50 --region us-central1
```

(**No** es `gcloud run logs read` — ese comando no existe y da error `Invalid choice`.)

### Errores frecuentes al desplegar

| Error | Causa | Solución |
|---|---|---|
| `ModuleNotFoundError: No module named 'api'` | `CMD` del Dockerfile mal apuntado | Ver Paso 5 — debe decir `uvicorn main:app` |
| `Service account ... does not exist` | Delay de propagación IAM | Esperar 10-15 s y reintentar |
| `could not find source [api/]` | No estás en `v4/` al correr `gcloud builds submit` | `cd v4` antes de construir |
| `Invalid choice: 'logs'` | Comando mal escrito | Usar `gcloud run services logs read`, no `gcloud run logs read` |
| Deployment failed / timeout al iniciar | El contenedor no levantó el puerto 8080 | Revisar logs (arriba) — casi siempre es el mismo bug del Dockerfile |
| `git pull` dice "divergent branches" | Tu rama local y la remota cambiaron por separado | `git pull --rebase origin NOMBRE_RAMA` |
| API_KEY / TOKEN vacíos en runtime | El `.env` no se convirtió bien a `--set-env-vars` | Revisa con `echo "$ENV_VARS"` antes de desplegar |

### Alternativa — Render / Fly.io

El `Dockerfile` es estándar y sirve igual en otros hosts. Solo cambia las variables de
entorno en su dashboard. Para el tick de logística sin Cloud Scheduler, activa el flujo
n8n `05-tick-logistica.json`.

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
