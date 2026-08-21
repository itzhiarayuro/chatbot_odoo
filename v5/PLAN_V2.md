# PLAN_V2.md — Bot Dispartes v2.0.0

> **Cómo usar este archivo:** guárdalo en la raíz del proyecto. Abre Claude Code
> en la terminal y escribe exactamente:
>
> ```
> Lee @PLAN_V2.md completo. Ejecuta FASE 0. Detente al final de cada fase y
> espera mi aprobación explícita antes de pasar a la siguiente.
> ```
>
> No pegues el contenido en el chat. La referencia `@PLAN_V2.md` lo adjunta
> sin gastar un turno extra de lectura.

---

## REGLA CERO — INVIOLABLE

La versión **v1.0.0** está en producción y funciona. Es **solo lectura**.

Nunca edites, muevas, borres ni ejecutes escritura sobre ningún archivo del
árbol de trabajo original. Todo el trabajo de v2 ocurre en un worktree físicamente
separado.

Si en algún momento crees que necesitas "solo un ajuste rápido" en v1 para que
v2 funcione: **DETENTE y pregunta**. No hay excepción a esta regla, ni siquiera
si el cambio parece trivial o reversible.

---

## CONTEXTO DEL NEGOCIO

**Cliente:** Dispartes SAS — distribuidor mayorista de autopartes, baterías,
llantas y lubricantes en Colombia.

**v1.0.0 actual (funcional, en producción):**
- FastAPI (Python) + Google Sheets como base de datos
- n8n como orquestador de mensajería (canal: Telegram)
- Cloud Run (serverless)
- Catálogo, carrito, cierre de venta, PDF de factura, aprobación manual de pago
  vía panel HTML, simulación de logística

**Limitaciones conocidas de v1 (documentadas, no especular más allá de esto):**
- Google Sheets revienta cuota con ráfagas de webhooks de sincronización de stock
- No hay historial conversacional persistente por cliente
- No hay control de crédito ni de cartera
- No hay autenticación de segundo factor
- Sin manejo transaccional real de concurrencia (varios pagos simultáneos)
- Un solo canal (Telegram); WhatsApp pendiente

---

## QUÉ ES v2.0.0 — VISIÓN COMPLETA

El bot deja de ser un catálogo con carrito y se convierte en un **sistema de
venta B2B con control de riesgo**: sabe quién es el cliente, si tiene crédito,
si debe plata, verifica su identidad antes de liberar mercancía, y no despacha
nada que no esté pagado al 100%.

### Los 9 módulos nuevos

**M1 — Onboarding y tratamiento de datos**
Todo chat abre con la política de protección de datos (Ley 1581 de 2012).
Si el cliente no acepta: mensaje de cierre cortés + link a la tienda web, fin
de la conversación. Si acepta: se registra el consentimiento con timestamp y
versión de política, de forma inmutable.
Inmediatamente después, aviso antifraude fijo: la empresa solo recibe pagos en
cuentas oficiales asociadas al NIT, nunca a cuentas personales, y solo se
contacta desde el número oficial.

**M2 — Identificación y perfil de cliente**
Se pregunta el NIT (sin dígito de verificación) y se consulta contra la base de
clientes.
- **Cliente existe** → se carga su perfil: nombre, tipo de pago (crédito o
  contado), estado de cartera, dirección de despacho, historial.
- **Cliente no existe** → flujo de creación de cliente nuevo, con autorización
  de tratamiento de datos y captura de dirección de despacho.

**M3 — Control de crédito y cartera**
Cada cliente tiene un estado: `contado`, `credito_activo`, o `bloqueado`.
- `contado`: paga antes del despacho, siempre.
- `credito_activo`: puede pedir contra su cupo disponible.
- `bloqueado`: tiene deuda vencida. **No puede generar pedidos nuevos.** El bot
  no negocia ni desbloquea: entrega el contacto del analista de cartera y cierra
  el flujo de compra.

El desbloqueo solo ocurre cuando el saldo llega a cero, y lo refleja la base de
datos — nunca el bot por su cuenta.

**M4 — Búsqueda de catálogo por vehículo**
Dos modos de búsqueda, ambos disponibles:
- **Por vehículo**: el cliente selecciona marca (Chevrolet/Isuzu/Suzuki,
  Renault, Mazda/Ford, Volkswagen, Hyundai/KIA/Nissan/Toyota, o baterías) y
  luego pide varias partes de ese mismo vehículo en una sola sesión. Este es el
  patrón típico del mayorista.
- **Por referencia suelta**: pieza por pieza, sin contexto de vehículo.

Opcionalmente el cliente puede dar el número VIN o foto de la matrícula para
que el sistema acote la búsqueda. (Ver DECISIÓN PENDIENTE #3.)

**M5 — Doble factor de autenticación (2FA)**
Antes de confirmar cualquier pedido, el sistema envía un código de un solo uso
al correo registrado del cliente.
- El pedido no se confirma sin código válido.
- Código de 6 dígitos, vigencia de 10 minutos, máximo 3 intentos, un solo uso.
- Después de 3 intentos fallidos, el flujo se bloquea y requiere reiniciar.

**Orden estricto del flujo de cierre:**
```
carrito → 2FA verificado → pago registrado al 100% → liberación a logística
```
Ninguna etapa se salta. Ninguna se ejecuta fuera de orden.

**M6 — Pagos y pagos parciales**
El corazón del módulo: **un pedido no se libera hasta que la suma de los pagos
registrados iguala o supera el total de la factura.**

El cliente puede pagar en varios abonos. El sistema mantiene un libro de pagos
por pedido:
- Cada abono se registra como una fila con monto, fecha, referencia y estado.
- El pedido tiene un saldo pendiente que se recalcula con cada abono.
- Mientras el saldo sea mayor a cero, el pedido queda en estado
  `esperando_pago` y **no pasa a logística**.
- El bot informa al cliente cuánto lleva abonado y cuánto le falta, con cada
  abono recibido.

**Arquitectura de pago primaria: Wompi** (la pasarela de Bancolombia). Soporta
Nequi, PSE y transferencia Bancolombia, y expone **webhooks de confirmación
automática**. Esto es muy superior a validar capturas de pantalla: las capturas
son falsificables y el OCR es frágil.

**Fallback (solo si Wompi no se aprueba a tiempo):** el cliente envía imagen del
comprobante, el sistema la almacena y la deja en cola para aprobación manual del
vendedor en el panel. La imagen **nunca** se aprueba automáticamente por OCR.

**M7 — Memoria conversacional persistente**
Cada cliente tiene su historial guardado y consultable: qué compró, cuándo, qué
preguntó, cómo se llama, qué vehículos maneja.
El bot usa esto para sonar humano y con contexto — saludar por el nombre,
recordar el vehículo de la vez pasada, sugerir reposición.
No es un grafo. Es una tabla de conversaciones con índice por cliente. Un grafo
añade complejidad que este caso de uso no necesita.

**M8 — Arquitectura multicanal (Telegram → WhatsApp)**
Toda la lógica de negocio vive en el backend, **cero lógica en el canal**.
El canal es un adaptador delgado e intercambiable. Cambiar de Telegram a
WhatsApp debe ser configuración, no reescritura.

Contrato del adaptador (idéntico para todo canal):
```
recibir_mensaje(canal, id_usuario, texto, adjuntos) → evento normalizado
enviar_mensaje(canal, id_usuario, texto, adjuntos) → confirmación
```

**M9 — Concurrencia y consistencia**
Varios mayoristas comprando y pagando al mismo tiempo no pueden pisarse.
- Descuento de stock bajo transacción con bloqueo de fila.
- Registro de abonos idempotente: si llega el mismo webhook dos veces, se
  registra una sola vez (clave única por referencia de transacción).
- Dos pagos del mismo monto, de clientes distintos, jamás se confunden: la
  identidad del pago es `cliente + pedido + referencia`, nunca el monto.

---

## DECISIÓN DE ARQUITECTURA: BASE DE DATOS

**Google Sheets no soporta v2.** Sin transacciones, sin bloqueos de fila, sin
integridad referencial, y con cuotas que ya reventaron dos veces en v1.
Un sistema que maneja cartera, crédito y pagos parciales necesita una base de
datos real.

**Objetivo: PostgreSQL vía Supabase** (plan gratuito suficiente para el piloto).
Da transacciones ACID, bloqueos de fila, claves foráneas, y ya está disponible
en el entorno de trabajo.

Sheets se mantiene únicamente como **capa de consulta para el equipo comercial**
(vista de solo lectura, sincronizada una vez al día). Nunca como fuente de verdad.

---

## DECISIONES PENDIENTES — PREGUNTAR ANTES DE IMPLEMENTAR

Estas cuatro cosas no están resueltas. Cuando el plan llegue a la fase que las
necesita, **pregunta y espera respuesta**. No asumas.

1. **Wompi**: ¿ya hay cuenta de comercio aprobada, o hay que arrancar con el
   fallback de aprobación manual? Esto define todo el módulo M6.
2. **WhatsApp**: ¿WhatsApp Business API oficial de Meta (tiene costo por
   conversación y requiere verificación de empresa) o se queda en Telegram para
   el piloto? Nota: Evolution API fue descartada por riesgo de términos de
   servicio de Meta.
3. **VIN / foto de matrícula**: ¿existe una base que mapee VIN a referencias de
   repuesto? Si no existe, esta función queda fuera de v2 — sin esa base, pedir
   el VIN solo genera fricción sin entregar valor.
4. **Base de precios y referencias**: el cliente dijo que la enviaría y aún no
   llega. Diseñar el esquema con lo que hay, dejando el import preparado.

---

## FASES DE EJECUCIÓN

Cada fase termina con una parada obligatoria. No avances sin aprobación.

---

### FASE 0 — Aislamiento (no toca una línea de código)

1. Verifica que el repositorio esté limpio: `git status`
2. Confirma que existe el tag `v1.0.0`. Si no existe, **detente y avísame** —
   no lo crees tú.
3. Crea el worktree aislado:
   ```
   git worktree add -b feature/v2 ../dispartes-bot-v2 v1.0.0
   ```
4. Reporta la ruta absoluta del worktree nuevo.
5. Crea `.claude/settings.json` dentro del worktree con un hook `PreToolUse`
   que bloquee toda escritura (Write, Edit, y Bash con `rm`/`mv`/`cp`/`>`)
   cuya ruta destino quede fuera del worktree v2.
6. **Prueba el hook**: intenta deliberadamente escribir un archivo en la ruta
   de v1 y confirma que el hook lo rechaza con mensaje claro.

**PARADA.** Reporta ruta del worktree y resultado de la prueba del hook.

---

### FASE 1 — Auditoría de v1 (solo lectura)

Lee el código de v1 sin modificarlo y entrega un inventario breve:
- Endpoints que expone FastAPI y qué hace cada uno
- Estructura actual de datos en Sheets (tablas, columnas, relaciones implícitas)
- Cómo se dispara el webhook hacia n8n y de ahí a Telegram
- Dónde se genera el PDF de factura
- Qué lógica de negocio está viviendo dentro de n8n en vez de en el backend
  (esto es deuda técnica crítica: en v2 toda la lógica va al backend)

Usa un subagente para la lectura exhaustiva del código — que devuelva solo el
resumen, no los archivos completos, para no inflar el contexto principal.

**PARADA.** Entrega el inventario y espera aprobación.

---

### FASE 2 — Modelo de datos

Diseña el esquema PostgreSQL completo. Como mínimo:

- `clientes` — nit, razón social, nombre contacto, celular, email, dirección de
  despacho, tipo de pago, estado de cartera, cupo de crédito, saldo pendiente
- `consentimientos` — cliente, versión de política, timestamp, hash (inmutable)
- `preguntas_seguridad` — cliente, pregunta, respuesta hasheada
- `productos` — referencia, descripción, marca de vehículo, precio, stock
- `pedidos` — cliente, estado, total, saldo pendiente, timestamps
- `pedido_lineas` — pedido, producto, cantidad, precio unitario
- `pagos` — pedido, monto, referencia, método, estado, timestamp
  (clave única sobre referencia → idempotencia)
- `conversaciones` — cliente, canal, rol, mensaje, timestamp
- `codigos_2fa` — cliente, código hasheado, expiración, intentos, usado

Entrega el DDL completo y el diagrama de relaciones antes de crear nada.

**Datos de prueba requeridos:** 5 clientes ficticios que cubran todos los casos:
uno de contado, uno con crédito activo y cupo disponible, uno con crédito y cupo
agotado, uno **bloqueado por cartera vencida**, y uno inexistente (para probar
el alta de cliente nuevo). Cada uno con 3-4 preguntas de seguridad.

**PARADA.** Espera aprobación del esquema.

---

### FASE 3 — Núcleo de backend

Implementa, en este orden, con tests desde el primer módulo:

1. Capa de acceso a datos + migraciones
2. Adaptador de canal (interfaz abstracta + implementación Telegram)
3. Máquina de estados de la conversación
4. M1 onboarding + consentimiento
5. M2 identificación de cliente + alta de cliente nuevo
6. M3 control de crédito y cartera

Regla: cada módulo entrega con sus tests. No se acumula deuda de testing.

**PARADA.**

---

### FASE 4 — Venta y pagos

7. M4 búsqueda de catálogo (por vehículo y por referencia)
8. Carrito con validación de stock en tiempo real
9. M5 doble factor por correo
10. M6 pagos y libro de abonos parciales
11. M9 concurrencia: transacciones, bloqueos de fila, idempotencia

**Prueba de concurrencia obligatoria:** tres pagos simultáneos del mismo monto,
de tres clientes distintos, deben registrarse como tres pagos independientes,
cada uno contra su pedido correcto. Escribe el test que lo demuestre.

**PARADA.**

---

### FASE 5 — Cierre y logística

12. Generación de factura PDF
13. Liberación a logística (solo con 2FA verificado y saldo en cero)
14. Seguimiento de despacho
15. M7 memoria conversacional persistente

**PARADA.**

---

### FASE 6 — Multicanal y despliegue

16. Adaptador WhatsApp (según DECISIÓN PENDIENTE #2)
17. Plan de despliegue y **plan de rollback a v1 sin downtime**
18. Documentación operativa

---

## REGLAS DE TRABAJO PARA TODA LA SESIÓN

- **Sé conciso.** Código, diffs, listas cortas. Sin introducciones ni resúmenes
  largos.
- **Diseño antes de código** en cada fase. Propón, espera aprobación, implementa.
- **Tests junto al código**, nunca después.
- **No inventes dependencias** sin justificar por qué la actual no alcanza.
- **No inventes datos del negocio.** Si falta un dato (precio, referencia, regla
  de cartera), pregunta. No rellenes con supuestos.
- Ejecuta pruebas con salida reducida (`pytest -q`) para no inundar el contexto.
- Antes de cada commit: linter y tests en verde. Si algo falla, no commitees.
- Si una rama de trabajo sale mal, usa `/rewind` en vez de acumular correcciones
  sobre el error.

---

## CRITERIO DE ÉXITO DE v2.0.0

El sistema está listo cuando estas cinco afirmaciones son verdaderas y hay un
test que lo demuestra:

1. Un cliente bloqueado por cartera **no puede** generar un pedido.
2. Un pedido **no se libera** a logística sin 2FA verificado.
3. Un pedido con saldo pendiente **no se libera**, sin importar cuántos abonos
   parciales tenga.
4. Tres pagos simultáneos del mismo monto, de clientes distintos, se registran
   correctamente sin confusión.
5. Cambiar de Telegram a WhatsApp **no requiere tocar** ningún archivo de lógica
   de negocio.
