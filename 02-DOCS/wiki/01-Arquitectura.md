---
id: okf/chatbot-odoo/arquitectura
type: architecture
title: Chatbot Odoo — arquitectura
status: active
---

# Chatbot Odoo — arquitectura

## 1. Resumen

`v5` es un motor de ventas conversacional. La lógica de negocio vive en Python; n8n funciona como tubería entre los canales y la API. El sistema busca productos de repuestos, arma carritos, valida identidad y condiciones comerciales, registra pedidos, procesa pagos, emite documentos, actualiza envíos y registra eventos para analítica.

La separación decisiva es:

1. **Estado transaccional de negocio:** clientes, carrito, pedidos, envíos, inventario y pagos parciales.
2. **Trazabilidad analítica:** hechos inmutables de conversación, venta, pago, despacho y atribución.
3. **Canal:** transporte de entrada/salida; no debe decidir reglas comerciales.

## 2. Diagrama lógico

```text
Telegram / WhatsApp
        │
        ▼
 n8n: entrada y salida
        │ POST /chat, /pagos/comprobante
        ▼
 FastAPI / Python (v5/api/main.py)
        │
        ├─ gates deterministas: consentimiento, identificación, NIT, KYC
        ├─ agente IA + tool calling + memoria corta
        ├─ catálogo, carrito, pedido, pago, perfil y envíos
        ├─ ciclo de pago/facturación/despacho
        └─ registro de eventos y atribución
             │                         │
             ▼                         ▼
  Backend de negocio              Firestore/memoria
  Sheets / Odoo / memoria         eventos y analítica
             │                         │
             ▼                         ▼
       Inventario/ERP             Panel Next.js
       y datos operativos         /analitica/*
```

El panel de aprobación de pagos (`GET /panel`) es distinto del panel comercial Next.js. El primero está embebido en la API; el segundo es una aplicación frontend separada.

## 3. Versiones del monorepo

| Generación | Ubicación | Rol | Observación |
|---|---|---|---|
| v4 | `v4/` | Servicio anterior | Se conserva separado y no debe confundirse con el runtime de v5. |
| v5 | `v5/` | Implementación vigente de esta rama | Servicio previsto como `chatbot-odoo-v5`; añade consentimiento, crédito, KYC, 2FA, Wompi, vehículo, bodegas, eventos y panel. |

La coexistencia es por servicio/routing, no por importar ambos runtimes dentro de un mismo proceso.

## 4. Componentes de ejecución

### API y ciclo de vida

- `v5/api/main.py` crea la aplicación FastAPI `app` y registra todos los endpoints.
- El `lifespan` construye `Config`, backend, rotador de IA, memoria de conversación, herramientas y notificador.
- El backend de negocio y el registro de eventos se mantienen como singletons de proceso.
- El catálogo se precalienta al iniciar y se refresca en segundo plano cada 15 segundos.
- El buffer de `/stock/sync` agrupa cambios de Odoo y los vuelca con debounce para evitar una escritura por producto.
- Al apagar el proceso se intenta drenar eventos pendientes y vaciar el buffer de stock.

### Configuración

`v5/api/config.py` centraliza la lectura de variables de entorno. Los switches principales son:

| Variable | Valores observados | Efecto |
|---|---|---|
| `BACKEND` | `sheets`, `odoo`, `memoria` | Fuente del estado de negocio. |
| `EVENTOS` | `memoria`, `firestore` | Almacén de eventos y atribuciones. |
| `MODO_SIMULADO` | booleano | Fuerza memoria y permite desarrollo sin credenciales externas. |
| `CANAL` | `telegram`, `whatsapp` | Canal por defecto. |
| `FACTURACION` | `pdf`, `externo` | PDF propio o servicio de facturación externo. |
| `LOGISTICA` | `simulada`, `odoo` | Simulador temporal o estados de Odoo. |
| `PAGO` | `comprobante`, `wompi` | Comprobante revisable o webhook Wompi. |
| `PAGO_AUTOVALIDAR` | booleano | Solo aplica al modo de comprobante; en producción debe revisarse con cuidado. |
| `HABEAS_DATA_MODO` | `explicito`, `implicito` | Forma del consentimiento inicial. El valor por defecto es explícito. |
| `IA_ORDEN` | lista separada por comas | Orden de proveedores compatibles con OpenAI. |
| `IA_PRESUPUESTO_TOTAL_S` | segundos | Techo de toda la rotación IA; por defecto 40 s. |
| `RESERVA_TTL_HORAS` | horas | Vencimiento de la reserva sin pago. |
| `FLETE_PCT` | porcentaje | Flete provisional calculado sobre subtotal. |
| `PANEL_ANALITICA_ORIGEN` | origen CORS | Habilita el panel Next.js desde otro origen. |

Las credenciales sensibles incluyen `API_TOKEN`, `CONFIG_ADMIN_TOKEN`, `ANALITICA_TOKEN`, claves IA, Google, Odoo, Wompi y Gmail. No se documentan valores concretos en esta wiki.

## 5. Persistencia real

### Google Sheets

Es el backend de negocio por defecto. Se usan dos documentos lógicos:

- **Inventario:** normalmente `SHEETS_INVENTARIO_DOCUMENTO_ID`, pestaña `Stock_Real`, alimentado por Odoo; el bot lo trata como solo lectura cuando está separado.
- **Operativo:** `SHEETS_DOCUMENTO_ID`, con clientes, condiciones comerciales, carritos, pedidos, envíos, consentimientos, perfiles y pagos parciales.

Las pestañas relevantes son `Clientes`, `Clientes_Seguridad`, `Condiciones_Comerciales`, `Consentimientos`, `Perfil_Cliente`, `Carritos`, `Pedidos`, `Envios` y `Pagos_Parciales`. El backend traduce filas a los modelos de `v5/api/modelos.py`.

Google Sheets no ofrece transacciones de fila en este diseño. `BackendSheets` lee, modifica y reescribe pestañas completas; usa un candado dentro del proceso, por lo que el despliegue documentado exige una sola instancia.

### Firestore

Es opcional y se usa para el almacén de eventos cuando `EVENTOS=firestore`. Las colecciones observadas son:

- `eventos`
- `atribuciones`

Si Firestore no puede construirse, el código cae a memoria y continúa el bot; esto conserva la venta pero puede perder trazabilidad persistente.

### Memoria

`BackendMemoria` y `AlmacenMemoria` sirven para tests, demo local y `MODO_SIMULADO`. Se pierde todo al reiniciar el proceso.

### No existe una base SQL

No hay PostgreSQL, MySQL, SQLite, Prisma, SQLAlchemy, Django ORM ni migraciones. La persistencia actual es Sheets/Firestore/memoria, con Odoo como sistema externo opcional.

## 6. Flujo conversacional

El request `/chat` no entrega el control completo a la IA. Primero ejecuta gates deterministas y persiste el cliente en cada transición bloqueante:

```text
CONSENTIMIENTO
   → IDENTIFICACION
   → TIPO / validación de cédula o NIT
   → REGISTRO si no existe ficha
   → KYC
   → ASESORIA
   → carrito y cotización
   → resumen + confirmación inequívoca
   → pedido reservado
   → pago / 2FA
   → factura y despacho
```

El cierre de pedido se intercepta antes del agente cuando hay un resumen pendiente. La confirmación se calcula sobre un hash de líneas y total; si el carrito cambió, un “sí” anterior no sirve.

El estado conversacional persistido en `Cliente` sobrevive a requests HTTP separados. La memoria de la IA solo conserva texto de los últimos turnos; carrito, pedidos, envíos y perfil se releen del backend en cada turno.

## 7. IA y degradación

`ia/rotador.py` usa proveedores con protocolo compatible con OpenAI. La rotación:

1. omite proveedores sin clave;
2. clasifica fallos de red, timeout, 429, 5xx, autenticación y generación malformada;
3. puede reparar una generación de tool calling;
4. aplica circuit breaker por proveedor;
5. limita el tiempo total para no exceder el timeout de n8n;
6. intenta una respuesta sin herramientas o una frase de emergencia si todos fallan.

`ia/agente.py` valida argumentos de herramientas con Pydantic. Las llamadas de herramienta no se serializan como texto en la memoria de conversación, para evitar contaminar el historial.

## 8. Inventario, reserva y stock sync

- El catálogo calcula `disponible = stock_real - comprometido` en tiempo de lectura; no guarda ese derivado en Sheets.
- Los estados `PENDIENTE_PAGO`, `PAGO_EN_REVISION`, `PAGADO` y `FACTURADO` comprometen stock.
- `/stock/sync` acepta un producto, una lista o `{ "productos": [...] }`, normaliza campos de Odoo y los agrupa en `_stock_pendiente`.
- El flush mezcla cambios por `default_code`, preservando campos enriquecidos cuando Odoo no los envía.
- El buffer está en RAM: una caída antes del flush obliga a esperar el siguiente ciclo de sincronización.

## 9. Pago, factura y despacho

### Modo comprobante

El cliente envía una imagen a n8n; n8n llama `/pagos/comprobante`. Según `PAGO_AUTOVALIDAR`, el pedido se aprueba automáticamente o queda `PAGO_EN_REVISION` para el vendedor.

### Modo Wompi

La única fuente de verdad es el webhook firmado `/pagos/webhook`. Los eventos aprobados se convierten en `PagoParcial`, se deduplican por `evento_id`, se acumulan hasta cubrir el total y solo entonces se factura/despacha. Un pedido `EXPIRADO` no aplica automáticamente un pago tardío.

### 2FA

Si el cliente tiene correo en su ficha, se genera un OTP por Gmail y el despacho exige verificación. Los límites son TTL, intentos máximos y reenvíos máximos.

### Facturación

- `FACTURACION=pdf`: motor PDF propio, numeración consecutiva y leyenda de soporte comercial.
- `FACTURACION=externo`: llama a `FACTURA_EXTERNA_URL`; si el servicio falla, el flujo conserva el fallback de factura propia.
- El código no implementa factura electrónica DIAN.

## 10. Logística

Con `LOGISTICA=simulada`, el envío progresa según tiempo, no por contador de ticks. Los estados son `CONFIRMADO`, `PREPARANDO`, `EN_RUTA`, `CERCA`, `ENTREGADO_PENDIENTE`, `RECIBIDO_OK` y `RECIBIDO_NO`. El mapa se interpola entre origen y destino.

`POST /logistica/tick` debe ser llamado por Cloud Scheduler, cron o n8n. `POST /reservas/tick` libera pedidos cuyo TTL venció. Ambos son idempotentes en el código, pero su ejecución periódica depende de infraestructura externa.

Con `LOGISTICA=odoo`, `BackendOdoo` traduce estados de `stock.picking` y usa Odoo como fuente de envíos.

## 11. Canales y n8n

n8n recibe el mensaje del canal, llama a la API y entrega los objetos `Mensaje`. La API sigue siendo la autoridad para el texto, PDFs, plantillas, pagos y decisiones comerciales.

En el árbol hay flujos `v1` y `v2`. Los `v2` tienen nombres descriptivos y el flujo de entrada apunta a un endpoint v5 concreto; los `v1` son la versión anterior y varios usan variables de entorno. La selección real de workflows activos es una cuestión operativa que no puede probarse solo leyendo el repo.

Telegram tiene una ruta implementada. WhatsApp tiene tipos y routing previstos, pero el propio README/plan marca la rama nativa y plantillas Meta como trabajo pendiente.

## 12. Paneles

### Panel de pagos

`GET /panel` devuelve un HTML autocontenido. Usa `/pagos/pendientes` y `/pagos/aprobar` con `API_TOKEN`, se actualiza cada cinco segundos y construye el DOM con `textContent` para evitar XSS almacenado.

### Panel comercial

`v5/panel` es una aplicación Next.js/React sin backend propio. Guarda URL y token en `localStorage`, llama directamente a `/analitica/*` y requiere:

- `ANALITICA_TOKEN` o el fallback documentado a `CONFIG_ADMIN_TOKEN`;
- `PANEL_ANALITICA_ORIGEN` en CORS;
- una API v5 accesible desde el navegador.

Expone dashboard, embudo, atribución, cross-sell, conversaciones y detalle por cliente.

## 13. Despliegue observado

El contenedor de la API parte de `python:3.12-slim`, instala `v5/api/requirements.txt`, copia el código bajo `/app/api/` y ejecuta `uvicorn api.main:app` con el `PORT` inyectado por la plataforma. El diseño de Sheets requiere `--max-instances 1`; escalar horizontalmente sin migrar el estado de escritura reabre pérdida de pedidos y carreras de consecutivos.

Los detalles de Cloud Run, cron, n8n y Odoo están en `v5/DESPLIEGUE.md`, pero algunas instrucciones aún apuntan a `v4`; ver [[wiki/04-Problemas-Conocidos]].

## 14. Decisiones relacionadas

- `v5/docs/adr/0001-habeas-data-consentimiento-implicito.md`
- `v5/docs/adr/0002-cierre-de-pedido-determinista.md`
- `v5/docs/adr/0003-vigilante-deteccion-y-alerta-automatica.md`
