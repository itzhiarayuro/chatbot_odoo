---
id: okf/chatbot-odoo/modulos
type: modules
title: Chatbot Odoo — módulos y responsabilidades
status: active
---

# Chatbot Odoo — módulos y responsabilidades

El inventario siguiente se refiere principalmente a `v5/api`. Las rutas son relativas a `/home/mekanalisis/dev/projects/chatbot_odoo`.

## 1. Núcleo de aplicación

| Módulo | Responsabilidad | Dependencias principales |
|---|---|---|
| `v5/api/main.py` | Ensambla FastAPI, autenticación por endpoint, gates, chat, pagos, stock sync, ticks, administración y analítica. | Todos los paquetes de `api`. |
| `v5/api/config.py` | Lee variables de entorno, define defaults, proveedores IA y configuración mutable. | `os`, dataclasses. |
| `v5/api/modelos.py` | Modelos Pydantic, enums, propiedades derivadas y estados de dominio. | Pydantic, `datetime`. |
| `v5/api/flujo.py` | Máquina de estados conversacional determinista: consentimiento, identificación, registro y KYC. | Backend, modelos, config. |
| `v5/api/ciclo.py` | Orquesta pago, factura, liberación de despacho, reservas vencidas y ticks logísticos. | Backend, documentos, canales, logística, OTP, eventos. |
| `v5/api/tenants.py` | Registro de tenants de extensión. Hoy contiene una semilla y no está conectado al flujo global. | Config. |

## 2. IA y conversación

| Módulo | Responsabilidad |
|---|---|
| `v5/api/ia/agente.py` | Loop de tool calling, memoria corta, validación Pydantic de argumentos y resultado del agente. |
| `v5/api/ia/rotador.py` | Cliente HTTP asíncrono, rotación de proveedores, clasificación de fallos, circuit breaker y presupuesto total. |
| `v5/api/ia/persona.py` | Prompt del asesor, tono, reglas para no repetir saludos, no inventar URLs y orientar el siguiente paso. |
| `v5/api/ia/consultas.py` | Consultas auxiliares/prompts para IA que no deben confundirse con persistencia. |
| `v5/api/herramientas/registro.py` | Define `Contexto` y el descriptor `Herramienta` que se transforma al esquema OpenAI. |
| `v5/api/herramientas/__init__.py` | Agrega todas las herramientas disponibles al agente. |

### Herramientas expuestas al agente

- `clientes.py`: `consultar_cliente`, `registrar_cliente`.
- `catalogo.py`: `consultar_stock`; normalización, sinónimos, RapidFuzz, filtros de marca/modelo/categoría/año y disponibilidad vendible.
- `carrito.py`: leer/actualizar el carrito y resumirlo.
- `recomendaciones.py`: recomendaciones y venta cruzada.
- `pedidos.py`: `registrar_pedido`, `consultar_pedido`, `cotizacion_pdf`; confirma stock, condiciones, bodega, flete y candado de confirmación.
- `envios.py`: `consultar_envio`, `confirmar_entrega`.
- `perfil.py`: `actualizar_perfil` y memoria dinámica persistida.
- `seguridad.py`: `verificar_codigo_2fa`, `reenviar_codigo_2fa`.

La IA puede proponer una llamada, pero los gates, la validación Pydantic, las reglas de stock y el cierre de pedido quedan en código determinista.

## 3. Persistencia y adaptadores

| Módulo | Rol |
|---|---|
| `v5/api/backends/base.py` | Contrato abstracto para productos, clientes, fichas, consentimiento, perfiles, condiciones, pagos parciales, carritos, pedidos y envíos. |
| `v5/api/backends/memoria.py` | Implementación en listas/diccionarios para tests y demo; no persiste entre reinicios. |
| `v5/api/backends/sheets.py` | Adaptador Google Sheets; alias de encabezados, serialización de modelos, caché, candado y reescritura de pestañas. |
| `v5/api/backends/odoo.py` | Adaptador Odoo XML-RPC para `product.product`, `res.partner`, `sale.order` y `stock.picking`; el carrito se mantiene fuera de Odoo. |
| `v5/api/backends/__init__.py` | Fábrica y singleton seleccionados por `BACKEND`. |

La selección es:

```text
BACKEND=memoria  → BackendMemoria
BACKEND=sheets   → BackendSheets
BACKEND=odoo     → BackendOdoo + BackendSheets o memoria para carritos
```

El contrato común permite intercambiar almacenamiento sin cambiar herramientas ni flujo, pero no convierte las operaciones de Sheets en transacciones distribuidas.

## 4. Eventos, atribución y vigilancia

| Módulo | Responsabilidad |
|---|---|
| `v5/api/eventos/modelos.py` | `Evento`, `Atribucion`, `TipoEvento` y `TipoAtribucion`. |
| `v5/api/eventos/registro.py` | Fachada de emisión segura; escrituras asíncronas en hilo, truncado de texto y drenado al apagar. |
| `v5/api/eventos/almacenes/base.py` | Contrato del almacén append-oriented. |
| `v5/api/eventos/almacenes/memoria.py` | Almacén volátil para tests/demo. |
| `v5/api/eventos/almacenes/firestore.py` | Persistencia en colecciones `eventos` y `atribuciones`; evita depender de índices compuestos complejos filtrando parte en Python. |
| `v5/api/eventos/lecturas.py` | Rollups de embudo, series diarias, conversaciones, detalle de cliente y métricas de cross-sell. |
| `v5/api/eventos/atribucion.py` | Clasifica venta directa, cross-sell, recompra, recuperación, campaña, cierre humano y orgánico. |
| `v5/api/vigilante/` | Detección de mensajes sin respuesta, degradación, fallas de notificador y proveedores; bitácora, modo observa/auto y alertas con circuit breaker. |

El LLM nunca emite hechos de negocio directamente. Los eventos se emiten desde código después de que ocurre la acción, para que la analítica no dependa de texto inventado por el modelo.

## 5. Catálogo e inventario

| Módulo | Responsabilidad |
|---|---|
| `v5/api/inventario.py` | Infiere modelo y rango de años desde nombres de producto, especialmente cuando Odoo no envía relaciones legibles. |
| `v5/api/precios.py` | Cálculo de condiciones/precios comerciales observados en el flujo. |
| `v5/api/herramientas/catalogo.py` | Búsqueda textual, sinónimos, puntuación difusa, filtros por vehículo, exclusión de agotados y ocultamiento de cantidades en conversación. |
| Lógica de `main.py` | Buffer y debounce de `/stock/sync`, preservación de campos y refresco caliente de catálogo. |

El `default_code` es la clave de referencia que une catálogo, líneas de pedido, sincronización y pedidos.

## 6. Pedidos, pagos y documentos

| Módulo | Responsabilidad |
|---|---|
| `v5/api/herramientas/pedidos.py` | Cotización, selección de líneas, verificación final de disponibilidad, hash de confirmación, cupo, cartera, bodega, flete y creación idempotente del pedido. |
| `v5/api/pagos/wompi.py` | Referencia única, checksum de integridad, validación del webhook y extracción de `pedido_id`. |
| `v5/api/seguridad/otp.py` | Generación, envío SMTP vía Gmail, expiración y envío de factura. |
| `v5/api/documentos/pdf.py` | Motor PDF propio 1.4, sin dependencia de un framework de documentos. |
| `v5/api/documentos/generador.py` | Cotización, comprobante de pedido y factura; integra numeración y datos de negocio. |
| `v5/api/ciclo.py` | Une pago validado → factura → despacho → notificación. |

La factura propia es un soporte comercial PDF; no equivale a una factura electrónica DIAN.

## 7. Logística y canales

| Módulo | Responsabilidad |
|---|---|
| `v5/api/logistica/simulador.py` | Máquina temporal de estados, ETA, posición interpolada, enlace de mapa y confirmación de recibido. |
| `v5/api/logistica/bodegas.py` | Resolución de bodega por dirección/ciudad y búsqueda por ID. |
| `v5/api/canales/notificador.py` | Envía `Mensaje` a la URL webhook de n8n y maneja documentos/avisos. |
| `v5/api/canales/formato_chat.py` | Escapa y adapta texto a Telegram/otros canales. |
| `v5/api/canales/ventana.py` | Evalúa ventana de 24 horas de WhatsApp para texto libre frente a plantilla. |
| `v5/api/panel.py` | HTML del panel de pagos, autenticado en llamadas de datos. |
| `v5/api/panel_config.py` | HTML del formulario de configuración de Odoo/Wompi; operaciones protegidas por token propio. |

## 8. Frontend Next.js

`v5/panel/` no contiene API routes ni servidor de dominio. Es un cliente Next.js/React:

- `app/page.tsx`: dashboard de KPIs, embudo, atribución, serie diaria y cross-sell.
- `app/conversaciones/page.tsx`: listado filtrable.
- `app/conversaciones/[id]/page.tsx`: timeline de eventos y atribución.
- `app/clientes/page.tsx` y `[id]/page.tsx`: búsqueda por ID y productos habituales.
- `lib/api.ts`: tipos y llamadas a `/analitica/*`.
- `lib/conexion.tsx`: URL/token en `localStorage`.
- `components/`: navegación, estado y gráficas SVG propias.

Stack declarado: Next `16.3.4`, React `19.2.8`, TypeScript `^5`, ESLint `9`, Tailwind/PostCSS.

## 9. Flujos n8n

En `v5/n8n/` hay dos familias:

- `v1/`: nombres heredados (`01-canal-entrada.json`, etc.) y flujo de tick logístico.
- `v2/`: nombres actuales/descriptivos: entrada, salida Telegram/WhatsApp, comprobante y notificador proactivo.

Los flujos observados cubren entrada `/chat`, comprobante `/pagos/comprobante`, notificación de salida y una alternativa de tick en `v1`. El archivo de entrada `v2` contiene una URL/token de bot embebido que debe tratarse como secreto expuesto; la documentación no reproduce su valor.

## 10. Tests

`v5/api/tests/` contiene cobertura amplia de catálogo, carrito, pedidos, pagos, 2FA, KYC, consentimiento, eventos, analítica, logística, Sheets, Wompi, vigilante, seguridad de texto y persistencia. Los tests usan `BackendMemoria` y stores en memoria, por lo que no validan por sí solos la integración viva con Google, Odoo, Firestore, Wompi, Telegram, WhatsApp o Cloud Scheduler.
