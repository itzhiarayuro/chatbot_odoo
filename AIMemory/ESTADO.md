# Estado del proyecto

> Este archivo es lo primero que lee cualquier agente. Mantenlo **corto** (<50 líneas).
> Actualizado: 2026-08-15

## Dónde va el proyecto

v4 **desplegado en producción por primera vez** (Cloud Run), con la sincronización
de stock desde Odoo confirmada funcionando de punta a punta. Documentación por
capas: AGENTS.md (siempre), ESTADO.md (aquí), `v4/DESPLIEGUE.md` (multi-nube y
Odoo), detalles bajo demanda. 27 tests en verde.

## Qué funciona hoy

- Rotación de IA con failover y circuit breaker — probado en producción con Groq real
- Búsqueda difusa de productos (arreglado el bug de "balatas")
- Carrito persistente con validación de stock
- Ciclo completo: pedido → comprobante PDF → pago → factura PDF → despacho
- Simulador de logística idempotente con enlace de mapa — Cloud Scheduler corriendo cada minuto
- Backends: memoria (listo), Sheets (listo, en uso en producción), Odoo (escrito, sin probar contra instancia real — ver nota abajo)
- `/stock/sync` implementado y probado en producción: buffer + flush por lotes (Odoo manda un webhook por producto; ver DECISIONES.md), acepta clave por header o por query param (necesario para Odoo Online plan gratuito)
- Catálogo caliente en memoria: un background task refresca el caché cada 15 s, así el chat lee de RAM y no espera a Sheets (respuesta ~6 s → ~3 s con ~2.000 productos). Ver DECISIONES.md.
- `BackendSheets._escribir_todo` ahora escribe-y-luego-limpia (antes limpiaba-y-luego-escribía; un 429 vaciaba el catálogo entero — pasó una vez)
- Demo local sin credenciales: `MODO_SIMULADO=true python -m api.demo_local`
- Guía completa de despliegue multi-nube (Cloud Run, Docker propio, AWS, Azure, DigitalOcean) en `v4/DESPLIEGUE.md`, incluyendo el paso a paso confirmado para conectar Odoo Online free

## Qué falta

**Código pendiente:**
- [ ] Probar `BackendOdoo` contra una instancia real (nunca se ha ejecutado). Nota: el cliente actual tiene Odoo Online plan gratuito, sin módulo de Inventario ni API externa (XML-RPC) habilitada — para este cliente `BACKEND=sheets` es la opción correcta, no un paso pendiente. Esto solo aplica si aparece un cliente con Odoo de pago.
- [ ] WhatsApp es un stub en el flujo 02 — falta la Cloud API de Meta
- [ ] Proactivo (carrito quieto 2 h, cotización sin respuesta 24 h) está en config pero no implementado
- [ ] `PAGO_LEER_COMPROBANTE` (modelo de visión que lee el monto) está en config, sin implementar

**Configuración pendiente (próximo cliente):**
- [ ] El README original tenía dos bugs de documentación ya corregidos: `/stock/sync` no guardaba nada (era un stub) y Cloud Scheduler estaba documentado con `--http-method GET` cuando el endpoint real es `POST`. Ya no deberían repetirse si se sigue `v4/DESPLIEGUE.md`.

## Trampas conocidas

- Los nombres cambiaron respecto a versiones anteriores: es `buscar()` no
  `buscar_productos()`, y `leer_carrito()` no `obtener_carrito()`.
- Al simular tiempo en tests de logística hay que mover `creado_en` **y** `eta_at`
  juntos, si no `avance()` calcula mal.
- `v2/` y `v3/` son histórico, no se tocan.
- El `Dockerfile` copia `api/` como paquete (`COPY . ./api/`, corre `uvicorn
  api.main:app`) — si alguna vez alguien lo "simplifica" a `main:app` con el
  código aplanado, rompe los imports relativos de todo `api/`. Ya pasó una vez
  (ver `DECISIONES.md`, sección Dockerfile).
- El Google Sheet de destino (`BACKEND=sheets`) necesita las 5 pestañas creadas
  a mano de antemano, con encabezados exactos — el backend no las crea solo. La
  columna de stock se llama `stock_real` en el Sheet, aunque Odoo la mande como
  `qty_available` en el payload. Tabla completa en `v4/DESPLIEGUE.md` sección D.

## Documentación completa

- **AGENTS.md** (148 líneas): qué es, dónde está cada cosa, comandos, switches, reglas duras
- **v4/README.md**: guía paso a paso (qué hace, cómo usar, cómo cambiar switches, demo, troubleshooting)
- **v4/DESPLIEGUE.md**: multi-nube, los dos modelos de negocio, conectar Odoo (free y de pago), cómo delegarle el deploy a un agente de IA
- **v4/DECISIONES.md**: por qué está diseñado así (historia, arquitectura, trade-offs)
- **v4/TROUBLESHOOTING.md**: errores específicos y soluciones
- **AIMemory/**: estado compartido entre sesiones (este archivo + work.log)

Cualquier agente en cualquier terminal (Claude Code, OpenCode, Grok CLI) puede:
1. Leer AGENTS.md + ESTADO.md (2 minutos)
2. Seguir desde donde se dejó, con contexto completo

## Siguiente paso sugerido

Probar el ciclo completo por Telegram con datos reales (ya hay stock real
sincronizado desde Odoo), y evaluar si conviene implementar la validación
automática de pagos (`PAGO_LEER_COMPROBANTE`) antes de llevar esto a un
segundo cliente.
