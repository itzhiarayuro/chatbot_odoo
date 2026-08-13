# Troubleshooting — v4

Errores comunes y cómo resolverlos sin hacer llamadas innecesarias a Claude Code.

---

## Demo local

### `MODO_SIMULADO=true python -m api.demo_local` no arranca

**Error: `ModuleNotFoundError: No module named 'api'`**

```bash
# Estás fuera de v4/. Solución:
cd v4/
MODO_SIMULADO=true python -m api.demo_local
```

**Error: `No module named 'fastapi'`**

```bash
pip install -r api/requirements.txt
MODO_SIMULADO=true python -m api.demo_local
```

**Error: `ImportError: cannot import name 'X' from 'api.Y'`**

→ El nombre de función/clase cambió o no existe. Revisar:
- `buscar_productos` → cambió a `buscar` (en `herramientas/catalogo.py`)
- `obtener_carrito` → cambió a `leer_carrito` (en backend)
- `_carrito` es privado, usarlo solo en tests

---

## Tests

### `pytest` no encuentra tests

```bash
cd v4/
MODO_SIMULADO=true pytest api/tests/ -v
```

**Error: `No such file or directory: 'api/tests/conftest.py'`**

→ Estás fuera de `v4/`. Solución: `cd v4/` primero.

### Tests fallan con `ImportError`

**Error: `ImportError: cannot import name 'buscar_productos' from 'api.herramientas.catalogo'`**

→ Cambió a `buscar`. Revisar `v4/api/tests/test_catalogo.py` línea 9.

**Error: `ModuleNotFoundError: No module named 'pytest_asyncio'`**

```bash
pip install pytest-asyncio
```

### Un test específico falla

```bash
# Ejecutar solo ese test
MODO_SIMULADO=true pytest api/tests/test_carrito.py::test_agregar_producto_valido -v

# Ver el error completo
MODO_SIMULADO=true pytest api/tests/test_carrito.py::test_agregar_producto_valido -vv
```

---

## API FastAPI local

### `uvicorn api.main:app --reload` no arranca

**Error: `[Errno 48] Address already in use`**

→ Puerto 8000 ocupado. Soluciones:
```bash
# Usar otro puerto
uvicorn api.main:app --reload --port 8001

# O matar el proceso que usa 8000
lsof -i :8000
kill -9 PID
```

**Error: `ModuleNotFoundError: No module named 'fastapi'`**

```bash
pip install -r api/requirements.txt
```

### API responde 500

**Error interno no especificado en el body**

→ Ver los logs de uvicorn. Típicamente:
- **Falta variable de entorno:** revisar `.env` existe y tiene `SHEETS_DOCUMENTO_ID`, `GROQ_API_KEY`, etc.
- **Backend quebrado:** si usas `BACKEND=sheets`, validar que Google Sheets esté accesible.

**Solución rápida (modo simulado):**
```bash
MODO_SIMULADO=true uvicorn api.main:app --reload
# Esto levanta con Backend en memoria, sin credenciales externas
```

### `POST /chat` devuelve timeout

→ La IA se está tardando. Causas:
1. Red lenta o sin conexión a Groq / NVIDIA.
2. Proveedor en cuarentena (circuit breaker). Revisar logs.
3. Prompt demasiado largo (historial sin podar). Reducir `IA_TURNOS_MEMORIA`.

**Solución:**
```bash
# Aumentar timeout
IA_TIMEOUT_S=60 uvicorn api.main:app --reload

# O modo simulado (sin IA real)
MODO_SIMULADO=true uvicorn api.main:app --reload
```

### `POST /pagos/comprobante` no procesa

**Error: `No hay pedido pendiente de pago`**

→ El cliente debe tener un pedido en estado `PENDIENTE_PAGO`. Crear uno primero en la demo.

**Error: `imagen_b64` es None o inválido**

→ La foto no se descargó bien. Validar que sea base64 válido:
```python
import base64
# Esto no debe lanzar excepciones
base64.b64decode(tu_imagen_b64)
```

---

## Google Sheets (backend)

### `BackendSheets` no conecta

**Error: `FileNotFoundError: SHEETS_DOCUMENTO_ID not set`**

→ Variable de entorno falta. En `.env`:
```
SHEETS_DOCUMENTO_ID=1ABC...xyz
```

Obtener el ID de la URL:
```
https://docs.google.com/spreadsheets/d/1ABC...xyz/edit
                                        └─ es este
```

**Error: `Credentials not found`**

→ Dos opciones:

1. **Cloud Run (recomendado):** usa ADC (Application Default Credentials) automáticamente. Solo configura `SHEETS_DOCUMENTO_ID`.

2. **Local:** descarga JSON de cuenta de servicio en Google Cloud Console:
   ```bash
   export SHEETS_CREDENCIALES_JSON='{"type":"service_account",...}'
   ```
   (Todo en una línea, sin saltos)

**Error: `Permission denied: user does not have access to this spreadsheet`**

→ Compartir el Sheet con el email de la cuenta de servicio (`client_email` en el JSON).

### Stock desactualizado

→ El caché tiene 20 segundos. Si cambias la Sheet, esperar 20 s o:
```bash
curl -X POST http://localhost:8000/stock/sync \
  -H "x-api-key: tu_token"
```

---

## PDF

### PDF no genera

**Error: `TypeError: PDF generator got invalid value for X`**

→ Revisar que `config` tenga valores válidos:
```python
from v4.api.config import Config
cfg = Config()
print(cfg.negocio_nombre, cfg.moneda, cfg.iva_pct)
```

Los campos requeridos son:
- `NEGOCIO_NOMBRE`
- `NEGOCIO_NIT`
- `NEGOCIO_DIRECCION`
- `MONEDA`

### PDF tiene caracteres rotos

→ PDF 1.4 usa Helvetica + WinAnsiEncoding (covers español). Si aún hay problemas, revisar que el texto no tenga caracteres fuera de Latin-1.

---

## n8n

### Flujos no se ejecutan

**Error: "Webhook not found"**

→ Webhook IDs en los JSONs son stubs. Al importar en n8n, genera webhooks nuevos.

**Error: "API_URL variable not set"**

→ Configurar en n8n → Settings → Environment variables:
- `API_URL` = URL de Cloud Run
- `API_TOKEN` = el mismo que en el `.env` de la API

### Foto del pago no se descarga

**En flujo 03:**

→ Revisar que Telegram Bot Token esté configurado en n8n. Flujo hace:
1. Obtener `file_id` de la foto
2. Llamar a Telegram API para bajar el archivo
3. Pasar `imagen_b64` a `POST /pagos/comprobante`

Si falla en paso 1 o 2, error en los nodos "Obtener archivo" o "Descargar imagen".

---

## Cloud Run

### Despliegue falla

**Error: `Building docker image: FAILED`**

→ El Dockerfile no encuentra los archivos. Asegúrate de estar en la raíz:
```bash
gcloud builds submit --tag gcr.io/MI_PROYECTO/chatbot-odoo v4/api/
```

**Error: `Deployment timeout`**

→ Cloud Run tardó más de 10 minutos. Typical causas:
- Dockerfile descarga dependencias pesadas (no ocurre, es pequeño)
- Registry es lenta (suele ser rápida)

Retry:
```bash
gcloud run deploy chatbot-odoo --image gcr.io/...
```

### API levanta pero `POST /chat` da 500

**Típico: `ProveedorIA sin llaves`**

→ Cloud Run levanta pero sin credenciales de IA. En el `.env` que pasaste:
```bash
# No puede estar vacío
GROQ_API_KEY=gsk_...
```

**Solución:**
```bash
gcloud run deploy chatbot-odoo \
  --image gcr.io/... \
  --update-env-vars GROQ_API_KEY=gsk_...
```

---

## Desarrollo

### Quiero agregar una herramienta

1. Crear archivo `v4/api/herramientas/mi_herramienta.py`
2. Implementar `_mi_funcion(entrada: MiEntrada, ctx: Contexto) -> str` (o tuple si emite Mensajes)
3. Crear `Herramienta` object en `herramientas()` function
4. Importar en `v4/api/herramientas/__init__.py` en `todas()`
5. Test en `v4/api/tests/test_mi_herramienta.py`

Ver `herramientas/carrito.py` como ejemplo.

### Quiero cambiar un estado de logística

→ Editar `HITOS` en `v4/api/logistica/simulador.py`:
```python
HITOS: list[tuple[float, EstadoEnvio]] = [
    (0.00, EstadoEnvio.CONFIRMADO),
    (0.10, EstadoEnvio.PREPARANDO),  # ← aquí, fracciones de 0 a 1
    ...
]
```

Retest:
```bash
MODO_SIMULADO=true pytest api/tests/test_logistica.py -v
```

### Quiero cambiar el prompt del asesor

→ Editar `v4/api/ia/persona.py`. Las reglas están en constantes:
- `BASE` — tono y estilo
- `FLUJO_VENTA` — ciclo de venta
- `construir_sistema()` — inyecta contexto dinámico

---

## Limpiar todo

```bash
# Eliminar cachés Python
find v4/ -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null

# Eliminar tests cache
rm -rf v4/api/.pytest_cache

# Resetear `.env` a defaults
cp v4/api/.env.ejemplo v4/api/.env

# Resetear backend en memoria
rm -rf v4/api/tests/.sheets_cache  # si existe
```

---

## No encuentro la solución acá

Antes de consultar a Claude Code:

1. Revisar el traceback completo (`-vv` en pytest, logs de uvicorn)
2. Verificar que estés en `v4/` y que `MODO_SIMULADO=true` si no necesitas credenciales externas
3. Revisar `CLAUDE.md` en la raíz para decisiones de diseño
4. Revisar `v4/README.md` para despliegue

Si el error persiste, consultar con contexto:
```
"Estoy en v4/, corrí [comando exacto], obtuve [error exacto], ya revisé [qué ya revisaste]"
```

Así se gasta menos contexto.
