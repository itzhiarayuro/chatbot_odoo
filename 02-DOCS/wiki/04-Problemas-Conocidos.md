---
id: okf/chatbot-odoo/problemas-conocidos
type: known-issues
title: Chatbot Odoo — problemas conocidos y pendientes
status: active
---

# Chatbot Odoo — problemas conocidos y pendientes

Esta lista distingue problemas evidenciados en el código/documentación de asuntos de infraestructura que requieren verificación externa. No se modificó ninguno durante la auditoría.

## 1. Riesgos de alta prioridad

### 1.1 Credencial de Telegram embebida en un workflow n8n

- **Evidencia:** `v5/n8n/v2/01 — Canal de entrada.json` contiene un token de bot dentro de una URL de descarga.
- **Impacto:** el secreto puede quedar expuesto en Git, exportaciones de n8n, logs o revisiones.
- **Estado:** abierto.
- **Acción recomendada:** revocar/rotar el token, retirar el valor del JSON y usar credenciales administradas por n8n. Esta wiki no reproduce el secreto.

### 1.2 Google Sheets no soporta la concurrencia distribuida de este diseño

- **Evidencia:** `BackendSheets` reescribe pestañas completas y el candado es solo de proceso; `v5/DESPLIEGUE.md` exige `--max-instances 1`.
- **Impacto:** dos instancias pueden generar el mismo consecutivo y una escritura puede borrar la de otra. Esto puede asociar un pago a un pedido equivocado.
- **Estado:** mitigado solo si se mantiene una instancia.
- **Límite:** si el tráfico requiere escalar horizontalmente, Sheets ya no es un almacén transaccional seguro para pedidos/reservas.

### 1.3 Reserva y stock no tienen una transacción distribuida

- **Evidencia:** `disponible` se calcula como stock físico menos pedidos activos; el backend de Sheets no ofrece transacciones.
- **Impacto:** bajo concurrencia real, dos clientes pueden observar el mismo stock antes de que se serialicen las escrituras.
- **Estado:** abierto estructuralmente; el candado de una instancia reduce el riesgo, pero no sustituye una base transaccional.
- **Acción recomendada:** migrar el estado crítico a Firestore/PostgreSQL/Odoo con operaciones atómicas antes de habilitar varias instancias.

### 1.4 Buffer de `/stock/sync` vive solo en RAM

- **Evidencia:** `_stock_pendiente` y el debounce están definidos en `v5/api/main.py`.
- **Impacto:** reinicio, despliegue o caída antes del flush pierde temporalmente los webhooks recibidos. Con varias instancias, cada una tendría un buffer parcial.
- **Estado:** mitigado parcialmente por el siguiente ciclo de sincronización de Odoo; no es durable.

### 1.5 Escrituras síncronas de Sheets dentro del camino de `/chat`

- **Evidencia:** `guardar_cliente`/actualizaciones de perfil pueden ejecutar I/O bloqueante mientras el request está en el event loop; `v5/DESPLIEGUE.md` lo reconoce.
- **Impacto:** una escritura lenta bloquea respuestas de otros usuarios en la misma instancia.
- **Estado:** abierto.
- **Acción recomendada:** mover I/O bloqueante al patrón `asyncio.to_thread` o usar un adaptador asíncrono/cola de persistencia.

## 2. Operación externa no demostrada desde el repositorio

### 2.1 Scheduler de logística y reservas de v5

- **Evidencia documental:** `v5/PENDIENTES.md` declara que el job existente `tick-logistica` apunta al servicio v4 y que v5 no tenía ticks de logística/reservas programados al momento de esa nota.
- **Impacto:** los endpoints existen y tienen tests, pero los envíos no avanzan solos y las reservas vencidas no se liberan si ningún scheduler externo llama los endpoints.
- **Estado:** no verificable solo con el repositorio; requiere inspeccionar Cloud Scheduler.
- **Acción recomendada:** verificar URIs de `tick-logistica-v5` y `tick-reservas-v5`, método `POST` y `x-api-key`.

### 2.2 Vigilante sin prueba real punta a punta

- **Evidencia:** `v5/PENDIENTES.md` indica que se probaron partes del circuito, pero no se observó un incidente real completo detectar → guardar → alertar.
- **Impacto:** un error de notificación o permisos puede quedar oculto hasta producción.
- **Estado:** pendiente de prueba controlada.

### 2.3 Integraciones vivas no cubiertas por tests locales

Los tests usan memoria. No demuestran por sí solos conectividad, permisos, límites ni contratos vivos de Google Sheets, Firestore, Odoo, Wompi, Telegram, WhatsApp, Gmail, n8n o Cloud Scheduler.

## 3. Funcionalidad incompleta o marcada como pendiente

### 3.1 WhatsApp nativo incompleto

`v5/README.md` y `PLAN_V5.md` marcan la rama WhatsApp/plantillas Meta como pendiente. El código conoce canal, ventana y tipo `plantilla`, pero el workflow n8n no debe considerarse una integración Meta completa hasta verificar envío real, plantillas aprobadas, opt-in y ventana de 24 horas.

### 3.2 Mensajería proactiva no implementada como producto completo

Hay configuración para carrito quieto, cotización sin respuesta y seguimiento, pero la documentación del proyecto marca esos casos como pendientes. Existe notificador y workflow, pero no debe asumirse que hay un scheduler de campañas operativo.

### 3.3 Lectura automática de comprobantes no terminada

`PAGO_LEER_COMPROBANTE` y el modelo de visión aparecen en configuración, pero el modo de comprobante no debe interpretarse como OCR/validación automática de monto salvo que se confirme la ruta de implementación.

### 3.4 Backend Odoo sin validación contra una instancia real

`BackendOdoo` está implementado por XML-RPC para productos, partners, ventas y pickings, pero `v5/README.md` declara pendiente la prueba contra Odoo vivo. Además, el adaptador limita lecturas (`500` productos/clientes y `200` pedidos/envíos) y el carrito permanece fuera del ERP.

### 3.5 Multi-tenant todavía es un scaffold

`v5/api/tenants.py` contiene un registro de tenant por defecto, pero su propio docstring indica que no está conectado a `main.py`, al singleton de configuración ni al singleton de backend. La configuración actual sigue siendo global/single-tenant.

### 3.6 Facturación electrónica fuera de alcance

El PDF propio se describe como soporte comercial y la integración externa es genérica. No hay implementación de factura electrónica DIAN ni garantía fiscal solo por seleccionar `FACTURACION=pdf`.

### 3.7 Endpoint de pago simulado descrito en el plan pero ausente

`PLAN_V5.md` describe una capa `PAGO=simulado` con `POST /pagos/simular`, pero no hay tal ruta en `v5/api/main.py` ni en el contrato observado. El modo simulado existente no equivale automáticamente a ese endpoint de pagos parciales.

## 4. Deriva y contradicciones de documentación

### 4.1 README y troubleshooting mezclan v4/v5

- `v5/TROUBLESHOOTING.md` se titula “v4”.
- Partes de `v5/README.md` usan `cd v4/`, construyen `v4/api/` y hablan de endpoints GET aunque el código v5 declara `POST` para ticks y stock sync.
- La sección de estructura del README también presenta rutas `v4/`.

**Impacto:** una persona nueva puede desplegar el servicio equivocado o probar con método/ruta incorrectos.

### 4.2 Dos generaciones de workflows n8n

`v5/n8n/v1/` y `v5/n8n/v2/` coexisten. Algunos flujos usan `API_URL`; el flujo de entrada v2 contiene un endpoint v5 concreto. No hay dentro del repo una marca inequívoca de cuál conjunto está activo en n8n.

### 4.3 Despliegue documentado apunta a v4

`v5/DESPLIEGUE.md` contiene comandos de build/deploy con `v4/api/` en secciones que describen el patrón aplicable a la API. Debe confirmarse la ruta de build real antes de redeployar.

## 5. Seguridad y límites operativos

### 5.1 `PAGO_AUTOVALIDAR` tiene default de demo

El default es `true`. En el modo comprobante esto puede aprobar una foto sin revisión humana. Producción debe usar `false` y el panel protegido; en Wompi el código impide aprobar manualmente salvo flag explícito.

### 5.2 Tokens con responsabilidades distintas

`API_TOKEN`, `CONFIG_ADMIN_TOKEN` y `ANALITICA_TOKEN` protegen superficies diferentes, pero el panel Next.js usa el fallback de configuración si no existe token analítico. El arranque lo advierte. Configurar `ANALITICA_TOKEN` separado es necesario antes de entregar el panel a vendedores.

### 5.3 `?api_key=` puede filtrarse en logs

`/stock/sync` acepta la clave por query string por una limitación de Odoo Online. Los parámetros de URL pueden terminar en logs, proxies o historiales; cuando sea posible, usar `x-api-key` en un webhook que soporte headers.

### 5.4 Firestore puede degradar silenciosamente a memoria

Si `EVENTOS=firestore` no puede construirse, el sistema registra el error y sigue con memoria. Esto evita perder el chat, pero la analítica y la reconstrucción histórica pueden quedar incompletas sin una alerta operativa externa.

### 5.5 Credenciales introducidas por el panel

`/admin/config/guardar` persiste valores en Secret Manager y recarga el proceso. El endpoint está protegido por token propio, pero el HTML de `/admin/config` se sirve sin autenticación; la seguridad real depende de proteger los endpoints POST/GET de datos y el perímetro de despliegue.

## 6. Limitaciones de calidad de datos

- Firestore guarda textos libres recortados a 500 caracteres para evitar documentos grandes; no es una transcripción completa.
- Con consentimiento no aceptado, los eventos conservan la métrica de embudo pero omiten datos personales y texto.
- La atribución depende de eventos emitidos por el código; si el almacén de eventos falla, no hay forma automática de reconstruir todo desde Sheets.
- Las fechas del panel se convierten usando `ZONA_HORARIA`; una configuración incorrecta desplaza ventas entre días.
- `BackendOdoo` transforma estados de Odoo a estados internos y puede perder detalles que no tienen representación en `Pedido`/`Envio`.

## 7. Qué sí está cubierto

El repositorio sí contiene pruebas para muchos bordes importantes: idempotencia de pedidos y Wompi, pagos parciales, expiración de reservas, 2FA, KYC, Habeas Data, cierre determinista, ocultamiento de stock, corrección de URLs inventadas, failover de IA, concurrencia de Sheets en el alcance del proceso, PDF, logística, eventos y analítica. Eso no elimina los riesgos de integración y operación descritos arriba.
