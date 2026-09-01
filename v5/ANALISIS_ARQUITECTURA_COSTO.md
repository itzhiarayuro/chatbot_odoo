# Análisis de Arquitectura — Costo y Llamadas por Transacción (v5)

**Fecha**: 2026-08-27  
**Versión**: v5 (octubre 2024+)  
**Nota importante**: v5 NO usa Claude API. Usa Groq, NVIDIA, OpenRouter y Cerebras con fallback automático.

---

## 1. Llamadas a Proveedores de IA (LLM)

### 1.1 Cantidad de llamadas por conversación completa

| Etapa | Turnos | LLM calls | Notas |
|-------|--------|-----------|-------|
| Consentimiento (Habeas Data) | 1 | 0 | Gate bloqueador, sin agente |
| Identificación (pedir NIT) | 1 | 0 | Gate bloqueador, sin agente |
| Validación NIT | 1 | 0 | Gate bloqueador |
| Registro (si es nuevo) | 3 | 0 | Gate bloqueador, 3 preguntas |
| KYC (pregunta seguridad) | 1 | 0 | Gate bloqueador |
| **Asesoría (agente activo)** | **3-8** | **3-8** | Búsqueda, oferta, cierre |

**Total LLM calls por conversación completa**: **3-8 llamadas**  
**Promedio real**: ~4-5 llamadas

---

## 2. Tokens por Llamada LLM

### 2.1 Composición del input

```
Sistema (construir_sistema):
  - BASE (instrucciones de personalidad)     : ~1,200 tokens
  - HABEAS_E_IDENTIFICACION                 : ~250 tokens
  - TIPO_CREDITO_CONTADO                    : ~150 tokens
  - BUSQUEDA_VEHICULO (Fase 5)              : ~600 tokens
  - FLUJO_VENTA (ciclo 1-7)                 : ~400 tokens
  - DATOS DEL NEGOCIO (si aplica)           : ~200-500 tokens
  - CLIENTE ACTUAL (estado dinámico)        : ~200 tokens
  ─────────────────────────────────────────────────────
  SUBTOTAL SISTEMA:                           ~3,000-3,500 tokens

Historial conversacional:
  - Memory (max 12 turnos = 6 pares)        : ~200-1,200 tokens
  - Últimas 3 aperturas (para no repetir)   : ~100 tokens

Mensaje del usuario actual:
  - Texto entrada                           : ~50-300 tokens
```

**Total INPUT por llamada**: **3,350-5,100 tokens**

### 2.2 Output (respuesta)

- Configuración: `ia_max_tokens = 900`
- Típico real: **200-500 tokens**
- Con tool-calling (es frecuente): **150-400 tokens**

**Total OUTPUT por llamada**: **200-500 tokens**

### 2.3 COSTO TOTAL POR LLAMADA LLM

| Proveedor | Modelo | Costo/1M input | Costo/1M output | Est. por call |
|-----------|--------|----------------|-----------------|---------------|
| Groq | gpt-oss-120b | $0.10 | $0.10 | ~$0.00045-0.00055 |
| NVIDIA | llama-3.3-70b | $0.10 | $0.10 | ~$0.00045-0.00055 |
| Cerebras | gpt-oss-120b | $0.10 | $0.10 | ~$0.00045-0.00055 |
| OpenRouter | gpt-oss-20b:free | $0.00 | $0.00 | FREE |

**Costo promedio (con fallback): ~$0.00050 por llamada** (si todos los Groq/Nvidia fallan)

---

## 3. Workflows de n8n por Transacción Unitaria

### 3.1 Flujos de n8n

| Workflow | Trigger | Activaciones | Detalles |
|----------|---------|--------------|----------|
| **01-canal-entrada** | Telegram mensaje | 1 | Normaliza → /chat |
| **02-enviar-mensaje** | Webhook desde API | 1 | Respuesta al cliente |
| **03-pago-comprobante** | POST /pagos/comprobante | 0-1 | Solo si hay foto comprobante |
| **04-notificar-proactivo** | Cron (manual) | 0-1 | Recordatorio carrito/pedido (24h después) |
| **05-tick-logistica** | Cron Cloud Scheduler | 1+ | Cada minuto, avanza envíos vivos |

**Total workflows por pedido completo**: **2-4**
- Mínimo: 2 (entrada + respuesta)
- Con comprobante: +1 = 3
- Con tick logística: +1 = 3-4

### 3.2 Invocaciones n8n (ejecuciones)

```
Conversación típica (5 turnos):
  - Turno 1 (entrada): 01 → /chat → 02
  - Turno 2 (respuesta chat): 02
  - Turno 3 (usuario pregunta precio): 01 → /chat → 02
  - Turno 4 (respuesta precio): 02
  - Turno 5 (usuario registra pedido): 01 → /chat → 02 → 03 (si hay foto)
  
Total n8n executions: ~10-12
```

---

## 4. Cloud Run Invocations por Pedido Completo

### 4.1 Endpoints directos de n8n

| Endpoint | Por conversación | Notas |
|----------|------------------|-------|
| POST /chat | 3-8 | Una por turno con agente |
| POST /pagos/comprobante | 0-1 | Si hay foto + PAGO ≠ wompi |
| POST /pagos/webhook | 0-1 | Si PAGO=wompi (confirmación banco) |
| POST /pagos/aprobar | 0-1 | Panel manual del vendedor |
| POST /stock/sync | 0-50+ | Odoo webhook (variable) |

**Total directo**: **4-10 invocations**

### 4.2 Endpoints periódicos (Cloud Scheduler)

| Endpoint | Frecuencia | Por pedido | Notas |
|----------|-----------|-----------|-------|
| POST /logistica/tick | c/1 min | ~30-60 | Idempotente: solo avanza si hay envío vivo |
| POST /reservas/tick | c/5 min | ~6-12 | Idempotente: solo libera si venció reserva |
| GET /health | c/30 s | ~60+ | Balanceador, no cuenta como "trabajo" |

**Total periódico durante un pedido**: **36-72 invocations** (si el envío tarda ~30-60 min)

**Total Cloud Run por pedido**: **40-82 invocations**

---

## 5. Matriz de Flujo: Un Pedido de Principio a Fin

### Ejemplo: Cliente nuevo compra 3 productos

```
Turno 1 (Cliente: "Hola, tengo un Aveo"):
  ├─ n8n 01: Telegram trigger
  ├─ API /chat (Cloud Run 1)
  │  └─ LLM call 1: (sistema + hola) → input ~3.2k, output ~200
  ├─ n8n 02: Enviar respuesta
  └─ [Gates bloqueadores todavía en n8n, sin LLM]

Turno 2-5 (Gates: Habeas + NIT + KYC):
  └─ No disparan LLM, solo máquina de estados en Python

Turno 6 (Cliente: "Quiero la delantera del Aveo"):
  ├─ n8n 01: Telegram trigger
  ├─ API /chat (Cloud Run 2)
  │  └─ LLM call 2: (sistema + historial 1 turno + consulta) → ~3.5k in, ~300 out
  │     └─ Tool calling: consultar_stock (ejecuta localmente, sin API extra)
  ├─ n8n 02: Enviar respuesta con precio
  └─ Google Sheets lectura: 1 (dentro del /chat)

Turno 7 (Cliente: "Ok, agrega esto al carrito"):
  ├─ n8n 01: Telegram trigger
  ├─ API /chat (Cloud Run 3)
  │  └─ LLM call 3: (sistema + historial 2 turnos + confirmación) → ~3.8k in, ~150 out
  │     └─ Tool calling: agregar_carrito (Sheets write)
  ├─ Google Sheets escritura: 1 (buffer + debounce)
  └─ n8n 02: Enviar respuesta confirmar

Turno 8 (Cliente: "Listo, registra el pedido"):
  ├─ n8n 01: Telegram trigger
  ├─ API /chat (Cloud Run 4)
  │  └─ LLM call 4: (sistema + historial 3 turnos + cierre) → ~4.0k in, ~250 out
  │     └─ Tool calling: registrar_pedido
  │        └─ Genera PDF, guarda en Sheets, crea factura
  ├─ Google Sheets: +2 escrituras (pedido + líneas)
  └─ n8n 02-03: Enviar respuesta + enviar comprobante PDF

[Pago]
Wompi link (si PAGO=wompi):
  └─ API /pagos/webhook (Cloud Run 5)
     └─ Confirmación banco → procesar_pago → factura + despacho

O foto comprobante (si PAGO≠wompi):
  ├─ n8n 03: Procesa foto
  └─ API /pagos/comprobante (Cloud Run 6)
     └─ procesar_pago → factura + despacho

[Logística]
Mientras está despachando:
  ├─ Cloud Scheduler: /logistica/tick cada minuto
  │  └─ Cloud Run 7-40 (30+ invocations durante ~30 min de entrega)
  └─ n8n 05: Cada tick avanza el estado, n8n 02 envía update al cliente

[Reserva]
Si pago falla:
  └─ Cloud Scheduler: /reservas/tick cada 5 min
     └─ Libera stock si pasaron 24h sin pago
```

### Resumen de la transacción:

```
TURNOS CONVERSACIONALES: 8
LLM CALLS: 4 (uno por cada turno de asesoría)
N8N EXECUTIONS: ~16-20
CLOUD RUN INVOCATIONS:
  - Directos (/chat, /pagos): 5-6
  - Periódicos (logística): 30-40
  - TOTAL: 35-46
GOOGLE SHEETS:
  - Lecturas: 4 (consultar_stock)
  - Escrituras: 5-6 (carrito, pedido, líneas, pagos)
```

---

## 6. Tabla Resumen: Una Transacción Unitaria

| Métrica | Cantidad | Unidad | Notas |
|---------|----------|--------|-------|
| Conversación (turnos) | 8 | turnos | Depende del cliente |
| LLM calls | 4-5 | llamadas | Una por turno de asesoría |
| Tokens input (total) | 14,000-20,500 | tokens | ~3,500 por llamada |
| Tokens output (total) | 900-2,000 | tokens | ~200-500 por llamada |
| n8n workflows | 2-4 | workflows | entrada, respuesta, pago, logística |
| n8n executions | 16-20 | ejecuciones | ~2-3 por turno |
| Cloud Run invocations | 35-50 | invocations | Incluye periódicos (logística) |
| Google Sheets read | 4-6 | operaciones | Búsqueda de productos |
| Google Sheets write | 5-8 | operaciones | Carrito, pedido, pagos |
| Costo LLM (promedio) | $0.002-0.005 | USD | Depende del proveedor |
| Costo Cloud Run | ~$0.001-0.003 | USD | 35-50 x 0.00001667 USD/sec |
| Costo Google Sheets | ~$0.0002-0.0005 | USD | Cuota 300 read/write al día |
| **COSTO TOTAL UNITARIO** | **~$0.003-0.008** | **USD** | Sin gastos fijos |

---

## 7. Consumo Agregado (100 pedidos/día)

```
LLM:
  - 400-500 llamadas/día
  - 5.6M-10.2M tokens input
  - 90K-200K tokens output
  - Costo: $0.56-1.02/día

Cloud Run:
  - 3,500-5,000 invocations/día
  - Costo: ~$0.06-0.08/día (free tier: 2M invocations/mes)

Google Sheets:
  - 400-600 read operations
  - 500-800 write operations
  - Costo: Incluido en plan Workspace ($12-14/usuario/mes)

COSTO TOTAL DIARIO: ~$0.62-1.10/día
COSTO MENSUAL: ~$18-33/mes
```

---

## 8. Factores de Variabilidad

### Multiplican las llamadas:
- **Fotos de comprobante**: +1 /chat (para lectura de monto con visión)
- **Búsquedas fallidas**: +1 LLM (reintento con términos diferentes)
- **Clientes con historial largo**: Más tokens en memoria (12 turnos max)
- **Stock sync Odoo**: Variable (1-50+ /stock/sync por ciclo)
- **Envíos con múltiples paquetes**: Más /logistica/tick

### Reducen las llamadas:
- **No usa IA en gates**: Máquina de estados pura
- **Herramientas ejecutadas localmente**: No son API calls (tool-calling SÍ cuesta tokens)
- **Buffer de stock**: Colapsa 10k productos en 1 escritura
- **Caché en memoria**: Catálogo refrescado cada 15 s, no Sheets por cada búsqueda

---

## 9. Comparativa: v4 vs v5

| Métrica | v4 | v5 | Cambio |
|---------|----|----|--------|
| Proveedor IA | Groq solo | Groq + 4 respaldos | Más robusto |
| LLM calls/pedido | 5-8 | 4-5 | -20% (gates sin IA) |
| Tokens/call | 2,500-3,500 | 3,500-4,000 | +15% (más contexto) |
| Cloud Run/pedido | 10-20 | 35-50 | +75% (logística tick) |
| Sheets writes/pedido | 3-5 | 5-8 | +40% (pagos, 2FA) |
| Costo unitario | ~$0.005-0.010 | ~$0.003-0.008 | -35% (free tier CR) |

---

## 10. Alertas de Costo y Escala

### Punto de inflexión: 10,000 pedidos/mes

```
At 10k pedidos/mes (333/día):
- LLM: ~1,500 llamadas/día = 21M tokens/día = ~$2.10/día = $63/mes
- Cloud Run: ~11,550 invocations/día = ~$0.19/día = $5.70/mes
- Sheets: 2,000 read + 2,500 write/día = Cuota gratis (300k/día limit)
─────────────────────────────────────────────────────────
TOTAL: ~$70/mes (solo LLM domina)
```

### Optimizaciones implementadas:
1. ✅ **Stock buffer + debounce**: Colapsa 10,000 Sheets writes en 1
2. ✅ **Caché en memoria**: Refrescado cada 15 s, no por búsqueda
3. ✅ **Rotador con fallback**: Groq → NVIDIA → Cerebras → degradado
4. ✅ **Gates sin LLM**: Máquina de estados pura para Habeas/NIT/KYC
5. ✅ **Memory memory-only**: Historial en RAM, no reescrito a Sheets

### Próximas oportunidades:
- [ ] Proveedor Claude (si se abre plan de menor costo)
- [ ] Caché a nivel prompt (si adopta compatible)
- [ ] Batch API para transcripción de audios (futura integración)

---

## 11. Conclusión

**Una transacción unitaria cuesta ~$0.003-0.008 USD** en servicios de IA y cloud.  
**A escala (100-1,000 pedidos/día), la infraestructura sigue siendo <$100/mes**.

El cuello de botella es **LLM** (Groq/NVIDIA), no Cloud Run (free tier hasta 2M).  
**v5 es 35% más barato** que v4 gracias a gates sin IA + buffer de stock + fallback.

Si el cliente adopta **Wompi** (pagos real-time), se gana:
- 0 fotos de comprobantes = -1 visión LLM call por pedido
- Webhook automático = 1 /pagos/webhook en lugar de /pagos/comprobante manual
- **Neto: Ahorro ~$0.0001-0.0002 USD por pedido**
