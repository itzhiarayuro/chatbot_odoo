# Estado del proyecto

> Este archivo es lo primero que lee cualquier agente. Mantenlo **corto** (<50 líneas).
> Actualizado: 2026-08-13

## Dónde va el proyecto

v4 **código y documentación completos en `main`** (PR #2 + PR #3). Motor Python con
negocio, n8n reducido a 5 flujos delgados. Documentación por capas: AGENTS.md
(siempre), ESTADO.md (aquí), detalles bajo demanda. 27 tests en verde.

## Qué funciona hoy

- Rotación de IA con failover y circuit breaker
- Búsqueda difusa de productos (arreglado el bug de "balatas")
- Carrito persistente con validación de stock
- Ciclo completo: pedido → comprobante PDF → pago → factura PDF → despacho
- Simulador de logística idempotente con enlace de mapa
- Backends: memoria (listo), Sheets (listo), Odoo (escrito, sin probar contra instancia real)
- Demo local sin credenciales: `MODO_SIMULADO=true python -m api.demo_local`

## Qué falta

**Configuración (no código):**
- [ ] Importar los 5 JSON de `v4/n8n/` en la instancia de n8n
- [ ] Variables en n8n: `API_URL`, `API_TOKEN`, `N8N_WEBHOOK_ENVIAR_URL`
- [ ] Credenciales: token de Telegram, `SHEETS_DOCUMENTO_ID`, `GROQ_API_KEY`
- [ ] Deploy a Cloud Run + job de Cloud Scheduler para `/logistica/tick`

**Código pendiente:**
- [ ] Probar `BackendOdoo` contra una instancia real (nunca se ha ejecutado)
- [ ] WhatsApp es un stub en el flujo 02 — falta la Cloud API de Meta
- [ ] Proactivo (carrito quieto 2 h, cotización sin respuesta 24 h) está en config pero no implementado
- [ ] `PAGO_LEER_COMPROBANTE` (modelo de visión que lee el monto) está en config, sin implementar

## Trampas conocidas

- Los nombres cambiaron respecto a versiones anteriores: es `buscar()` no
  `buscar_productos()`, y `leer_carrito()` no `obtener_carrito()`.
- Al simular tiempo en tests de logística hay que mover `creado_en` **y** `eta_at`
  juntos, si no `avance()` calcula mal.
- `v2/` y `v3/` son histórico, no se tocan.

## Documentación completa

- **AGENTS.md** (148 líneas): qué es, dónde está cada cosa, comandos, switches, reglas duras
- **v4/README.md**: guía paso a paso (qué hace, cómo usar, cómo cambiar switches, demo, troubleshooting)
- **v4/DECISIONES.md**: por qué está diseñado así (historia, architecture, trade-offs)
- **v4/TROUBLESHOOTING.md**: errores específicos y soluciones
- **AIMemory/**: estado compartido entre sesiones (este archivo + work.log)

Cualquier agente en cualquier terminal (Claude Code, OpenCode, Grok CLI) puede:
1. Leer AGENTS.md + ESTADO.md (2 minutos)
2. Seguir desde donde se dejó, con contexto completo

## Siguiente paso sugerido

Desplegar a Cloud Run y hacer la primera prueba real por Telegram siguiendo el
guion de demo de `v4/README.md` (sección "Guion de demo").
