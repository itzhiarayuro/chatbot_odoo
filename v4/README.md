# Chatbot Odoo v4 — Motor propio en Python, n8n como tubería

## Por qué existe esta versión

El bot v2 cayó en medio de una presentación con el error:

```
Failed to call a function. Please adjust your prompt. See 'failed_generation'
```

Cuatro causas reales (no síntomas):

1. **Un solo proveedor de IA.** Si Groq falla, no hay alternativa.
2. **Envenenamiento de memoria.** n8n guardaba las llamadas a herramienta como texto plano; el modelo lo leía, aprendía a imitar ese formato, y producía llamadas malformadas.
3. **`consultar_stock` sin filtro.** Pedir "balatas" devolvía todo el catálogo.
4. **Tono robótico.** El mismo saludo tres veces, el catálogo en viñetas dos veces.

v4 arregla todo eso y mueve la lógica de negocio a Python, donde es fácil corregir un bug sin tocar once flujos de n8n.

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
| `BACKEND` | `sheets` \| `odoo` | Dónde viven stock, pedidos y envíos |
| `FACTURACION` | `pdf` \| `externo` | PDF propio, o el servicio que ya tenga el cliente |
| `LOGISTICA` | `simulada` \| `odoo` | Simulador de demo vs. Inventario real de Odoo |
| `DEMO_MINUTOS_ENTREGA` | `10` | Comprime días a minutos para la demo |
| `PAGO_AUTOVALIDAR` | `true` \| `false` | Demo aprueba solo; producción lo revisa el vendedor |
| `IA_ORDEN` | lista | Orden de rotación de modelos |

---

## Despliegue — Google Cloud Run (recomendado)

Cloud Run arranca en 2-5 s (vs. ~50 s de Render free). La cuenta de servicio para Sheets sale de la misma consola.

```bash
# 1. Construir y publicar la imagen
gcloud builds submit --tag gcr.io/MI_PROYECTO/chatbot-odoo v4/api/

# 2. Desplegar
gcloud run deploy chatbot-odoo \
  --image gcr.io/MI_PROYECTO/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "$(cat v4/api/.env | grep -v '^#' | tr '\n' ',')"

# 3. Tick de logística — Cloud Scheduler cada minuto
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" \
  --uri "https://TU-URL/logistica/tick" \
  --message-body "{}" \
  --headers "x-api-key=TU_API_TOKEN"
```

### Alternativa — Render / Fly.io

El `Dockerfile` es estándar. Solo cambia las variables de entorno en el dashboard.
Para el tick de logística, activar el flujo n8n `05-tick-logistica.json`.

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

## Guion de demo (10 minutos)

1. **Catálogo** — *"¿qué balatas tienen para Nissan Versa?"* → responde con 2 opciones, en prosa, no en lista
2. **Carrito** — *"deme 2 balatas delanteras"* → carrito guardado
3. **Pedido** — *"confirmo"* → comprobante PDF en el chat con los datos de pago
4. **Pago** — enviar una foto de comprobante → factura PDF en segundos
5. **Logística** — *"¿cuándo llega?"* → enlace de mapa con posición en tiempo real
6. **Entrega** — el bot pregunta si llegó → cliente confirma → cierre del ciclo

Demostrar los switches en vivo:
- Cambiar `PAGO_AUTOVALIDAR=false` → el pago requiere aprobación del vendedor
- Cambiar `DEMO_MINUTOS_ENTREGA=1` → el pedido "llega" en 60 segundos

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
