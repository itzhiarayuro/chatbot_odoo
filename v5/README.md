# Chatbot Odoo v5 — Motor propio en Python, n8n como tubería

> Esta es la v5: evolución de v4 en un servicio Cloud Run aparte
> (`chatbot-odoo-v5`), sin tocar el bot en producción. Agrega Habeas Data,
> crédito/cupo/cartera, KYC, 2FA, pagos parciales por Wompi, catálogo por
> vehículo (marca/modelo/año) con fotos, precio especial y bodega por cliente,
> y flete. Ver `PLAN_V5.md` en la raíz del repo para el roadmap completo.

## Qué es

Bot de ventas de repuestos automotrices. Funciona por WhatsApp o Telegram.

**El cliente llega y:**

1. Busca un producto → el bot encuentra lo que tienes en stock (no devuelve todo el catálogo)
2. Agrega al carrito → valida disponibilidad real
3. Confirma → recibe comprobante PDF con datos de pago
4. Envía foto del pago → se valida (demo aprueba solo, producción lo revisa el vendedor)
5. Recibe factura → PDF numerado automático, o integrado con tu servicio (Siigo, Alegra, Odoo, etc.)
6. Sigue el envío → ve en tiempo real dónde está, recibe un mapa interactivo, confirma entrega

**Todo bajo demanda** — cambias una línea en `.env` y pasas de Google Sheets a Odoo, de factura propia a servicio externo, de Telegram a WhatsApp.

---

## Por qué existe v4

El bot v2 cayó en medio de una presentación con el error:

```
Failed to call a function. Please adjust your prompt. See 'failed_generation'
```

Cuatro causas reales (no síntomas):

1. **Un solo proveedor de IA.** Si Groq falla, no hay alternativa.
2. **Envenenamiento de memoria.** n8n guardaba las llamadas a herramienta como texto plano; el modelo lo leía, aprendía a imitar ese formato, y producía llamadas malformadas.
3. **`consultar_stock` sin filtro.** Pedir "balatas" devolvía todo el catálogo.
4. **Tono robótico.** El mismo saludo tres veces, el catálogo en viñetas dos veces.

v4 arregla todo eso y mueve **toda la lógica de negocio a Python**, donde es fácil corregir un bug sin tocar once flujos de n8n.

---

## Arquitectura

```
Telegram / WhatsApp
        │
        ▼
   n8n  (5 flujos delgados, CERO lógica de negocio)
        │  POST /chat
        ▼
   API Python (FastAPI)  ←── el cerebro
        ├── Rotación de IAs      Groq → NVIDIA → respaldo
        ├── Herramientas         catálogo, carrito, pedido, pago, factura, envío
        ├── Simulador logístico  estados por tiempo, mapa interpolado
        └── Backend intercambiable
                ├── SheetsBackend  (hoy, gratis)
                └── OdooBackend    (cuando compren)
```

**n8n no decide nada.** Recibe mensajes, los manda a la API, y envía lo que la API le diga.

---

## Los switches — el argumento de venta

Todo en un `.env`. Cambiar de canal, de backend o de facturación es cambiar **una línea**:

| Variable | Valores | Qué cambia |
|---|---|---|
| `CANAL` | `telegram` \| `whatsapp` | Canal por defecto |
| `BACKEND` | `sheets` \| `odoo` \| `memoria` | Dónde viven stock, pedidos y envíos |
| `FACTURACION` | `pdf` \| `externo` | PDF propio, o el servicio que ya tenga el cliente |
| `LOGISTICA` | `simulada` \| `odoo` | Simulador de demo vs. Inventario real de Odoo |
| `DEMO_MINUTOS_ENTREGA` | `10` | Comprime días a minutos para la demo |
| `PAGO_AUTOVALIDAR` | `true` \| `false` | Demo aprueba solo; producción lo revisa el vendedor |
| `IA_ORDEN` | `groq,nvidia,groq_respaldo` | Orden de rotación de proveedores de IA |
| `PAGO` | `comprobante` \| `wompi` | Foto + revisión manual, o link de pago real (Wompi) |
| `WOMPI_PUBLIC_KEY` / `WOMPI_INTEGRITY_SECRET` / `WOMPI_EVENTS_SECRET` | — | Llaves de Wompi (sandbox o producción, según cuáles pongas) |
| `SHEETS_DOCUMENTO_ID` | ID del Sheet | El Sheet **operativo** de v5 (clientes, cartera, condiciones, pedidos) — NUEVO, no el de v4 |
| `SHEETS_INVENTARIO_DOCUMENTO_ID` | ID del Sheet (opcional) | El Sheet de **inventario** si vive en otro documento (el que ya alimenta Odoo). Vacío = usa el mismo `SHEETS_DOCUMENTO_ID` |
| `SHEETS_INVENTARIO_PESTANA` | `Stock_Real` (por defecto) | Nombre de la pestaña de inventario, si la tuya se llama distinto |
| `CARTERA_TELEFONO` | `555 55 55` (demo) | Número al que se remite cuando hay bloqueo, cupo insuficiente o sobrepago |
| `FLETE_PCT` | `3.0` | % del subtotal que se suma como flete (placeholder hasta integrar el cálculo real de Odoo) |
| `RESERVA_TTL_HORAS` | `24` | Horas que se aparta el stock de un pedido antes de liberarlo si no se paga |
| `GMAIL_USUARIO` / `GMAIL_APP_PASSWORD` | — | Envío del código 2FA por correo (gratis, SMTP de Gmail con app-password) |

Ver la sección **"v5 — Google Sheets: inventario + operativo"** más abajo para
la guía completa de qué pestañas crear y con qué columnas.

---

## v5 — Google Sheets: inventario (Odoo) + operativo (nuevo)

**Regla de fondo:** en Odoo solo vive el módulo **Inventario** (las 50.000
referencias). Todo lo demás — clientes de crédito, cartera, condiciones
comerciales, pedidos, carritos, envíos, consentimientos — vive en un
**Google Sheet nuevo y aparte**, que el bot sí lee y escribe. Son **dos
documentos de Sheets distintos**, cada uno con su rol:

| Documento | Quién lo llena | Quién escribe | Variable |
|---|---|---|---|
| **Inventario** | Tu automatización Odoo → Sheets (ya existente) | Solo lectura para el bot | `SHEETS_INVENTARIO_DOCUMENTO_ID` |
| **Operativo** | El bot (clientes, pedidos, carritos…) + tú a mano (fichas de crédito, condiciones) | Lectura y escritura | `SHEETS_DOCUMENTO_ID` |

Si dejas `SHEETS_INVENTARIO_DOCUMENTO_ID` vacío, el inventario se lee del
mismo documento operativo, pestaña `Stock_Real` — útil para probar sin tener
todavía el Sheet que alimenta Odoo. En cuanto lo configures, el bot **deja de
escribir** en ese documento (línea `reemplazar_productos` en
`api/backends/sheets.py`): no compite con la sincronización de Odoo.

### 1. El Sheet de INVENTARIO (el que ya alimenta tu automatización de Odoo)

El bot acepta **los encabezados tal cual los exporta Odoo**, sin que tengas
que renombrar ninguna columna. Estos son los que mencionaste y sus alias
reconocidos (ver `ALIAS_STOCK` en `api/backends/sheets.py` si necesitas
agregar más variantes):

| Tu columna en Odoo | Campo interno | Obligatoria |
|---|---|---|
| `Referencia Interna` | `default_code` | **Sí** — sin esto la fila se ignora |
| `Nombre` | `name` | Sí |
| `Precio de venta` | `list_price` | Sí |
| `Existencias` / `Cantidad disponible` | `stock_real` | Sí |
| `Marca` | `marca` | No — habilita buscar "balatas Nissan" |
| (no tienes esta hoy: agrégala si quieres filtrar por modelo) | `modelo` | No |
| `Categoría del Producto` | `categoria` | No — habilita buscar "filtros", "frenos" |
| `Código de Barras` | `codigo_barras` | No |
| (no tienes esta hoy) | `imagen_url` | No — si la agregas, el bot manda la foto al cliente |
| `Costo` | *(no se usa)* | — el bot nunca expone el costo, solo el precio de venta |

**No necesitas tocar tu Sheet de inventario para que esto funcione hoy** —
Marca ya viene, y con eso el bot puede filtrar "balatas Nissan". `Modelo`,
`imagen_url` y el rango de año (`Año Desde`/`Año Hasta`, mismo patrón) son
opcionales: si más adelante las agregas como columnas nuevas en tu hoja de
Odoo, el bot las reconoce solas sin ningún cambio de código.

Rango de año: si agregas `Año Desde` / `Año Hasta` por producto, el bot filtra
"repuestos para un Spark 2015" con precisión. Sin esas columnas, el filtro de
año simplemente no aplica (no rompe nada).

### 2. El Sheet OPERATIVO nuevo — pestañas a crear

Crea un Google Sheet nuevo (no reutilices el de v4) y compártelo con la
cuenta de servicio (o usa la misma cuenta que ya usa v4/v5 en Cloud Run —
tiene los permisos). Estas son las pestañas y **encabezados exactos** (fila 1,
tal cual, el bot los crea al escribir pero léelos primero para no fallar la
primera vez):

- `Clientes` — la crea sola el bot al primer chat. No la llenes a mano.
- `Clientes_Seguridad` — **la llenas tú**: la base de clientes con crédito,
  cupo y datos de KYC. Encabezados:
  `id_cliente, nombre, celular, nit, tipo, estado, saldo_deuda, correo, direccion, ciudad, placa, ref_ultimo_pedido, cupo_credito`
- `Condiciones_Comerciales` — **la llenas tú (opcional)**: precio especial y
  bodega por cliente. Sin fila para un cliente = precio de lista + bodega por
  dirección. Encabezados: `id_cliente, bodega_asignada, ajuste_precio_pct`
  (`bodega_asignada` = `MED` / `BOG` / `CAL`; `ajuste_precio_pct` negativo
  descuenta, positivo recarga, ej. `-8` = 8% de descuento)
- `Consentimientos`, `Perfil_Cliente`, `Carritos`, `Pedidos`, `Envios`,
  `Pagos_Parciales` — las crea/llena el bot solo. No las toques a mano.

### 3. Cómo te registras tú para probar (regla clave para la demo)

**En producción por WhatsApp** el número de celular identifica al cliente
automáticamente — Meta exige que ya no sea un número compartido y el bot
resuelve la ficha por `celular` en `Clientes_Seguridad` sin nada más. Esto
**ya está construido** (`identificar()` en `api/flujo.py`), no hace falta
tocar nada cuando pasen a WhatsApp.

**Para la demo por Telegram desde tu único número:** agregué un mecanismo de
autoregistro por NIT (`gate_nit` en `api/flujo.py`, cubierto por
`test_gate_nit_adopta_ficha_por_nit_desde_numero_no_identificado`). El bot
**nunca pregunta "crédito o contado"** ni te dice cuál eres — solo pide tu
número de identificación (cédula/NIT). Si tu número **no** tiene ficha
todavía, el número que escribas se busca en toda la base — si coincide con
alguna fila de `Clientes_Seguridad`, "te conviertes" en ese cliente para el
resto de la conversación (nombre, cupo, cartera, condiciones, todo — crédito
o contado se resuelve internamente). Así, **desde tu mismo Telegram**, puedes
vivir 20 casos distintos escribiendo un NIT distinto cada vez. Esto solo
aplica mientras tu número no esté ya identificado — si tu número ya tiene
ficha propia, el número solo valida contra esa ficha (no se puede "robar"
otra identidad ya identificada, así el mecanismo no cruza a producción por
WhatsApp con riesgo alguno). Si el número que escribes no está en ninguna
ficha, el bot arranca un registro corto (nombre, ciudad, correo) y te crea
como cliente de contado — el crédito solo lo concede Cartera a mano.

### 4. Veinte clientes de prueba con casos variados — para pegar en `Clientes_Seguridad`

Filas listas para copiar y pegar (separa por tabulador o usa "Pegado
especial → Solo valores" para que no arrastre formato). El primer bloque de
columnas es `Clientes_Seguridad`; debajo está `Condiciones_Comerciales` para
los que tienen precio especial o bodega fija. **Edita la fila `CLI-000020`
con tu propio NIT/nombre** para tener también un caso "tuyo" reservado.

| id_cliente | nombre | celular | nit | tipo | estado | saldo_deuda | correo | direccion | ciudad | placa | ref_ultimo_pedido | cupo_credito |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CLI-000001 | Carlos Mendoza | 3105551001 | 900123456 | credito | activo | 0 | carlos.mendoza.demo@gmail.com | Cra 15 #85-20, Bogotá | Bogotá | ABC123 | PED-000088 | 5000000 |
| CLI-000002 | Lucía Restrepo | 3105551002 | 901987654 | credito | bloqueado | 2800000 | lucia.restrepo.demo@gmail.com | Cl 10 #43-12, Medellín | Medellín | XYZ789 | PED-000041 | 3000000 |
| CLI-000003 | Andrés Quintero | 3105551003 | 800111222 | contado | activo | 0 | andres.quintero.demo@gmail.com | Av 6N #23-40, Cali | Cali | CAL456 | PED-000012 | 0 |
| CLI-000004 | María Fernanda Hoyos | 3105551004 | 521234567 | contado | activo | 0 | maria.hoyos.demo@gmail.com | Cra 50 #72-18, Barranquilla | Barranquilla | BAQ221 |  | 0 |
| CLI-000005 | Jorge Eliecer Páez | 3105551005 | 791112223 | contado | activo | 0 | jorge.paez.demo@gmail.com | Cl 5 #12-08, Bucaramanga | Bucaramanga | BGA330 | PED-000003 | 0 |
| CLI-000006 | Diana Patricia Silva | 3105551006 | 900222333 | credito | activo | 0 | diana.silva.demo@gmail.com | Cl 80 #11-45, Bogotá | Bogotá | DPS112 |  | 200000 |
| CLI-000007 | Ricardo Alfonso Beltrán | 3105551007 | 901333444 | credito | activo | 0 | ricardo.beltran.demo@gmail.com | Autopista Norte Km 21, Girardota | Girardota | RAB775 | PED-000055 | 20000000 |
| CLI-000008 | Sandra Milena Ortiz | 3105551008 | 800444555 | credito | bloqueado | 4200000 | sandra.ortiz.demo@gmail.com | Av 4N #12-30, Cali | Cali | SMO990 |  | 4000000 |
| CLI-000009 | Felipe Andrés Zuluaga | 3105551009 | 521555666 | contado | activo | 0 | felipe.zuluaga.demo@gmail.com | Cl 33 #70-10, Medellín | Medellín | FAZ441 |  | 0 |
| CLI-000010 | Claudia Esperanza Rojas | 3105551010 | 791666777 | credito | activo | 0 | claudia.rojas.demo@gmail.com | Cra 7 #45-60, Bogotá | Bogotá | CER223 | PED-000071 | 1500000 |
| CLI-000011 | Álvaro José Martínez | 3105551011 | 900777888 | contado | activo | 0 | alvaro.martinez.demo@gmail.com | Cl 30 #8-15, Cartagena | Cartagena | AJM667 |  | 0 |
| CLI-000012 | Natalia Andrea Correa | 3105551012 | 901888999 | credito | activo | 0 | natalia.correa.demo@gmail.com | Cra 100 #5-20, Cali | Cali | NAC334 | PED-000029 | 8000000 |
| CLI-000013 | Sergio Iván Duarte | 3105551013 | 800999000 | contado | activo | 0 | sergio.duarte.demo@gmail.com | Av 30 de Agosto #40-12, Pereira | Pereira | SID556 |  | 0 |
| CLI-000014 | Paola Andrea Muñoz | 3105551014 | 521000111 | credito | activo | 0 | paola.munoz.demo@gmail.com | Cl 45 #20-33, Bucaramanga | Bucaramanga | PAM887 |  | 3500000 |
| CLI-000015 | Wilson Fabián Torres | 3105551015 | 791111000 | credito | bloqueado | 900000 | wilson.torres.demo@gmail.com | Cra 5 #10-20, Ibagué | Ibagué | WFT223 |  | 1000000 |
| CLI-000016 | Gloria Inés Cárdenas | 3105551016 | 900112200 | contado | activo | 0 | gloria.cardenas.demo@gmail.com | Cl 20 #15-40, Manizales | Manizales | GIC998 |  | 0 |
| CLI-000017 | Mauricio Enrique Gómez | 3105551017 | 901223300 | credito | activo | 0 | mauricio.gomez.demo@gmail.com | Cra 13 #90-10, Bogotá | Bogotá | MEG112 | PED-000010 | 12000000 |
| CLI-000018 | Yolanda del Carmen Ríos | 3105551018 | 800334400 | contado | activo | 0 | yolanda.rios.demo@gmail.com | Cl 40 #22-18, Villavicencio | Villavicencio | YCR445 |  | 0 |
| CLI-000019 | Camilo Ernesto Vargas | 3105551019 | 521445500 | credito | activo | 0 | camilo.vargas.demo@gmail.com | Cl 65 #30-12, Medellín | Medellín | CEV778 |  | 50000 |
| CLI-000020 | **← TU NOMBRE** | **← TU NÚMERO DE TELEGRAM** | **← UN NIT QUE TÚ ELIJAS** | credito | activo | 0 | tu.correo@gmail.com | tu dirección | tu ciudad | TUY000 |  | 10000000 |

Casos que cubren (para probar rápido con el NIT correspondiente):
- **900123456** → crédito activo, cupo amplio, en Bogotá con -8% (ver abajo).
- **901987654** → crédito **bloqueado por cartera** (saldo pendiente).
- **900222333** → crédito con **cupo bajísimo** ($200.000): arma un pedido de
  cualquier balata y te va a rechazar por cupo, mandándote a Cartera.
- **521445500** → cupo de $50.000: el caso más extremo de "cupo insuficiente".
- **901333444** → cupo muy alto ($20.000.000): para probar pedidos grandes sin fricción.
- Los `contado` (800111222, 521234567, 791112223…) → nunca pasan por
  validación de cupo, van directo a pagar.
- **← TU NIT** (fila 20) → tu caso personalizado, con crédito y cupo alto.

`Condiciones_Comerciales` — precio especial y bodega fija para los que la
tengan (deja sin fila a los que no, y les aplica precio de lista + bodega por
dirección):

| id_cliente | bodega_asignada | ajuste_precio_pct |
|---|---|---|
| CLI-000001 | BOG | -8 |
| CLI-000002 | MED | 0 |
| CLI-000007 | MED | -5 |
| CLI-000010 | BOG | -5 |
| CLI-000012 | CAL | -10 |
| CLI-000017 | BOG | -12 |
| CLI-000020 | BOG | -10 |

### 5. Checklist para conectar tu inventario real

1. Confirma que tu automatización Odoo → Sheets sigue viva y escribiendo en
   una hoja con pestaña `Stock_Real` (o dime el nombre real y lo configuro en
   `SHEETS_INVENTARIO_PESTANA`).
2. Comparte ese Sheet con la cuenta de servicio de Cloud Run (mismo permiso
   "Editor" que ya tiene el Sheet de v4 — aunque el bot solo lea de ahí, Sheets
   exige el mismo nivel de acceso para leer vía API).
3. Crea el Sheet **operativo nuevo**, comparte con la misma cuenta, y pega las
   pestañas `Clientes_Seguridad` y `Condiciones_Comerciales` de arriba.
4. En Cloud Run, configura:
   ```
   BACKEND=sheets
   SHEETS_DOCUMENTO_ID=<id del Sheet operativo nuevo>
   SHEETS_INVENTARIO_DOCUMENTO_ID=<id del Sheet que alimenta Odoo>
   ```
5. Redeploy (`gcloud run deploy chatbot-odoo-v5 --image ...`) y prueba
   `consultar_stock` con una marca real de tu catálogo.

---

### Cómo cambiar cada switch

#### 1. **Facturación** — PDF propio vs. servicio externo

**Opción A: PDF propio** (por defecto, gratis)
```bash
FACTURACION=pdf
FACTURA_NUMERADOR=1000        # Número de factura inicial
FACTURA_LEYENDA="Documento de venta"
```
El bot genera PDFs numerados automático. Cada factura es una serie (FV-1000, FV-1001, etc.).

**Opción B: Tu servicio de facturación** (Siigo, Alegra, Factus, Odoo, etc.)
```bash
FACTURACION=externo
FACTURA_EXTERNA_URL=https://tu-servicio.com/api/facturas
```
El bot llama a tu servicio con:
```json
POST /api/facturas
{
  "numero": "FV-1000",
  "cliente": "Juan García",
  "items": [...],
  "total": 150000,
  "pdf_base64": "JVBERi0xLjQ..."
}
```
Tu servicio devuelve:
```json
{
  "numero": "FV-1000",
  "validez": "fiscal",
  "pdf_base64": "..."
}
```
Si tu servicio falla, **el bot igual emite la factura propia** y sigue adelante. El cliente no se entera.

#### 2. **Logística** — Demo vs. Real

**Opción A: Simulador** (para demostración)
```bash
LOGISTICA=simulada
DEMO_MINUTOS_ENTREGA=10      # Todo el ciclo cabe en 10 minutos reales
```
Los estados avanzan por tiempo transcurrido:
- 0 min: "Confirmado, lo estamos alistando"
- 1 min (10% del tiempo): "En alistamiento"
- 2.5 min (25%): "Salió de bodega" + mapa
- 7.5 min (75%): "Ya casi"
- 10 min (100%): "Llegó, ¿confirmas?"

El cliente ve un mapa en tiempo real interpolado entre bodega y destino.

**Opción B: Odoo Inventario real** (cuando compren el plan de pago)
```bash
LOGISTICA=odoo
BACKEND=odoo
ODOO_URL=https://tu-odoo.com
ODOO_DB=base_de_datos
ODOO_USUARIO=api_user
ODOO_CONTRASENA=api_password
```
El bot lee envíos reales de Odoo y los estados se actualizan por los cambios en Inventario.

#### 3. **WhatsApp** — Cómo activar

**Paso 1: Cambiar el canal**
```bash
CANAL=whatsapp
```

**Paso 2: Conectar Meta WhatsApp Cloud API**

En n8n, el flujo `02-enviar-mensaje.json` detecta el canal y enruta así:

- **Telegram**: escribe cuando quiera, sin restricciones
- **WhatsApp**: dentro de la ventana de 24 h → mensaje normal
- **WhatsApp fuera de 24 h**: solo plantillas aprobadas por Meta (templates)

**Paso 3: Configurar credenciales en n8n**
```
Meta API Token: Tu token de WhatsApp Cloud
Teléfono ID: ID de tu número de negocio
```

**Paso 4: Verificar que el flujo ruta bien**

El flujo 02 tiene un nodo "Si canal" que envía a:
- `Telegram Send` → usa la API de Telegram
- `WhatsApp Send` → usa la API de Meta

En producción, diferencia entre:
- `tipo: "texto"` → mensaje normal (dentro de 24 h)
- `tipo: "plantilla"` → template aprobada (fuera de 24 h)

Para fuera de 24 h, crea una plantilla en Meta:

```
Hola {{1}},

Tu pedido #{{2}} está en camino.
Estimado de entrega: {{3}} min.

Ver envío: {{4}}
```

Luego en el código, cuando pase 24 h desde el último mensaje del cliente:
```python
mensaje = Mensaje(
    tipo="plantilla",
    template_name="pedido_en_ruta",
    parametros=["Juan", "PED-1000", "15", "maps.google.com/..."]
)
```

---

## Qué falta (pendientes de implementación)

### Código pendiente

- [ ] **WhatsApp nativo** — Actualmente es un stub en el flujo 02. Necesita la integración real con Meta Cloud API.
- [ ] **Proactivo** (configuración existe, no implementado):
  - Carrito quieto 2 h → mensaje de retoma
  - Cotización sin respuesta 24 h → seguimiento
  - Pedido entregado → pedir reseña
- [ ] **`PAGO_LEER_COMPROBANTE`** — Modelo de visión que lee el monto del comprobante y lo compara con el total del pedido (validación automática del pago).
- [ ] **BackendOdoo** contra instancia real — Está escrito pero nunca se ha ejecutado en Odoo. Falta pruebas contra un servidor Odoo vivo.

### Configuración requerida (no código)

- [ ] Importar los 5 JSON de `v4/n8n/` en la instancia de n8n
- [ ] Variables en n8n:
  - `API_URL` → URL de tu Cloud Run
  - `API_TOKEN` → token de autenticación
  - `N8N_WEBHOOK_ENVIAR_URL` → webhook del flujo 02
- [ ] Credenciales:
  - **Telegram**: `TELEGRAM_BOT_TOKEN` (de BotFather)
  - **WhatsApp**: Meta API token y teléfono ID
  - **Google Sheets**: `SHEETS_DOCUMENTO_ID` (ID del documento compartido)
  - **Groq**: `GROQ_API_KEY` (de https://console.groq.com)
  - **NVIDIA NIM** (opcional): `NVIDIA_API_KEY`
  - **Odoo**: URL, usuario, contraseña (si usas BACKEND=odoo)

### Despliegue

- [ ] Elegir proveedor y desplegar — ver `DESPLIEGUE.md` (Cloud Run, Docker propio, AWS, Azure, DigitalOcean)
- [ ] Programar `/logistica/tick` cada minuto (Cloud Scheduler / cron / equivalente del proveedor, o el flujo n8n 05)

---

---

## Despliegue

La guía completa — Google Cloud Run, Docker en servidor propio, AWS, Azure,
DigitalOcean, los dos modelos de negocio (alojamiento centralizado vs. el
cliente aloja), y cómo dejar que un agente de IA haga el despliegue solo —
está en **[`DESPLIEGUE.md`](DESPLIEGUE.md)**. No la dupliques aquí.

Resumen de un minuto (Cloud Run, ya verificado en producción):

```bash
gcloud builds submit --tag gcr.io/MI_PROYECTO/chatbot-odoo v4/api/
gcloud run deploy chatbot-odoo \
  --image gcr.io/MI_PROYECTO/chatbot-odoo --region us-central1 \
  --service-account CUENTA-SERVICIO@MI_PROYECTO.iam.gserviceaccount.com \
  --env-vars-file env-vars.yaml
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" --uri "https://TU-URL/logistica/tick" \
  --http-method POST --headers "x-api-key=TU_API_TOKEN"
```

**Conectar Telegram**: en BotFather, `/setwebhook` apuntando a
`https://TU-URL/chat`, o dejar que n8n reciba de Telegram y haga POST a ese
mismo endpoint (ver "Flujos n8n" más abajo).

**Conectar Odoo (sincronización de stock)**: el contrato real del endpoint,
el paso a paso confirmado para Odoo Online plan gratuito, y la alternativa
para Odoo de pago están en `DESPLIEGUE.md`, sección D.

---

---

## Primeros pasos

### 1. Clonar y configurar localmente

```bash
git clone https://github.com/itzhiarayuro/chatbot_odoo.git
cd chatbot_odoo/v4

# Copiar ejemplo de configuración
cp api/.env.ejemplo api/.env

# Instalar dependencias
pip install -r api/requirements.txt
```

### 2. Ver el bot en acción (sin credenciales)

```bash
# Demo local — ciclo completo sin Telegram, sin Sheets, sin IA real
MODO_SIMULADO=true python -m api.demo_local
```

Te pedirá:
```
¿Qué buscas?
> balatas versa
```

Verás el flujo completo: búsqueda, carrito, pedido, pago, factura, envío simulado.

### 3. Ejecutar tests

```bash
# 27 tests en verde (sin credenciales)
pytest api/tests/ -v

# Tests específicos
pytest api/tests/test_catalogo.py -v     # búsqueda difusa
pytest api/tests/test_logistica.py -v    # máquina de estados
pytest api/tests/test_pdf.py -v          # generación de PDFs
```

### 4. Servidor local para desarrollo

```bash
# Edita api/.env con tus valores:
# GROQ_API_KEY=gsk_...
# BACKEND=memoria (o sheets/odoo)

uvicorn api.main:app --reload --env-file api/.env
```

El servidor corre en `http://localhost:8000`.

Endpoints:
- `POST /chat` → conversación
- `POST /pagos/comprobante` → valida foto de pago
- `GET /logistica/tick` → avanza envíos
- `GET /stock/sync` → sincroniza inventario
- `GET /health` → status del servidor

### 5. Conectar n8n localmente (opcional)

1. Levanta n8n: `docker run -it -p 5678:5678 n8n`
2. En n8n, crea credenciales HTTP:
   - URL base: `http://localhost:8000`
   - Token: el que pusiste en `API_TOKEN`
3. Importa los 5 flujos de `v4/n8n/*.json`
4. Prueba: abre Telegram, manda un mensaje al bot

---

## Desarrollo local

```bash
cd v4

# Sin llaves de IA (demo directa)
MODO_SIMULADO=true python -m api.demo_local

# Con llaves de IA
MODO_SIMULADO=true GROQ_API_KEY=gsk_... python -m api.demo_local

# Tests
pip install -r api/requirements.txt
pytest api/ -v

# Servidor local
uvicorn api.main:app --reload --env-file api/.env
```

---

## Flujos n8n

Importar en este orden desde `v4/n8n/`:

| Archivo | Qué hace |
|---|---|
| `01-canal-entrada.json` | Trigger Telegram → POST /chat → responde |
| `02-enviar-mensaje.json` | Switch Telegram/WhatsApp (portado de v3) |
| `03-pago-comprobante.json` | Foto del pago → POST /pagos/comprobante |
| `04-notificar-proactivo.json` | La API empuja mensajes proactivos |
| `05-tick-logistica.json` | Alternativa a Cloud Scheduler (opcional) |

Variables de entorno en n8n:
- `API_URL` — URL de Cloud Run (ej. `https://chatbot-odoo-xxx.run.app`)
- `API_TOKEN` — el mismo que `API_TOKEN` del `.env`
- `N8N_WEBHOOK_ENVIAR_URL` — URL del webhook del flujo 02

---

---

## Guion de demo (10 minutos)

Perfecto para ruedas de negocios, presentaciones o validación con clientes.

1. **Catálogo** — *"¿qué balatas tienen para Nissan Versa?"*
   - Bot responde con 2 opciones, en prosa, no en lista
   - Muestra disponibilidad real

2. **Carrito** — *"deme 2 balatas delanteras"*
   - Carrito guardado localmente
   - Bot confirma: "Tengo 2 en stock, van a quedar 1 disponible"

3. **Pedido** — *"confirmo"*
   - Comprobante PDF en el chat con los datos de pago
   - Número de pedido, cliente, items, total, cta. bancaria

4. **Pago** — envía una foto del comprobante
   - En demo aprueba automático (PAGO_AUTOVALIDAR=true)
   - Factura PDF generada en segundos

5. **Logística** — *"¿cuándo llega?"*
   - Bot responde con estado (alistamiento, en ruta, etc.)
   - Envía enlace de Google Maps con posición en tiempo real
   - Avanza en tiempo real

6. **Entrega** — después de DEMO_MINUTOS_ENTREGA minutos
   - Bot pregunta: "¿me confirmas que lo recibiste?"
   - Cliente confirma → ciclo cerrado

### Switches en vivo (para impresionar)

Pausa la demo y edita `api/.env`:

```bash
# ANTES
PAGO_AUTOVALIDAR=true
DEMO_MINUTOS_ENTREGA=10

# DESPUÉS
PAGO_AUTOVALIDAR=false      # Ahora el vendedor aprueba pagos manualmente
DEMO_MINUTOS_ENTREGA=1      # El pedido "llega" en 60 segundos
FACTURACION=externo         # Factura desde tu servicio (si lo tienes)
CANAL=whatsapp              # Bot contesta por WhatsApp (si está configurado)
```

Reinicia el servidor y el cliente ve los cambios sin rediseño.

---

## Troubleshooting

Errores comunes y soluciones. Para casos más específicos, ver `TROUBLESHOOTING.md`.

### "ModuleNotFoundError: No module named 'api'"
```bash
# Asegúrate de estar en v4/
cd chatbot_odoo/v4
python -m api.demo_local      # ✓ Correcto
```

### "GROQ_API_KEY not found"
```bash
# En demo, no lo necesitas
MODO_SIMULADO=true python -m api.demo_local

# En producción, agrégalo a api/.env
GROQ_API_KEY=gsk_...
```

### "Tests fallan con 'no such table'"
```bash
# Los tests corren en memoria, sin Sheets ni Odoo
# Si falla, probablemente hay un cambio que rompió la interfaz Backend
# Revisa:
cat api/tests/conftest.py      # Configuración de test
pytest api/tests/ -v           # Ejecuta todos
```

### "El bot responde con 'Hubo un error'"
1. Revisa logs: `cat logs/bot.log` (si está configurado)
2. Verifica que Groq/NVIDIA estén UP
3. Si todos los proveedores fallan, ve a `ia/persona.py` para la frase de emergencia

### "n8n no se conecta a la API"
```bash
# En n8n, verifica la URL y token
# Si corres localmente:
API_URL=http://localhost:8000
API_TOKEN=<el mismo de api/.env>

# Si desplegaste:
API_URL=https://tu-cloud-run.run.app
API_TOKEN=<el mismo de api/.env>

# Prueba conectividad:
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"usuario":"test","mensaje":"hola"}'
```

---

## Documentación profunda

- **`DESPLIEGUE.md`** — Guía completa de despliegue: Cloud Run, Docker en servidor propio, AWS, Azure, DigitalOcean; los dos modelos de negocio; cómo conectar Odoo; cómo delegarle el deploy a un agente de IA
- **`DECISIONES.md`** — Por qué está diseñado así (arquitectura, trade-offs, historias de bugs)
- **`TROUBLESHOOTING.md`** — Errores concretos y cómo debuggearlos
- **`../AGENTS.md`** — Estructura del proyecto, comandos, switches (siempre leer primero)
- **`../AIMemory/ESTADO.md`** — Estado actual, qué funciona, qué falta

---

## Estructura de archivos

```
v4/
  api/
    main.py                 Endpoints FastAPI
    config.py               Todos los switches
    modelos.py              Modelos de dominio
    ia/
      rotador.py            Failover entre proveedores + circuit breaker
      agente.py             Loop de tool-calling con auto-reparación
      persona.py            Personalidad del asesor
    herramientas/           catalogo, carrito, pedidos, envios, recomendaciones
    backends/
      base.py               Interfaz común
      memoria.py            Demo sin credenciales
      sheets.py             Google Sheets (hoy)
      odoo.py               XML-RPC (cuando compren)
    documentos/
      pdf.py                Motor PDF puro Python
      generador.py          Cotización, comprobante, factura
    logistica/
      simulador.py          Máquina de estados por tiempo
    canales/
      notificador.py        Empuja mensajes a n8n
    tests/                  pytest — corre sin credenciales
    Dockerfile
    requirements.txt
    .env.ejemplo
  n8n/
    01-canal-entrada.json
    02-enviar-mensaje.json
    03-pago-comprobante.json
    04-notificar-proactivo.json
    05-tick-logistica.json
  README.md
  DESPLIEGUE.md
  DECISIONES.md
  TROUBLESHOOTING.md
```
