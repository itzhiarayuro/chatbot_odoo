# PLAN_V5 — Spec de ejecución para Claude Code

**Bot:** Oscar, asesor de **La Tienda Del Repuesto**.
**Este archivo es un guion ejecutable.** Está escrito para que Claude Code, desde
la terminal, lo ejecute **fase por fase**, con agentes/goals, revisando primero
cómo está hecha la v4 y potenciándola. No es documentación decorativa: cada fase
tiene objetivo, qué construir, qué archivos, cómo verificar, y el checklist de
WhatsApp que debe pasar antes de darla por hecha.

---

## ESTADO ACTUAL (actualizado 2026-08-21) — leer esto primero

**Revisión + deploy 2026-08-21 (noche):** se corrieron las dos revisiones antes
de desplegar. `/code-review` (7 hallazgos) y una revisión de seguridad enfocada
en el flujo de pagos/auth. Se arreglaron y commitearon:
- Bypass de foto de pago (con `PAGO=wompi` la única fuente de verdad es el webhook firmado).
- Webhook Wompi falla-cerrado si falta el secreto de eventos.
- Bucle infinito de NIT: salida a contado tras 3 intentos.
- Abono varado al expirar reserva → aviso a cliente + Cartera (conciliación manual).
- OTP 2FA en claro en logs → solo en `MODO_SIMULADO`.
- Auth falla-cerrado sin `API_TOKEN` en despliegue real + comparación en tiempo constante.
- Sobrepago en webhook → se procesa el pedido pero el excedente se avisa a Cartera.
Deploy: revisión `chatbot-odoo-v5-00006`, 98 tests en verde, `/health` OK, `/chat`
pide Habeas Data con el token y responde 401 sin él. **v4 (`4.0.0`) intacto.**

**Flujo conversacional nuevo completado 2026-08-21 (rev `chatbot-odoo-v5-00007`,
113 tests):** construido con 2 subagentes en paralelo sobre una base compartida.
- Base: `Producto` con marca/modelo/categoría/año + `imagen_url`;
  `CondicionesComerciales` cableado al backend (precio especial + bodega por
  cliente); `api/precios.py` (`precio_para`, `calcular_flete`); `Pedido.total`
  suma flete.
- Catálogo: búsqueda por marca/modelo/categoría/año (filtra antes de puntuar),
  muestra la foto del producto y el precio especial del cliente.
- Pedido: precio especial en carrito y pedido; bodega que despacha (condiciones
  o heurística por dirección); flete sobre el subtotal en el total (link Wompi,
  PDF, mensaje); validación de cupo (solo crédito) → si supera el cupo remite a
  Cartera sin registrar. Sobrepago y abono varado ya remiten a Cartera (webhook).
- Verificado en vivo (python): cupo insuficiente rechaza, precio −8% aplicado,
  flete 3% sumado, bodega BOG por condiciones. **v4 intacto.**

**Sheet operativo real conectado 2026-08-22 (rev `chatbot-odoo-v5-00009`):**
`BACKEND=sheets` con el Sheet operativo del usuario
(`1DMtre6G0sz8V2yadgu7zF-5O3ftn8wRw7JttGRIKVnI`, cuenta `sheets-chatbot@...`
adjunta al servicio, igual que v4). Construido vía API (sin scripts manuales):
9 pestañas (Stock_Real, Clientes, Clientes_Seguridad, Condiciones_Comerciales,
Consentimientos, Perfil_Cliente, Carritos, Pedidos, Envios, Pagos_Parciales),
20 clientes de prueba con casos variados, 7 condiciones comerciales, 7
productos demo con marca/modelo/imagen (mientras se sube el catálogo real de
50k a Odoo). **Bug crítico encontrado y arreglado en el proceso:** los alias
canónicos de columna (`default_code`, `list_price`...) nunca hacían match
contra encabezados normalizados — cualquier Sheet con esos encabezados se leía
como catálogo vacío. Fix + test de regresión, 128 tests en verde. Flujo
completo verificado en producción real: consentimiento → identificación por
teléfono → crédito → NIT válido → KYC → asesoría, con el estado persistido
correctamente en el Sheet entre llamadas HTTP separadas.
**Inventario Odoo — hallazgo 2026-08-22 (rev `chatbot-odoo-v5-00010`, SIN DECIDIR AÚN):**
El usuario creó un Sheet nuevo (`1vpTbC7wW-WNjJl_X7sEv91ijopyGzZcWFS6fthEnwUA`,
config actual de `SHEETS_INVENTARIO_DOCUMENTO_ID`) para que la automatización
Odoo→Sheets alimentara el inventario de v5 — pero **ese Sheet sigue vacío**
(solo encabezados, 0 filas). Investigando, se encontró que **la sincronización
real de Odoo YA está corriendo hace tiempo hacia el Sheet que usa la v4**
(`bd_dispartes`, id `1KWF4ehfvj2_xm7v7TvsskUqAu0aDSkOKfTnmf-wfIiY`,
`SHEETS_DOCUMENTO_ID` de la v4) — verificado en vivo: pestaña `Stock_Real` con
50k productos reales, encabezado `default_code, name, list_price, stock_real`
(4 columnas, sin marca/modelo/categoría/imagen todavía).

**Recomendación dada al usuario (pendiente de confirmar):** apuntar
`SHEETS_INVENTARIO_DOCUMENTO_ID` de v5 al mismo Sheet `1KWF4ehfvj2_xm7v7TvsskUqAu0aDSkOKfTnmf-wfIiY`
que ya usa la v4, en vez de esperar a que Odoo escriba también al Sheet nuevo
vacío. Es seguro: BackendSheets nunca escribe en `inventario_documento_id`
cuando es distinto del documento operativo (guard en `reemplazar_productos`,
cubierto por test) — la v5 solo LEE ese Sheet, cero riesgo de dañar la v4 ni
la sincronización de Odoo. El Sheet nuevo (`1vpTbC7w...`) quedaría sin usar.

Si más adelante se quiere marca/categoría/imagen en v5, es un cambio aditivo
en el cron de Odoo (agregar columnas a la derecha de las 4 actuales, sin
reordenar) — no toca la v4 porque las columnas desconocidas se ignoran.

**Pendiente:** el usuario dijo "ahora vuelvo" antes de decidir. Falta:
1. Confirmar si apuntamos v5 al Sheet de la v4 (`1KWF...`) — recomendado.
2. Si sí, correr `gcloud run services update chatbot-odoo-v5 --region
   us-central1 --update-env-vars SHEETS_INVENTARIO_DOCUMENTO_ID=1KWF4ehfvj2_xm7v7TvsskUqAu0aDSkOKfTnmf-wfIiY`
   y verificar `listar_productos()` trae los 50k reales.

Pendiente del usuario: pegar las 50k referencias desde su export de Odoo en la
pestaña `Stock_Real` del Sheet de inventario (copiar-pegar directo, sin reformateo).
(Opcional: editar `CLI-000020` en el Sheet operativo con datos reales.)

**Hecho y verificado en producción** (nada más de las Fases 1-9 está construido —
esto es únicamente scaffolding + una porción de la Fase 7):

- Rama git `v5`, carpeta `v5/` (copia de `v4/`), commiteada y limpia.
- Servicio Cloud Run **`chatbot-odoo-v5`** desplegado, `--max-instances 1`,
  `BACKEND=memoria` (a propósito: así no toca el Google Sheet real que usa v4/el
  presidente; cuando se implemente la Fase 1 hay que decidir si v5 pasa a
  `BACKEND=sheets` con un Sheet propio, ver §2.3).
- **Pago Wompi** (parte de la Fase 7): `v5/api/pagos/wompi.py` genera el link de
  Web Checkout con firma de integridad y valida el checksum del webhook de
  eventos. Endpoint `POST /pagos/webhook` en `v5/api/main.py`, reutiliza
  `procesar_pago()` de `ciclo.py` (mismo camino que ya factura y despacha).
  Switch `PAGO=wompi` en `config.py`. **Llaves de sandbox ya configuradas** como
  env vars en el servicio `chatbot-odoo-v5` (`WOMPI_PUBLIC_KEY`,
  `WOMPI_INTEGRITY_SECRET`, `WOMPI_EVENTS_SECRET`) — verificar con
  `gcloud run services describe chatbot-odoo-v5 --region us-central1`, no pedirle
  las llaves de nuevo al usuario.
- **Bot de Telegram de dev** (`@Dispartes_v2_bot`) conectado end-to-end: n8n tiene
  una carpeta nueva con copias de los flujos **01, 02, 04** (rutas de webhook
  renombradas a `enviar-mensaje-v5` y `notificar-v5` para no chocar con las de
  v4), usando la credencial `Telegram dev bot (v5)`. `N8N_NOTIFICAR_URL` de
  `chatbot-odoo-v5` ya apunta a `.../webhook/notificar-v5`. Probado real: mensaje
  por Telegram → Oscar responde vía v5.
- **Fases 1-7 construidas y con 90/90 tests en verde** (sesión del 2026-08-21,
  después de la de Wompi):
  - **Fase 1** (Habeas Data + identificación): `flujo.gate_consentimiento` +
    `identificar`; pestañas/estructuras `Clientes_Seguridad`, `Consentimientos`,
    `Perfil_Cliente`; semilla de 5 clientes en `BackendMemoria.FICHAS_SEMILLA`.
  - **Fase 2** (crédito/contado + bloqueo cartera): `flujo.gate_tipo` +
    `gate_nit`.
  - **Fase 3** (KYC): `flujo.gate_kyc` — pregunta un dato de seguridad
    (ciudad/placa/ref_ultimo_pedido) una vez por conversación, 3 intentos antes
    de derivar a humano.
  - **Fase 4** (memoria dinámica): `herramientas/perfil.py` —
    `tocar_perfil()` en cada turno, tool `actualizar_perfil` para que el
    modelo guarde vehículos/notas: se inyecta en `construir_sistema`.
  - **Fase 5** (búsqueda + ocultar stock): `catalogo._consultar_stock` ya no
    revela cantidades ni dice "AGOTADO"; `persona.py` guía marca→modelo
    cuando el cliente está perdido; todos los clientes son mayoristas.
  - **Fase 6** (2FA por correo): `seguridad/otp.py` (Gmail SMTP gratis, log si
    no hay credenciales); `registrar_pedido` genera el código solo si hay
    correo en ficha; `ciclo.procesar_pago` ya NO despacha automáticamente —
    factura pero espera 2FA; tool `verificar_codigo_2fa` libera el despacho
    que quedó pendiente.
  - **Fase 7 completa**: `Pedido.reserva_expira_en` (TTL 24h configurable),
    `ciclo.tick_reservas` + `POST /reservas/tick` liberan stock solo (usa que
    `EXPIRADO` no cuenta en `ESTADOS_QUE_RESERVAN`, cero cambios en
    `catalogo.py`); `POST /pagos/webhook` ahora **acumula** pagos parciales
    (`PagoParcial`, idempotente por `evento_id`) y solo libera al completar
    el 100%.
  - **⚠️ BUG CRÍTICO encontrado y corregido en el camino**: los gates que
    bloquean no guardaban el cliente antes de responder, y `identificar()`
    reseteaba `cliente.etapa` a `IDENTIFICACION` en cada turno sin importar si
    ya había avanzado — en una conversación real por Telegram (cada turno es
    una llamada HTTP nueva) esto hacía que el bot repitiera la pregunta de
    crédito/contado en bucle infinito. Corregido en `main.py` (guarda cliente
    en cada gate que bloquea) y `flujo.identificar` (solo avanza
    CONSENTIMIENTO→IDENTIFICACION, nunca retrocede). Cubierto por
    `test_persistencia_chat.py` para que no vuelva a pasar silenciosamente.
- **Fase 8 (WhatsApp) — parcial, a propósito**: lo que SÍ se construyó y es
  real: `canales/ventana.py` (`dentro_de_ventana_24h`, decide texto libre vs
  plantilla), reusa el tipo `Mensaje` `plantilla` que ya traía v4. Lo que NO
  se hizo — porque depende de credenciales que **solo el usuario puede dar**
  (verificación de negocio en Meta, `phone_number_id`, access token,
  plantillas registradas y aprobadas por Meta): conectar de verdad a Meta
  Cloud API, y la rama WhatsApp del flujo 02 de n8n sigue siendo un stub.
  Construir eso sin credenciales reales sería teatro, no una feature.
- **Fase 9 (multi-tenant) — scaffold deliberado, no enganchado**: `tenants.py`
  tiene el registro (`resolver_tenant`, `resolver_config`) con Oscar/La Tienda
  como único tenant; `resolver_config()` hoy devuelve la `Config` global de
  siempre, cero cambio de comportamiento. **No se enganchó a `main.py`** (el
  singleton `_config`/`obtener_backend()`) a propósito: es una refactorización
  de riesgo alto para hacerla a las carreras justo antes de una demo. El
  siguiente paso real está documentado en el docstring de `tenants.py`.
- **`v5/api` compila y pasa 90/90 tests** (`MODO_SIMULADO=true pytest api/tests/`
  desde `v5/`, con el venv en `/tmp/v5venv` si sigue vivo). Falta redesplegar
  a Cloud Run después de esta sesión — verificar con
  `gcloud run services describe chatbot-odoo-v5 --region us-central1
  --format="value(status.latestReadyRevisionName)"` si el código de hoy ya
  está en producción antes de asumir que sí.

**Gotchas de infraestructura para no repetir (perdieron tiempo real hoy):**
- El `Dockerfile` vive en `v4/api/` y `v5/api/`, **no en la raíz**. `gcloud run
  deploy --source .` falla. El build correcto es dos pasos:
  `gcloud builds submit --tag gcr.io/chatbot-odoo-505419/chatbot-odoo-v5 v5/api/`
  y luego `gcloud run deploy chatbot-odoo-v5 --image ...`.
- En este entorno, comandos bash encadenados con `&&` que incluyen operaciones
  pesadas de git (`git add`/`git rm --cached` sobre miles de archivos) **se
  cuelgan por timeout aunque el comando en sí no sea lento** — hay que separarlos
  en pasos y, si hace falta, correrlos en background. Pasó al limpiar una copia
  accidental de `google-cloud-sdk/` que se coló en `v5/` (ya está afuera y en
  `.gitignore`; si reaparece, es porque alguien volvió a copiar `v4/` completo con
  `cp -r` en vez de excluirla).
- El MCP de n8n **no tiene herramienta para crear credenciales** (por diseño, no
  expone secretos) — crear la credencial `Telegram API` nueva es siempre un paso
  manual del usuario en la UI de n8n.
- Al **duplicar workflows de n8n**, dos tipos de colisión de ruta de webhook:
  (a) el nodo **Telegram Trigger** copia un `webhookId` interno — se resuelve
  borrándolo y arrastrando un Telegram Trigger nuevo (genera uno distinto), no
  reutilizando el copiado; (b) nodos **Webhook** con un `path` fijo escrito a mano
  (ej. `enviar-mensaje`, `notificar`) — hay que renombrar el path en la copia.
- El nodo **"Descargar foto"** de `01 — Canal de entrada` tiene el token del bot
  **hardcodeado en la URL** (no en la credencial) — al duplicar el flujo para un
  bot nuevo, hay que cambiar esa URL a mano también.
- El campo `sourceProperty` del nodo **"Convert to File"** en `02 — Enviar
  mensaje` debe ser el string plano `body.archivo_b64`, **no** una expresión
  `={{ $json.body.archivo_b64 }}`. Se encontró que la versión **publicada/activa**
  del `02` de **v4 (producción)** todavía tiene la expresión rota — es
  posiblemente la causa de que la factura PDF no llegara por Telegram hace unos
  días. **No se tocó v4** (regla dura); si el usuario lo pide, aplicar el mismo
  fix ahí.
- La instrucción que el modelo usa para narrar la confirmación del pedido
  (`_registrar_pedido` en `pedidos.py`) debe bifurcar por `config.pago == "wompi"`
  — si no, el modelo sigue diciendo "mande la foto" aunque ya se mandó el link
  (bug real que se encontró y corrigió).

**Siguiente paso sugerido:** conseguir del usuario las credenciales de Meta
Cloud API (verificación de negocio, `phone_number_id`, access token) para
terminar la Fase 8 de verdad, y enganchar `tenants.py` a `main.py` (Fase 9)
con calma, no a las carreras. Antes de cualquiera de las dos: confirmar que
`chatbot-odoo-v5` en Cloud Run tiene el código de hoy desplegado.

---

## 0. Cómo se ejecuta este plan (léelo antes de tocar código)

**Reglas duras (no negociables):**
1. **No se toca la v4.** La carpeta `v4/` y el servicio Cloud Run `chatbot-odoo`
   están vivos y compartidos en Telegram con usuarios reales. La v5 vive en una
   carpeta **`v5/`** nueva (copia evolutiva de `v4/`), rama git `v5`, servicio
   `chatbot-odoo-v5`, y un **bot de Telegram de desarrollo aparte**.
2. **Regla de oro WhatsApp:** *si algo no se puede hacer dentro de los límites de
   WhatsApp Business (Meta Cloud API), no entra a la v5.* Todo se diseña contra
   esos límites desde el día uno, aunque se demuestre en Telegram. Ver §1.
3. **La marca es fija:** el bot es Oscar de La Tienda Del Repuesto (primer tenant),
   aunque la arquitectura soporte varios (§2).
4. **Mínimo viable primero.** Antes de construir infraestructura nueva, revisa si
   la v4 ya tiene la pieza (muchas ya existen: tipo de `Mensaje` `plantilla`,
   `recomendaciones.py`, panel de aprobación, simulador de logística).
5. **Cada fase termina verde:** tests pasando + demo real en Telegram + checklist
   WhatsApp + no rompiste la v4. Commit por fase.

**Orientación obligatoria (Fase 0 la ejecuta):** leer `AGENTS.md`, `ESTADO.md`,
`v4/DECISIONES.md`, `v4/DESPLIEGUE.md` y el código de `v4/api/` antes de escribir
nada. La v5 es una **evolución** de eso, no un rewrite.

**Sugerencia de agentes:** para cada fase, usar un agente Explore para mapear el
código de v4 que se reusa, y un agente de implementación por fase. No paralelizar
fases con dependencias (el orden de abajo respeta las dependencias).

---

## 1. Principio rector: los límites de WhatsApp (la restricción #1)

| Límite de Meta | Cómo condiciona el diseño |
|---|---|
| **Ventana de 24 h**: fuera de ella solo **plantillas pre-aprobadas** | Todo mensaje proactivo decide dentro/fuera de ventana y usa plantilla si está fuera |
| **Marketing: ~2 plantillas por usuario/24 h** (nivel Meta, todas las empresas) | El re-enganche tiene techo duro; priorizar a quién se contacta |
| **Categorías**: Marketing / Utility / Authentication | Avisos de pedido/pago/envío y **el OTP de 2FA** van como *utility/authentication*; promos como *marketing* |
| **Opt-in obligatorio** para proactivos | Registrar consentimiento (se junta con el Habeas Data, §Fase 1) |
| **Interactivos**: máx **3 botones** reply, listas hasta **10 filas** | El UX (elegir vehículo, sí/no, crédito/contado) se diseña con ese tope — nada de teclados libres |
| **Tiers**: 250 → 1K → 10K → 100K (según verificación de negocio + quality) | Cuántos clientes/día se pueden contactar |
| **Pricing por conversación/categoría** | El costo del proactivo depende de la categoría |

**Checklist WhatsApp (aplicar a CADA feature antes de construirla):** ¿sobrevive a
la ventana de 24 h? ¿necesita plantilla pre-aprobada? ¿respeta el cap de marketing?
¿el UX cabe en 3 botones / 10 filas? ¿requiere opt-in?

---

## 2. Arquitectura: toggle v4↔v5, n8n y multi-tenant

### 2.1 Toggle v4 ↔ v5
- **v4** = `v4/` + servicio `chatbot-odoo` (intacto).
- **v5** = `v5/` + servicio `chatbot-odoo-v5` (rama `v5`, bot de Telegram de dev).
- Alternar = a qué servicio apunta el routing / qué bot usas. Env `APP_VERSION`
  para dejarlo explícito.

### 2.2 n8n: los mismos flujos sirven para v4 y v5 (no se duplican)
Los 5 flujos no tienen lógica de negocio — son tubería entre canal y API:

| Flujo | Qué hace | Dirección |
|---|---|---|
| 01 — Canal de entrada | Telegram → `POST /chat` | entra |
| 02 — Enviar mensaje | switch Telegram/WhatsApp por `canal` | sale |
| 03 — Comprobante | foto del pago → `POST /pagos/comprobante` | entra |
| 04 — Notificador proactivo | la API empuja mensajes → reenvía por el 02 | sale |
| 05 — Tick logística | alternativa a Cloud Scheduler (apagado) | — |

Toda la inteligencia vive en la API. Por eso el toggle v4↔v5 es **routing** (la
URL de API a la que postean 01 y 03), no duplicar flujos. El flujo 02 ya conmuta
Telegram/WhatsApp, así que sirve para el WhatsApp de la v5 — lo único pendiente
ahí es implementar la rama WhatsApp/plantilla (Fase 8), que es *construir la
feature*, no *duplicar el flujo*.

### 2.3 Multi-tenant real
- **Hoy (v4)**: config single-tenant por env vars; `Config` global y
  `obtener_backend()` singleton (`v4/api/backends/__init__.py`).
- **v5**: **tenant key = `phone_number_id` de WhatsApp** (o bot id en Telegram
  demo). Con esa key se resuelve, por tenant: config (negocio, marcas, moneda),
  backend (Sheet propio), catálogo de plantillas.
- **Refactor**: `Config` → registry por tenant; `obtener_backend()` cachea una
  instancia **por tenant**. Aislamiento: un documento de Sheets por tenant.
- **Oscar / La Tienda Del Repuesto** es el tenant #1.

---

## 3. El flujo conversacional completo (máquina de estados)

Esta es la lógica que dictó el cliente. La v5 la implementa como una **máquina de
estados por cliente**, persistida (sobrevive reinicios, sirve igual en Telegram y
WhatsApp). Estado guardado en Sheets (§4), no solo en memoria del modelo.

```
[0] CONSENTIMIENTO (Habeas Data, Ley 1581)
      ├─ acepta → [1]
      └─ rechaza → fin cortés, no se puede continuar
[1] IDENTIFICACIÓN
      consulta base de clientes (§4 Clientes_Seguridad)
      ├─ existe    → carga perfil (nombre, tipo, estado, deuda, direcciones)
      └─ no existe → ofrecer CREAR cliente (con autorización de datos) → captura
                     nombre, celular, dirección, correo (Gmail real), etc.
[2] TIPO DE CLIENTE: crédito / contado
      ├─ CRÉDITO → pide NIT completo SIN dígito de verificación → match
      │     ├─ con crédito y NO bloqueado → continúa
      │     └─ BLOQUEADO por deuda → NO procede; deriva a analista de CARTERA;
      │           no se desbloquea hasta pago total
      └─ CONTADO → continúa
[3] PREGUNTAS DE SEGURIDAD (KYC)
      valida identidad con 3-4 campos aleatorios del registro (§4)
[4] ASESORÍA / BÚSQUEDA  (TODOS los clientes son MAYORISTAS)
      Si el cliente está perdido, arranca por MARCA → MODELO del vehículo y de ahí
      desprende qué partes necesita. Puede pedir muchas partes de un vehículo o ir
      pieza por pieza. NO se muestran cantidades: el producto aparece si hay, no
      aparece si no hay. → arma carrito (TRANSPARENTE: el carrito NO reserva nada)
[5] CONFIRMACIÓN DEL PEDIDO  → crea pedido RESERVADO_PENDIENTE_PAGO
      reserva ATÓMICA del stock vendible (= físico − reservas activas) y arranca el
      TEMPORIZADOR (`reserva_expira_en`). Genera factura + link/QR de pago (Wompi).
      Exige 2FA (OTP email) como control de identidad. ⚠️ CONFIRMAR orden
      pago↔2FA. Invariante para liberar: (pagado 100% ∧ 2FA verificado).
[6] PAGO  (Wompi — §Fase 7)  → PAGO_PARCIAL … → PAGADO
      el cliente paga por link/QR; el WEBHOOK firmado de Wompi (no la foto) es la
      verdad. Se ACUMULAN pagos parciales por referencia hasta el 100%. Mientras
      falte saldo: el pedido no se libera y el cliente queda bloqueado para nuevos
      pedidos. Si vence el temporizador sin llegar al 100% → EXPIRADO: se LIBERA la
      reserva (stock vuelve al pool), se avisa, y el abono queda como saldo a favor
      EN REVISIÓN (no se auto-aplica).
[7] LIBERACIÓN → logística despacha solo si (PAGADO 100% ∧ 2FA verificado).
```

**Memoria dinámica por cliente (transversal):** cada conversación guarda cómo
tratar al cliente (nombre preferido, vehículos, notas, preferencias) → base
dinámica que "aprende". No confundir con la memoria del modelo (§v4 `agente.py`):
esto es un **perfil persistido** en Sheets que se inyecta al sistema cada turno.
El tono: humano, confiable, "que no se vea robot" (reusar y reforzar
`v4/api/ia/persona.py`).

---

## 4. Modelo de datos (nuevas pestañas del Google Sheet)

Mismo documento, pestañas nuevas. La Fase 1 las crea con encabezados exactos (el
backend NO las crea solo — ver trampa conocida en `ESTADO.md`).

- **`Clientes_Seguridad`** (la base semilla): `nombre`, `celular`, `nit`,
  `tipo` (credito/contado), `estado` (activo/bloqueado), `saldo_deuda`, `correo`
  (Gmail real para 2FA), `direccion`, + **3-4 campos de preguntas de seguridad**
  (ej. `ciudad`, `placa`, `ref_ultimo_pedido`, `cupo_credito`).
  **Semilla (5 clientes) que debe generar la Fase 1:**
  - 2 de crédito: **uno activo con cupo**, **uno bloqueado con deuda** (no
    desbloqueable hasta pago total → cartera).
  - 3 de contado con datos variados.
  - Datos aleatorios pero coherentes; los correos los provee el usuario (reales).
- **`Consentimientos`**: `id_cliente`, `canal`, `aceptado` (bool), `fecha`.
  (Sirve también como **opt-in** de WhatsApp — §1.)
- **`Perfil_Cliente`** (memoria dinámica): `id_cliente`, `nombre_preferido`,
  `vehiculos`, `notas`, `preferencias`, `ultima_interaccion`.
- **`Pagos_Parciales`**: `pedido_id`, `referencia` (única por abono, ej.
  `PED-2026-00481-A1`), `monto`, `fuente` (simulado/wompi), `evento_id`
  (IDEMPOTENCIA: un webhook reintentado no suma dos veces), `fecha`, `acumulado`,
  `completo` (bool).
- **`OTP_2FA`**: `id_cliente`, `codigo`, `email`, `generado_en`, `expira_en`,
  `verificado`, `intentos`.
- **Campos de reserva en el Pedido** (nuevos): `estado` (ver §4.1),
  `reservado_desde`, `reserva_expira_en`, `total_factura`,
  `total_pagado_confirmado`, `saldo_pendiente`.

### 4.1 Modelo de reserva de inventario (DECIDIDO)

- **Carrito = transparente**, no reserva (estándar e-commerce; Amazon/Shopify/
  Magento reservan al crear el pedido, no en el carrito).
- **Reserva al CONFIRMAR el pedido** (`RESERVADO_PENDIENTE_PAGO`), no solo tras el
  2FA — el 2FA valida identidad, no que el dinero exista.
- Dos conceptos separados: **stock físico** (bodega) y **stock vendible**
  (= físico − reservas activas − margen de seguridad). Chat y búsqueda usan el
  vendible; el descuento físico ocurre al despachar.
- **Temporizador (TTL): 24 h base**, configurable por SKU/cliente: 2-4 h para
  última unidad / alta rotación, 12 h para cliente nuevo sin abono, 48 h solo con
  aprobación manual. **NO se renueva automáticamente** con cada abono (si no, un
  cliente paga poquito cada día y acapara semanas); máximo una extensión controlada.
- **Estados:** `RESERVADO_PENDIENTE_PAGO` → `PAGO_PARCIAL` → `PAGADO`/
  `LISTO_PARA_ALISTAR` → logística. Ramas: `EXPIRADO` (venció sin pago total →
  libera reserva), `CANCELADO`. (Evoluciona los estados de la v4 en `modelos.py`.)
- **Barrido automático:** un tick periódico (extiende `/logistica/tick` o un
  `/reservas/tick`) busca pedidos con `reserva_expira_en <= ahora` y
  `saldo_pendiente > 0`, los pasa a `EXPIRADO`, libera unidades atómicamente y
  avisa. El abono previo queda como saldo a favor EN REVISIÓN (no se auto-aplica a
  un pedido ya liberado).
- **Concurrencia:** la reserva es un check-and-commit atómico (`stock_vendible >=
  qty` antes de descontar). Requiere `--max-instances 1` o locking real (igual que
  la v4) para que 3 confirmaciones simultáneas no vendan de más. Reusa
  `comprometido()` / `productos_disponibles()` de `v4/api/herramientas/catalogo.py`.

**Precios y referencias:** por ahora se usa el catálogo actual. El cliente enviará
una base de precios/referencias más completa; cuando llegue, se importa sin cambiar
la lógica (misma forma que el catálogo de hoy).

---

## 5. Fases de implementación

> Cada fase: **Objetivo · Construir · Archivos · Verificar**. Demostrable en
> Telegram, validada contra el checklist WhatsApp, sin tocar la v4.

### Fase 0 — Orientación + scaffolding
- **Objetivo:** tener la v5 aislada y lista para construir.
- **Construir:** leer docs+código de v4; crear rama `v5`, carpeta `v5/` (copia de
  `v4/`), servicio `chatbot-odoo-v5`, bot de Telegram de dev; esqueleto de config
  por tenant (§2.3).
- **Verificar:** `chatbot-odoo-v5` responde `/health`; el bot de dev saluda como
  Oscar; la v4 sigue intacta.

### Fase 1 — Base de clientes + consentimiento (Habeas Data)
- **Objetivo:** estado [0] y [1] del flujo.
- **Construir:** pestañas `Clientes_Seguridad` (con semilla de 5), `Consentimientos`,
  `Perfil_Cliente`; gate de consentimiento al inicio; lookup de cliente y creación
  si no existe (con autorización de datos).
- **Archivos:** nueva herramienta `v5/api/herramientas/clientes.py`; ajustar
  `persona.py` (guion de consentimiento e identificación); backend Sheets (lectura
  de las pestañas nuevas).
- **Verificar:** cliente existente es reconocido por nombre; uno nuevo se crea;
  sin consentimiento no avanza.

### Fase 2 — Crédito / contado + bloqueo por cartera
- **Objetivo:** estado [2].
- **Construir:** rama crédito pide NIT (sin dígito de verificación) y hace match;
  estados `activo`/`bloqueado`; si bloqueado → mensaje + derivación a analista de
  cartera; no desbloquear hasta pago total.
- **Archivos:** `clientes.py` (match NIT, estado); `persona.py` (guiones).
- **Verificar:** el cliente semilla bloqueado NO puede pedir y recibe la ruta a
  cartera; el de crédito activo sí avanza.

### Fase 3 — Preguntas de seguridad (KYC)
- **Objetivo:** estado [3].
- **Construir:** validación con 3-4 campos aleatorios del registro; límite de
  intentos.
- **Verificar:** responder mal bloquea el avance; responder bien continúa.

### Fase 4 — Memoria dinámica por cliente
- **Objetivo:** perfil persistido que "aprende".
- **Construir:** leer/escribir `Perfil_Cliente`; inyectarlo al sistema cada turno
  (nombre preferido, vehículos, notas). Reforzar tono humano en `persona.py`.
- **Verificar:** en una segunda conversación el bot recuerda nombre y preferencias.

### Fase 5 — Búsqueda por vehículo (todos mayoristas) + ocultar stock
- **Objetivo:** estado [4].
- **Construir:** TODOS los clientes son mayoristas (sin rama minorista). Si el
  cliente está perdido, la asesoría arranca por **marca → modelo** del vehículo y
  de ahí desprende las partes; puede pedir muchas partes de un vehículo o ir pieza
  por pieza. **Ocultar cantidades:** el producto aparece si hay (>0 vendible), no
  aparece si no hay; nunca se dice "quedan N". Solo al CERRAR, si una cantidad
  pedida no se puede cubrir del todo, se ofrece el máximo que sí se confirma.
- **Archivos:** evolucionar `v5/api/herramientas/catalogo.py` (búsqueda por
  marca/modelo, `disponible` oculto en la respuesta al chat) y `carrito.py`.
- **Verificar:** un mayorista perdido llega por marca+modelo a las partes; el chat
  nunca muestra el número de existencias; un producto agotado no aparece.

### Fase 6 — 2FA por email (gratis)
- **Objetivo:** estado [5]; OTP antes de liberar el pedido.
- **Construir:** generar OTP (6 dígitos, TTL ~5 min, rate-limit, máx intentos);
  enviarlo por **Gmail gratis** (SMTP con app-password o API de Gmail) al correo
  real del cliente; verificar el código en el chat. Pestaña `OTP_2FA`.
  Independiente del canal (llega por email, se ingresa en chat) → sirve en
  Telegram y WhatsApp.
- **Seguridad:** códigos server-side, no reutilizables, expiran; nunca liberar el
  pedido sin verificación.
- **Verificar:** el pedido no se libera hasta ingresar el OTP correcto; un OTP
  vencido/errado no libera.

### Fase 7 — Pagos parciales con Wompi (3 capas de prueba)
- **Objetivo:** estado [6] y [7]. Pasarela decidida: **Wompi** (Nequi + PSE +
  Bancolombia, webhook, sandbox, referencia única por pedido).
- **Construir la lógica UNA vez, con la fuente del monto conmutable por env
  `PAGO`** (misma idea que `LOGISTICA` / `PAGO_AUTOVALIDAR`). La conciliación de
  pagos parciales es idéntica en las 3 capas; solo cambia de dónde sale el monto:
  - **Capa 1 — `PAGO=simulado` (sin dinero, sin banco):** `POST /pagos/simular`
    (protegido con `API_TOKEN`) recibe `{pedido_id, monto, referencia}` y entra
    por el MISMO camino que `procesar_pago(...)`. Tú o el panel de Oscar declaran
    un abono y el sistema reacciona como si el banco lo confirmara. Con esto se
    construye y prueba TODA la máquina de pagos parciales, offline e instantánea.
  - **Capa 2 — `PAGO=wompi` sandbox:** `POST /pagos/webhook` recibe el webhook
    FIRMADO de Wompi (llaves `pub_test_...`), valida la firma, y entra por el
    MISMO camino. Prueba aprobado/rechazado/parcial end-to-end, dinero ficticio.
  - **Capa 3 — producción:** mismas llaves reales. Cambiar de capa = una env var,
    no reescribir nada.
- **Acumulación de pagos parciales:**
  - Referencia única por abono (`PED-2026-00481`, `-A1`, `-A2`).
  - **Idempotencia:** el webhook se puede reintentar; deduplicar por `evento_id`
    para no sumar dos veces.
  - `saldo_pendiente = total_factura − Σ pagos_confirmados`; a 0 → `PAGADO`. Pago
    de más → excedente como saldo a favor. Pago tras vencer → NO se auto-aplica,
    queda en revisión.
- **Liberación y reserva:** libera a logística solo con (PAGADO 100% ∧ 2FA). El
  barrido de reservas (§4.1) libera el stock de pedidos `EXPIRADO`.
- **La foto deja de ser la verdad:** con Wompi la confirma el webhook del banco;
  el panel de Oscar (`v4/api/panel.py`) queda como respaldo manual para casos borde.
- **Verificar (en `PAGO=simulado`):** tres abonos que suman el total liberan el
  pedido; un abono parcial no; un pedido que vence libera su reserva; un webhook
  duplicado no suma dos veces.

### Fase 8 — WhatsApp (Meta Cloud API)
- **Objetivo:** trasladar TODO a WhatsApp respetando §1.
- **Construir:** implementar la rama WhatsApp del flujo 02 en n8n (hoy stub);
  capa de **plantillas** pre-aprobadas (usa el tipo `Mensaje` `plantilla` que ya
  existe); gestión de la **ventana de 24 h**; opt-in (reusa `Consentimientos`);
  UX con botones/listas dentro de los topes. Registrar plantillas en Meta y
  verificación de negocio.
- **Verificar:** todo el flujo [0]→[7] corre en WhatsApp; los proactivos fuera de
  24 h salen como plantilla; el OTP de 2FA sigue llegando por email.

### Fase 9 — Escalado y multi-tenant hardening
- **Objetivo:** vender a múltiples clientes.
- **Construir:** endurecer la resolución por tenant (§2.3), aislar Sheets por
  tenant, plantillas por tenant; documentar onboarding de un cliente nuevo.
- **Verificar:** dar de alta un segundo tenant de prueba sin tocar el de Oscar.

---

## 6. Insumos que faltan del usuario (bloquean fases puntuales)

- **Pasarela:** ✅ resuelto = **Wompi** (ver `INVESTIGACION_PASARELA_PAGOS.md`).
  Falta: crear cuenta de comercio Wompi y obtener **llaves de sandbox
  (`pub_test_...`)** para la Capa 2 de la Fase 7. (La Capa 1 simulada no necesita
  nada externo — se puede construir ya.)
- **Correos Gmail reales** de los clientes semilla → Fase 6 (2FA).
- **Base de precios/referencias** ampliada → Fase 5 (mientras, se usa la actual).
- **Blog/log conversacional del otro bot** (que el usuario mencionó) → afinar tono
  y guiones (`persona.py`), Fases 1-5.
- **Confirmar el orden pago↔2FA** del estado [5].

---

## 7. Fuera de alcance de la v5

- No se toca la v4.
- No se cambia de Google Sheets (multi-tenant = un documento por tenant; estado y
  perfiles en pestañas nuevas).
- No grafo/BD nueva: a esta escala, máquina de estados sobre Sheets basta.
- No 2FA por SMS (cuesta): se usa email gratis.
- No factura electrónica DIAN (sigue siendo soporte comercial en PDF).

---

## 8. Fuentes (límites de WhatsApp, 2026)

- Template fundamentals: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview
- Messaging Limits: https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits
- Pricing 2026: https://blueticks.co/blog/whatsapp-business-api-pricing-2026
- Message limits/tiers 2026: https://www.uptail.ai/blog/how-many-messages-can-you-send-on-whatsapp-business-limits-explained-for-2026
- API 2026 updates (pacing/100K): https://woztell.com/whatsapp-api-2026-updates-pacing-limits-usernames/
