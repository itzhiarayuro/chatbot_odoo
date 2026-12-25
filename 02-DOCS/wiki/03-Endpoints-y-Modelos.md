---
id: okf/chatbot-odoo/endpoints-y-modelos
type: api-contract
title: Chatbot Odoo — endpoints y modelos
status: active
---

# Chatbot Odoo — endpoints y modelos

Contrato observado en `v5/api/main.py`, `v5/api/modelos.py`, `v5/api/eventos/` y `v5/panel/lib/api.ts`.

## 1. Autenticación

| Mecanismo | Uso |
|---|---|
| `x-api-key: API_TOKEN` | Chat, comprobante, panel de pagos, stock sync, ticks y administración operativa. En `/stock/sync` también se acepta `?api_key=` por limitaciones de Odoo Online. |
| `x-api-key: CONFIG_ADMIN_TOKEN` | `/admin/config/actual`, `/admin/config/probar-odoo` y `/admin/config/guardar`. La página HTML `/admin/config` solo sirve la interfaz. |
| `x-api-key: ANALITICA_TOKEN` | `/analitica/*`, `/vigilante/incidentes` y resolución de incidentes. Si no está configurado, el código usa `CONFIG_ADMIN_TOKEN` como fallback y lo advierte al arrancar. |
| Firma Wompi | `/pagos/webhook`; no usa `x-api-key`, valida checksum del proveedor. |
| Sin autenticación | `/health`, `GET /panel` y `GET /admin/config` sirven estado/HTML; los datos que esos HTML consultan sí requieren token. |

En modo no simulado, la ausencia de `API_TOKEN` cierra los endpoints protegidos con 401. En modo simulado se permite para facilitar la demo local.

## 2. Endpoints de chat y sistema

### `GET /health`

Sin body ni token. Respuesta:

```json
{"ok": true, "version": "5.0.0"}
```

### `POST /chat`

Requiere `API_TOKEN` y usa `EntradaChat`:

```json
{
  "telefono": "573001112233",
  "texto": "Busco balatas para un Versa",
  "canal": "telegram",
  "chat_id": "123456",
  "imagen_b64": null
}
```

Campos con límites: `telefono` 40 caracteres, `texto` 8.000, `canal` 40, `chat_id` 120 e imagen base64 aproximadamente 7 MB. La respuesta `SalidaChat` es:

```json
{
  "respuesta": "...",
  "pedir_telefono": false,
  "ms": 1234
}
```

El request pasa por consentimiento, identificación, validación de documento, registro, KYC, cierre determinista y finalmente el agente IA. Una imagen solo procesa comprobante automáticamente fuera de `PAGO=wompi`; en Wompi la verdad es el webhook firmado.

### `POST /admin/reiniciar-conversaciones`

Requiere `API_TOKEN`. Limpia clientes conversacionales, consentimientos, carritos, pedidos, envíos, perfiles y pagos parciales. No limpia catálogo, `Clientes_Seguridad` ni `Condiciones_Comerciales`. Responde `ok` y conteo de filas.

### `POST /admin/reinferir-vehiculo`

Requiere `API_TOKEN`. Recalcula modelo/años inferidos del catálogo sin tocar precio, stock, marca ni categoría:

```json
{"ok": true, "total": 50000, "actualizados": 120}
```

### `GET /admin/fichas`

Requiere `API_TOKEN`. Lee `Clientes_Seguridad` y devuelve total y una lista sin campos financieros completos:

```json
{"ok": true, "total": 1, "fichas": [{"id_cliente":"CLI-000001","nombre":"...","celular":"...","nit":"...","tipo":"credito","estado":"activo"}]}
```

### `GET /admin/modelos-candidatos`

Requiere `API_TOKEN`. Devuelve cantidad de productos, cantidad con modelo inferido y hasta 250 tokens frecuentes que no se reconocen como modelos.

### `GET /admin/inventario?q=...`

Requiere `API_TOKEN`. Sin `q`, devuelve una muestra de hasta 10; con `q`, busca en nombre/referencia y devuelve hasta 30 coincidencias. Incluye `default_code`, nombre, vehículo, años y stock real.

### `GET /admin/pedidos?telefono=...`

Requiere `API_TOKEN`. Diagnóstico de pedidos y 2FA. Enmascara teléfono y nunca devuelve el código OTP.

## 3. Pagos y panel operativo

### `POST /pagos/comprobante`

Requiere `API_TOKEN`. Body `EntradaComprobante`:

```json
{
  "telefono": "573001112233",
  "pedido_id": "PED-000001",
  "imagen_b64": "...",
  "referencia": "transferencia-123",
  "canal": "telegram"
}
```

Busca un pedido pendiente para el teléfono/ID. En modo comprobante procesa o deja en revisión; en `PAGO=wompi` responde `ok:false` porque una foto no puede aprobar el cobro.

### `POST /pagos/webhook`

Llamado por Wompi. Recibe el JSON del proveedor, valida checksum, ignora rechazados con respuesta procesada, deduplica pagos ya aplicados y suma `PagoParcial` por `evento_id`. Casos principales:

- checksum inválido: HTTP 400;
- pago no aprobado: `{"ok":true,"procesado":false}`;
- pedido inexistente: procesado false;
- pedido ya pagado/facturado: no duplica factura/despacho;
- pedido expirado: no aplica automáticamente;
- pago parcial: devuelve `completo:false` y saldo pendiente;
- pago completo/sobrepago: factura y despacho por el ciclo común.

### `GET /panel`

Devuelve el HTML del panel de aprobación de pagos, sin framework ni build.

### `GET /pagos/pendientes`

Requiere `API_TOKEN`. Devuelve pedidos en `PENDIENTE_PAGO` o `PAGO_EN_REVISION`, ordenados del más reciente:

```json
{"pedidos":[{"pedido_id":"PED-000001","cliente":"...","telefono":"...","estado":"PAGO_EN_REVISION","detalle":"1 x ...","total":"150,000","moneda":"$"}]}
```

### `POST /pagos/aprobar`

Requiere `API_TOKEN`. Body:

```json
{"pedido_id":"PED-000001"}
```

Reutiliza `procesar_pago`. En modo Wompi queda cerrado salvo `PERMITIR_APROBACION_MANUAL=true`, porque la aprobación manual saltaría el webhook bancario.

## 4. Configuración administrativa

### `GET /admin/config/actual`

Requiere `CONFIG_ADMIN_TOKEN`. Devuelve backend, credenciales Odoo y modalidad de pago; secretos se enmascaran y solo muestran últimos caracteres.

### `POST /admin/config/probar-odoo`

Requiere `CONFIG_ADMIN_TOKEN`. Body:

```json
{"odoo_url":"https://odoo.example","odoo_db":"db","odoo_usuario":"api","odoo_password":"..."}
```

Valida que la URL sea pública, consulta versión y autentica vía XML-RPC. No devuelve errores de red internos detallados.

### `POST /admin/config/guardar`

Requiere `CONFIG_ADMIN_TOKEN`. Acepta campos no vacíos de `EntradaGuardarConfig`: backend, credenciales Odoo, modalidad Wompi y secretos Wompi. Guarda en Secret Manager y recarga config/backend; no debe usarse como sustituto de una política de secretos.

## 5. Operación periódica

Todos requieren `API_TOKEN` y aceptan body vacío/objeto:

| Endpoint | Respuesta | Efecto |
|---|---|---|
| `POST /logistica/tick` | `{"ok":true,"avisos":N}` | Avanza envíos vivos y notifica cambios. |
| `POST /reservas/tick` | `{"ok":true,"avisos":N}` | Expira pedidos con reserva vencida y libera stock. |
| `POST /vigilante/tick` | `{"ok":true,"modo":"...","incidentes":N}` | Ejecuta detección/alerta según `VIGILANTE_MODO`. |

### Incidentes del Vigilante

- `GET /vigilante/incidentes` requiere `ANALITICA_TOKEN` o fallback y lista incidentes abiertos.
- `POST /vigilante/incidentes/{incidente_id}/resolver` requiere el mismo token y devuelve el incidente resuelto o 404.

## 6. Sincronización de stock

### `POST /stock/sync`

Requiere `API_TOKEN` por `x-api-key` o query `api_key`. Acepta:

```json
{"productos":[{"default_code":"REF-1","name":"Balata","list_price":100000,"qty_available":4,"barcode":false,"categ_id":false,"product_tag_ids":[],"x_marca_texto":"Nissan"}]}
```

También acepta una lista directa o un objeto de producto. Los campos se normalizan, se infiere vehículo y se encola el resultado. Responde inmediatamente:

```json
{"ok":true,"encolados":1}
```

La escritura en Sheets ocurre después mediante buffer/debounce; `BACKEND=odoo` ignora este sync porque Odoo es la fuente de verdad.

## 7. Analítica para el panel Next.js

Todos requieren `ANALITICA_TOKEN` o el fallback a `CONFIG_ADMIN_TOKEN`. `desde` y `hasta` aceptan ISO 8601; una fecha simple `YYYY-MM-DD` se interpreta en `ZONA_HORARIA` del negocio y `hasta` incluye el final del día.

| Endpoint | Respuesta conceptual |
|---|---|
| `GET /analitica/embudo` | `{conversaciones,cotizaciones,pedidos,pagos_confirmados,ventas,despachos}`. |
| `GET /analitica/atribucion` | `{total,por_tipo}`. |
| `GET /analitica/cross-sell` | `{ofrecidas,aceptadas,conversion,valor_incremental,top_ofrecidas}`. |
| `GET /analitica/serie-diaria` | Lista `{fecha,ventas_monto,pedidos,conversaciones}`. |
| `GET /analitica/conversaciones?limite=200` | Lista de resúmenes con ID, canal, cliente, pedido, venta y escalamiento. |
| `GET /analitica/conversaciones/{conversacion_id}` | Timeline de eventos y atribuciones de una conversación; 404 si no existe. |
| `GET /analitica/clientes/{cliente_id}` | Historial agregado y productos habituales; 404 si no existe. |

## 8. Modelos de dominio

### Producto

`default_code` y `name` identifican la referencia. `list_price`, `stock_real`, `imagen_url`, `marca`, `modelo`, `categoria`, `anio_desde`, `anio_hasta` y `codigo_barras` describen catálogo. `disponible` es derivado y no debe persistirse como verdad.

### LineaPedido y Carrito

`LineaPedido` contiene `default_code`, `name`, `qty` y `precio_unitario`; su subtotal es `qty * precio_unitario`. `Carrito` se identifica por teléfono, contiene líneas y timestamp de actualización. El total no incluye reserva hasta crear pedido.

### Cliente y FichaCliente

`FichaCliente` representa la fila semilla de seguridad/comercial: ID, nombre, celular, número/tipo de documento, tipo de cliente, estado, deuda, contacto, dirección, ciudad, placa, último pedido y cupo.

`Cliente` representa el estado conversacional persistido: identidad de canal, consentimiento, etapa, identificación, registro, KYC, perfil, confirmación pendiente y `conversacion_id`. `identidad` usa teléfono cuando existe y, si no, `canal:chat_id`.

Enums:

- `TipoCliente`: `credito`, `contado`.
- `EstadoCliente`: `activo`, `bloqueado`.
- `TipoDocumento`: `cedula`, `nit`.
- `EtapaFlujo`: `CONSENTIMIENTO`, `IDENTIFICACION`, `TIPO`, `REGISTRO`, `KYC`, `ASESORIA`.

### Pedido

Campos centrales: `pedido_id`, teléfono, cliente, canal/destino, dirección, líneas, estado, fechas, referencia de pago, factura, reserva, pagos confirmados, 2FA, despacho, bodega y flete.

Estados: `PENDIENTE_PAGO`, `PAGO_EN_REVISION`, `PAGADO`, `FACTURADO`, `CANCELADO`, `EXPIRADO`.

Propiedades:

- `subtotal`: productos sin flete;
- `total`: subtotal + flete;
- `saldo_pendiente`: total menos pagos confirmados, mínimo cero;
- `requiere_2fa`: existe código OTP.

### Envio

Une `pedido_id` con teléfono, canal, destino, dirección, transportadora, guía, ETA, estado notificado y confirmación. Estados: `CONFIRMADO`, `PREPARANDO`, `EN_RUTA`, `CERCA`, `ENTREGADO_PENDIENTE`, `RECIBIDO_OK`, `RECIBIDO_NO`.

### PagoParcial

Contiene `pedido_id`, referencia, monto, fuente, `evento_id` idempotente y fecha. El monto acumulado debe alcanzar el total antes de liberar el flujo final.

### Mensaje

Contrato de salida hacia n8n: `canal`, `destino`, `tipo` (`texto`, `documento`, `pedir_contacto`, `plantilla`), texto, archivo base64/nombre, plantilla y parámetros.

### Evento y Atribucion

`Evento` contiene ID, tipo, fecha, conversación, cliente, teléfono, canal, actor, pedido y metadata. `Atribucion` acredita un monto a una conversación/pedido con un tipo y motivo. Los tipos incluyen venta directa, cross-sell, recompra, recuperación, campaña, cierre humano, orgánica y desconocida.

## 9. Tablas/hojas y claves

| Entidad | Almacenamiento de negocio por defecto | Clave observable |
|---|---|---|
| Producto | `Stock_Real` | `default_code` |
| Cliente conversacional | `Clientes` | teléfono / `canal:chat_id` |
| Ficha de seguridad | `Clientes_Seguridad` | `id_cliente`, celular, número+tipo de documento |
| Condición comercial | `Condiciones_Comerciales` | `id_cliente` |
| Carrito | `Carritos` | teléfono |
| Pedido | `Pedidos` | `pedido_id` |
| Envío | `Envios` | `pedido_id` |
| Pago parcial | `Pagos_Parciales` | `evento_id` para deduplicación |
| Consentimiento | `Consentimientos` | cliente/canal/destino |
| Perfil | `Perfil_Cliente` | `id_cliente` |
| Evento | Firestore `eventos` | `evento_id` |
| Atribución | Firestore `atribuciones` | `atribucion_id` |
