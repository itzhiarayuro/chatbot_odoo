# Claude Code — Contexto del proyecto

Cuando clones este repo y abras una sesión de Claude Code, este archivo define el contexto automáticamente.

## Qué es esto

**Chatbot Odoo v4** — motor de ventas en Python (FastAPI) + n8n como tubería delgada.

Nació porque el bot v2 se cayó en una presentación con `failed_generation` de Groq. Raíz: n8n guardaba `tool_calls` como texto en el historial, el modelo lo leía, aprendía a imitarlo, y producía llamadas malformadas.

Solución: **lógica de negocio en Python**, **n8n solo recibe/envía**.

## Estructura

```
v4/
  api/                    Motor Python (FastAPI)
    main.py               Endpoints: /chat, /pagos/comprobante, /logistica/tick, /stock/sync
    config.py             TODOS los switches del sistema en un solo archivo
    ia/                   IA con rotación y failover
      rotador.py          Groq → NVIDIA → respaldo; circuit breaker; reparación de failed_generation
      agente.py           Memoria que guarda solo texto (nunca tool_calls); validación Pydantic
      persona.py          Asesor "Andrés" — reglas contra repetición y catálogo en viñetas
    herramientas/         Catálogo, carrito, pedidos, pagos, envios, recomendaciones
    backends/             Interface común; hoy Sheets, mañana Odoo
    documentos/           PDF 1.4 puro Python — cotización, comprobante, factura
    logistica/            Simulador por tiempo (idempotente, enlace mapa)
    canales/              Notificador → n8n
    tests/                27 tests (pytest, MODO_SIMULADO=true, sin credenciales)
    demo_local.py         Demo completa de punta a punta sin Telegram
    Dockerfile
    requirements.txt
    .env.ejemplo
  n8n/
    01-canal-entrada.json         Telegram → /chat
    02-enviar-mensaje.json        Switch Telegram/WhatsApp
    03-pago-comprobante.json      Foto pago → /pagos/comprobante
    04-notificar-proactivo.json   API empuja mensajes
    05-tick-logistica.json        Alternativa a Cloud Scheduler
  README.md               Despliegue y guion de demo
v2/, v3/                  Versiones anteriores (histórico)
```

## Los switches (lo que lo hace vendible)

Una línea en `.env` cambia: canal, backend, facturación, logística.

| Variable | Valores |
|---|---|
| `BACKEND` | `sheets` \| `odoo` |
| `CANAL` | `telegram` \| `whatsapp` |
| `FACTURACION` | `pdf` \| `externo` |
| `LOGISTICA` | `simulada` \| `odoo` |
| `PAGO_AUTOVALIDAR` | `true` \| `false` |
| `DEMO_MINUTOS_ENTREGA` | `10` (minutos) |
| `IA_ORDEN` | `groq,nvidia,groq_respaldo` |

## Desarrollo local

```bash
cd v4

# Demo sin Telegram, sin Sheets, sin llaves de IA
MODO_SIMULADO=true python -m api.demo_local

# Tests (27, todos pasan)
MODO_SIMULADO=true pytest api/ -v

# Servidor local
uvicorn api.main:app --reload --env-file api/.env
```

## Despliegue

**Google Cloud Run** (recomendado — arranca en 2-5 s, Sheets autentica automáticamente con ADC):

```bash
gcloud builds submit --tag gcr.io/MI_PROYECTO/chatbot-odoo v4/api/
gcloud run deploy chatbot-odoo \
  --image gcr.io/MI_PROYECTO/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "$(cat v4/api/.env | grep -v '^#' | tr '\n' ',')"

# Cloud Scheduler — tick cada minuto
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" \
  --uri "https://TU-URL/logistica/tick" \
  --message-body "{}" \
  --headers "x-api-key=TU_API_TOKEN"
```

**Alternativa**: Render / Fly.io (el Dockerfile es estándar).

## Flujos n8n

Importar en este orden, son delgados (sin lógica de negocio):

1. **01-canal-entrada** → Telegram webhook → POST /chat → responde
2. **02-enviar-mensaje** → Switch Telegram/WhatsApp (portado de v3)
3. **03-pago-comprobante** → Cliente envía foto → descarga → POST /pagos/comprobante → genera factura
4. **04-notificar-proactivo** → La API empuja mensajes (facturas, aviso de envío, etc.)
5. **05-tick-logistica** → Opcional, si no usas Cloud Scheduler

Variables de entorno en n8n:
- `API_URL` = URL de Cloud Run
- `API_TOKEN` = el mismo que en el `.env` de la API
- `N8N_WEBHOOK_ENVIAR_URL` = URL del webhook del flujo 02

## Decisiones de diseño

### Rotación de IA
- Groq es el primero. Si falla (5xx, 429, timeout), intenta NVIDIA.
- Si es `failed_generation` (el error exacto de la demo), inyecta una nota de reparación y reintenta en el mismo proveedor.
- Si falla todo, modo degradado: responde sin herramientas (mejor que error crudo).

### Memoria
- Solo texto. `tool_calls` nunca se serializa en el historial. Eso mata el envenenamiento del v2.
- Máximo 12 turnos (configurable). Se poda por pares usuario/asistente para no cortar intercambios.

### Búsqueda
- Fuzzy matching con `SequenceMatcher`. "Balatas" devuelve balatas, no todo el catálogo.
- Máximo 5 resultados, descarta similitud < 0.34.

### Carrito
- `qty` es total deseado, no incremento. Si el cliente dice "una más", manda 3 (no 1+2).
- Valida stock antes de agregar.

### Pedidos
- Re-valida stock justo antes de escribir en el backend. Elimina sobreventa con dos clientes simultáneos.
- Genera comprobante PDF con datos de pago al crear.

### Pagos
- Switch `PAGO_AUTOVALIDAR=true` (demo aprueba solo) / `false` (vendedor aprueba).
- Se conecta a servicio externo si `FACTURACION=externo` y hay URL configurada; si falla, cae al PDF propio.

### Logística
- Máquina de estados por **tiempo transcurrido**, no contador. Idempotente: ticks perdidos no duplican avisos.
- `DEMO_MINUTOS_ENTREGA=10` comprime días a minutos para demostración.
- Enlace Google Maps con posición interpolada entre bodega y destino.

## Errores comunes

### `ImportError: cannot import name 'X'`
→ Revisar que el nombre de función/clase existe en el archivo. Ejemplo: `buscar_productos` no existe, es `buscar`.

### `MODO_SIMULADO=true` no levanta el backend
→ Asegúrate de estar en `v4/` y que `__pycache__` esté limpio: `find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null`

### Tests fallan con "Config not found"
→ Requieren `pytest` y `pytest-asyncio`. Instalar: `pip install -r v4/api/requirements.txt`

### PDF no genera
→ Verificar que el `config` tenga valores válidos en `NEGOCIO_NOMBRE`, `MONEDA`, etc. El PDF no falla silenciosamente, lanza excepción si falta algo.

### `/chat` devuelve 500
→ Ver logs. Típicamente: IA sin proveedor configurado, o backend quebrado.

### `POST /pagos/comprobante` no procesa la foto
→ Validar que `imagen_b64` sea base64 válido (no raw bytes).

## Contexto para Carlos Toquens

Si encontrás algo roto o necesitás una feature nueva:

1. **Primero**, revisar este documento.
2. **Segundo**, correr `MODO_SIMULADO=true pytest v4/api/tests/ -v` para aislarte del estado externo.
3. **Tercero**, si es un bug en Python, hay 27 tests que pasaban antes — tu cambio probablemente quebró algo.
4. **Cuarto**, consultar el README de v4 para despliegue.

No necesitás tokens para esto — todo está documentado acá.

## Roadmap

- [ ] Integración Odoo (backend completo)
- [ ] Modelo de visión para leer montos en comprobantes de pago
- [ ] Proactivo: carrito quieto 2h → retomada; sin respuesta 24h → seguimiento
- [ ] WhatsApp nativo (hoy es stub)
- [ ] Recomendaciones de producto (cruzadas, recompra)
