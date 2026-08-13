# AGENTS.md

Fuente de verdad para cualquier agente (Claude Code, OpenCode, Grok CLI, Cursor…).
**Léelo entero. Es corto a propósito.** Todo lo demás se lee solo si hace falta.

## Qué es

Bot de ventas de repuestos. **v4** es la versión viva: motor en Python (FastAPI) que
hace todo el negocio; n8n solo recibe y envía mensajes.

`v2/` y `v3/` son histórico. **No los toques.**

## Dónde está cada cosa

```
v4/api/
  main.py          endpoints: /chat, /pagos/comprobante, /logistica/tick, /stock/sync, /health
  config.py        TODOS los switches. Ningún otro archivo lee os.environ.
  modelos.py       Producto, Carrito, Pedido, Envio, Mensaje, estados
  ciclo.py         pago → factura → despacho. Switch FACTURACION vive acá.
  ia/              rotador.py (failover) · agente.py (tool loop) · persona.py (prompt)
  herramientas/    catalogo · carrito · pedidos · envios · recomendaciones
  backends/        base.py (interfaz) · memoria · sheets · odoo
  documentos/      PDF sin dependencias externas
  logistica/       simulador por tiempo transcurrido
  canales/         notificador → n8n
  tests/           27 tests, corren sin credenciales
v4/n8n/            5 flujos delgados (01 entrada · 02 enviar · 03 pago · 04 proactivo · 05 tick)
```

## Comandos

```bash
cd v4
MODO_SIMULADO=true pytest api/tests/ -v      # 27 tests, sin credenciales
MODO_SIMULADO=true python -m api.demo_local  # demo completa punta a punta
uvicorn api.main:app --reload                # servidor local
```

Los tests **deben pasar** antes de cualquier push. Si tu cambio los rompe, el
cambio está mal, no el test.

## Los switches (el corazón del producto)

Todo se cambia con **una variable** en `.env`. Es el argumento de venta: el
cliente compra Odoo de pago y solo se toca `BACKEND=odoo`.

| Variable | Valores |
|---|---|
| `BACKEND` | `sheets` \| `odoo` \| `memoria` |
| `CANAL` | `telegram` \| `whatsapp` |
| `FACTURACION` | `pdf` \| `externo` |
| `LOGISTICA` | `simulada` \| `odoo` |
| `PAGO_AUTOVALIDAR` | `true` \| `false` |
| `DEMO_MINUTOS_ENTREGA` | minutos (comprime el ciclo para demos) |
| `IA_ORDEN` | `groq,nvidia,groq_respaldo` |

## Reglas duras (romper esto revive bugs ya resueltos)

1. **La memoria guarda solo texto.** Nunca serializar `tool_calls` dentro de
   `content`. Eso fue lo que causó el `failed_generation` que tumbó la demo.
2. **El teléfono sale de `Contexto`, jamás de los argumentos del LLM.** Es lo
   que impide que un cliente vea el carrito de otro.
3. **Todo pasa por la interfaz `Backend`.** Nada de llamar a Sheets u Odoo directo.
4. **Solo `config.py` lee `os.environ`.**
5. **n8n no decide nada.** Si aparece lógica de negocio en un JSON de n8n, va en Python.
6. **El stock se revalida justo antes de escribir el pedido** (anti-sobreventa).
7. **Nunca mostrar un error crudo al cliente.** Si fallan todos los proveedores de
   IA, sale la frase de emergencia de `persona.py`.

## Flujo de trabajo

- Planificar antes de escribir código en cambios grandes.
- Un cambio por sesión. No mezclar features.
- Correr los tests antes de commitear.
- Al terminar algo importante: actualizar `AIMemory/ESTADO.md` y añadir una
  línea a `AIMemory/work.log`.

## Memoria entre sesiones

Antes de trabajar, lee **`AIMemory/ESTADO.md`** (qué hay hecho, qué sigue, qué
está roto). Si necesitas historia, `AIMemory/work.log`.

El protocolo completo está en `AIMemory/PROTOCOLO.md` — solo si vas a escribir ahí.

## Documentación profunda (leer solo cuando haga falta)

| Necesito… | Archivo |
|---|---|
| Desplegar, guion de demo | `v4/README.md` |
| Un error concreto | `v4/TROUBLESHOOTING.md` |
| Por qué está diseñado así | `v4/DECISIONES.md` |

**No cargues estos archivos "por si acaso".** Ábrelos cuando el problema lo pida.
