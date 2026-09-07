# Despliegue — guía completa multi-nube

Este documento asume que ya leíste `AGENTS.md` y `README.md`. Aquí está todo
lo necesario para llevar el bot a producción, en cualquiera de los dos
modelos de negocio, y en cualquiera de las nubes donde ya tenga cuenta el
cliente.

---

## A. Los dos modelos de negocio

| | Modelo A — alojamiento centralizado (por defecto) | Modelo B — el cliente aloja |
|---|---|---|
| ¿Quién paga la nube? | Tú (una sola cuenta para todos los clientes) | El cliente, en su propia cuenta |
| ¿Quién hace mantenimiento? | Tú | Tú, pero sobre infraestructura ajena |
| ¿Qué necesitas del cliente? | Solo claves/credenciales (ver checklist abajo) | Claves + acceso a su nube (ver checklist abajo) |
| Precio | El de base | Sube — hay trabajo extra por cliente y menos control operativo |
| Cuándo usarlo | Caso por defecto que ofreces | Si el cliente insiste en tener la infraestructura en su propia cuenta |

**Ambos modelos usan el mismo código y el mismo Dockerfile.** Lo único que
cambia es en qué cuenta de nube corre el contenedor.

### Checklist — qué pedirle al cliente antes de empezar

Independientemente del modelo, necesitas que el cliente te entregue:

1. **Claves de IA**: `GROQ_API_KEY` (obligatoria, gratis en
   https://console.groq.com), `NVIDIA_API_KEY` (opcional, mejora el
   failover).
2. **Cómo maneja el inventario**:
   - ¿Tiene Odoo? ¿Plan gratuito (Odoo Online free) o de pago/on-premise?
     Esto decide qué camino de la sección D usas.
   - Si no tiene Odoo: van a operar con `BACKEND=sheets` cargando stock a
     mano, o `BACKEND=memoria` solo para demo.
3. **Cómo factura**: ¿tiene Siigo, Alegra, Factus u otro servicio con API?
   → `FACTURACION=externo` + `FACTURA_EXTERNA_URL`. Si no → `FACTURACION=pdf`
   (por defecto, gratis, sin validez fiscal DIAN — ver `DECISIONES.md`).
4. **Cómo despacha**: ¿tiene Inventario real y transportadora integrada en
   Odoo de pago? → `LOGISTICA=odoo`. Si no → `LOGISTICA=simulada` (el
   simulador por tiempo transcurrido, bueno para demo y para negocios chicos
   sin logística propia).
5. **Canal**: Telegram (token de BotFather) o WhatsApp (Meta Cloud API,
   ver README sección WhatsApp).
6. **Solo si es Modelo B**: acceso a la nube del cliente con permisos para
   crear servicios de cómputo, programador de tareas (cron/scheduler), y
   facturación (para saber qué se está gastando). Ver la sección C de abajo
   para el detalle de qué credencial exacta pedir según el proveedor.

---

## B. Guía de despliegue por proveedor

El proyecto es un único `Dockerfile` sin base de datos propia (el estado
vive en Google Sheets u Odoo, según `BACKEND`), así que corre igual en
cualquier host de contenedores. Todos los proveedores siguen el mismo
esqueleto:

**Prerrequisitos → Build de la imagen → Deploy → Variables de entorno →
Programar `/logistica/tick` → Verificar con `/health`.**

El código real necesario es siempre el mismo `v4/api/Dockerfile` y las
mismas variables de `api/.env.ejemplo` — lo que cambia es el comando de
cada nube.

### B.1 Google Cloud Run (ya verificado en producción)

```bash
# Prerrequisitos
gcloud auth login
gcloud config set project MI_PROYECTO_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  cloudscheduler.googleapis.com sheets.googleapis.com

# Build
gcloud builds submit --tag gcr.io/MI_PROYECTO_ID/chatbot-odoo v4/api/

# Deploy — si usas Sheets, adjunta la cuenta de servicio que ya tiene
# acceso al Sheet del cliente, así no manejas ninguna llave en texto plano
gcloud run deploy chatbot-odoo \
  --image gcr.io/MI_PROYECTO_ID/chatbot-odoo \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --timeout 3600 \
  --max-instances 1 \
  --service-account CUENTA-SERVICIO@MI_PROYECTO_ID.iam.gserviceaccount.com \
  --env-vars-file env-vars.yaml

```

### `--max-instances 1` — por qué está ahí, y cuándo deja de bastar

Google Sheets no tiene transacciones ni escritura por fila: **cada escritor de
`backends/sheets.py` lee la pestaña entera, cambia una fila y la reescribe
entera**. La exclusión mutua es un `threading.RLock` que vive *dentro del
proceso*. Cloud Run, sin este flag, puede arrancar hasta 100 instancias bajo
tráfico alto — cada una con su propio candado, que para las otras no existe.

Reproducido en pruebas con dos backends sobre una misma hoja (equivale a dos
contenedores escribiendo a la vez):

```
  cliente-A -> PED-000001
  cliente-B -> PED-000001        <- el mismo consecutivo
  pedidos que quedaron en la hoja: 1
      PED-000001  cliente-B
  >>> UN PEDIDO SE PERDIO <<<
```

El pedido de A desaparece de la hoja **con su link de pago ya enviado**. Cuando
A pague, el webhook de Wompi buscará `PED-000001` y encontrará el pedido de B:
se marca como pagado el pedido equivocado. Lo mismo aplica a clientes, carritos
y envíos — cualquier par de escrituras simultáneas desde instancias distintas
pierde una.

**Para la demo actual esto no es un riesgo real**: hace falta que dos
escrituras lleguen en los mismos milisegundos desde instancias *distintas*, y
con el tráfico de una demo (uno o pocos clientes de prueba) Cloud Run ni
siquiera levanta una segunda instancia. `--max-instances 1` queda puesto de
todos modos porque no cuesta nada y cierra la puerta por completo mientras se
está en esta fase.

**Esto se vuelve crítico en el momento de pasar a producción real con tráfico
concurrente de verdad** — típicamente cuando se conecte contra Odoo (lecturas/
escrituras propias) y/o cuando haya varios clientes escribiéndole al bot al
mismo tiempo, no solo pruebas espaciadas. Ahí es cuando Cloud Run empieza a
levantar instancias adicionales bajo carga y la ventana de la carrera deja de
ser teórica. Checklist para ese momento:

- Si el volumen sigue siendo manejable por una sola instancia: mantener
  `--max-instances 1` explícitamente en el deploy (no asumir que "no hace
  falta tocarlo" — hay que decidirlo a propósito cada vez que se revise el
  comando de despliegue).
- Si el tráfico exige escalar a más de una instancia: **no alcanza con subir
  el número** — hay que salir de Sheets como almacén de escritura (Firestore,
  Postgres) antes. Subir `--max-instances` sin ese cambio reabre exactamente
  la pérdida de pedidos de arriba.

Con una sola instancia esto no puede pasar: el candado del proceso serializa
todo. La I/O de Sheets ya estaba serializada de todos modos dentro de una
instancia (`httplib2` no es thread-safe), así que el candado en sí no es un
cambio nuevo de comportamiento — solo cierra la ventana entre instancias.

### Aparte, dentro de UNA sola instancia: `/chat` bloquea el event loop en cada turno

Distinto del punto de arriba (ese era entre instancias; esto es dentro de una
sola). `guardar_cliente` y `tocar_perfil` (llamados en cada turno de `/chat`,
ver `main.py`) hacen la escritura a Sheets de forma **directa y bloqueante**,
no con `asyncio.to_thread(...)` como sí hace `refrescar_cache`. Mientras esa
llamada corre —reescribe la pestaña `Clientes` o `Perfil_Cliente` completa—,
el proceso no puede atender a NINGÚN otro cliente, así que si dos personas le
escriben al bot en la misma ventana de milisegundos, la segunda espera a que
termine la primera antes de recibir respuesta.

**Tampoco es un riesgo en la demo actual**: con uno o pocos clientes de prueba
escribiendo de a uno, nunca se nota — cada turno tarda milisegundos y no hay
nadie más esperando en la cola. Se vuelve perceptible en el mismo momento que
el punto de arriba: tráfico real y concurrente (varios clientes a la vez,
típicamente ya con Odoo conectado). Ahí, antes de escalar:

- Envolver esas dos llamadas en `asyncio.to_thread(...)` (mismo patrón que
  `refrescar_cache`) para que el bloqueo no tumbe la latencia de todo el
  proceso mientras se atiende a un cliente.
- Es un cambio acotado en código, no de infraestructura — se puede hacer
  independiente de la decisión de `--max-instances`.

```bash
# Programar /logistica/tick — OJO: el endpoint real es POST, no GET
gcloud scheduler jobs create http tick-logistica \
  --schedule "* * * * *" \
  --uri "https://TU-URL.run.app/logistica/tick" \
  --http-method POST \
  --headers "x-api-key=TU_API_TOKEN" \
  --location us-central1

# Verificar
curl https://TU-URL.run.app/health
```

`env-vars.yaml` es un archivo (no lo subas a git) con una línea `CLAVE:
"valor"` por variable — necesario porque `IA_ORDEN=groq,nvidia,groq_respaldo`
tiene comas, que rompen el formato `--set-env-vars` de una sola línea.

**Capa gratuita real**: 2M peticiones/mes en Cloud Run, 300 peticiones/min en
Sheets API. Un tick cada minuto (~43,000/mes) no genera costo.

### B.2 Docker en servidor propio (VPS: Hetzner, DigitalOcean Droplet, etc.)

```bash
# Prerrequisitos: servidor con Docker instalado, acceso SSH
ssh usuario@tu-servidor

# Build (en el servidor, o build local + docker save/load si prefieres)
git clone <repo> && cd chatbot_odoo/v4
docker build -t chatbot-odoo -f api/Dockerfile api/

# Deploy — reinicio automático si el servidor se reinicia o el proceso muere
docker run -d \
  --name chatbot-odoo \
  --restart unless-stopped \
  -p 8080:8080 \
  --env-file api/.env \
  chatbot-odoo

# HTTPS — pon un reverse proxy delante (Caddy es el más simple, hace
# HTTPS automático con Let's Encrypt)
# Caddyfile:
#   tu-dominio.com {
#     reverse_proxy localhost:8080
#   }
caddy run

# Programar /logistica/tick con cron del sistema
crontab -e
# agrega:
* * * * * curl -s -X POST http://localhost:8080/logistica/tick -H "x-api-key: TU_API_TOKEN" >/dev/null

# Verificar
curl http://localhost:8080/health
```

**Actualizar el servicio** cuando cambie el código: `docker build` de nuevo,
`docker stop chatbot-odoo && docker rm chatbot-odoo`, y repetir el `docker
run`. Para cero-downtime real hace falta algo como Docker Compose +
`docker compose up -d` con un healthcheck, pero para el tamaño de estos
clientes no suele hacer falta.

### B.3 AWS (App Runner — menos piezas nuevas que ECS Fargate)

```bash
# Prerrequisitos
aws configure   # o un perfil con permisos de ECR + App Runner

# Build y subir a ECR
aws ecr create-repository --repository-name chatbot-odoo
aws ecr get-login-password | docker login --username AWS \
  --password-stdin <cuenta>.dkr.ecr.<region>.amazonaws.com
docker build -t chatbot-odoo -f api/Dockerfile api/
docker tag chatbot-odoo:latest <cuenta>.dkr.ecr.<region>.amazonaws.com/chatbot-odoo:latest
docker push <cuenta>.dkr.ecr.<region>.amazonaws.com/chatbot-odoo:latest

# Deploy con App Runner
aws apprunner create-service \
  --service-name chatbot-odoo \
  --source-configuration '{
    "ImageRepository": {
      "ImageIdentifier": "<cuenta>.dkr.ecr.<region>.amazonaws.com/chatbot-odoo:latest",
      "ImageRepositoryType": "ECR",
      "ImageConfiguration": {"Port": "8080", "RuntimeEnvironmentVariables": {...}}
    }
  }'

# Programar /logistica/tick con EventBridge Scheduler
aws scheduler create-schedule \
  --name tick-logistica \
  --schedule-expression "rate(1 minute)" \
  --target '{"Arn": "arn:aws:scheduler:::aws-sdk:apprunner:...", ...}'
  # más simple en la práctica: un target HTTP directo a la URL del servicio
  # vía EventBridge API Destination, con el header x-api-key configurado ahí

# Verificar
curl https://TU-URL.awsapprunner.com/health
```

Si el cliente ya tiene experiencia con ECS/Fargate en vez de App Runner, el
mismo Dockerfile funciona igual — solo cambia el mecanismo de deploy, no el
código.

### B.4 Azure (Container Apps)

```bash
# Prerrequisitos
az login
az group create --name rg-chatbot-odoo --location eastus

# Build y deploy en un solo paso (Azure Container Registry + build remoto)
az acr create --resource-group rg-chatbot-odoo --name miregistro --sku Basic
az acr build --registry miregistro --image chatbot-odoo:latest api/

az containerapp up \
  --name chatbot-odoo \
  --resource-group rg-chatbot-odoo \
  --image miregistro.azurecr.io/chatbot-odoo:latest \
  --target-port 8080 \
  --ingress external \
  --env-vars GROQ_API_KEY=... BACKEND=sheets ...

# Programar /logistica/tick con un Container Apps Job en cron
az containerapp job create \
  --name tick-logistica \
  --resource-group rg-chatbot-odoo \
  --trigger-type Schedule \
  --cron-expression "* * * * *" \
  --image curlimages/curl \
  --command "curl" --args "-s" "-X" "POST" "https://TU-URL/logistica/tick" "-H" "x-api-key: TU_API_TOKEN"

# Verificar
curl https://TU-URL/health
```

### B.5 DigitalOcean App Platform

```bash
# Prerrequisitos
doctl auth init

# Deploy directo desde el Dockerfile (App Platform detecta v4/api/Dockerfile)
doctl apps create --spec app-spec.yaml
# app-spec.yaml define: dockerfile_path: api/Dockerfile, http_port: 8080,
# envs: la lista de variables de api/.env.ejemplo

# Programar /logistica/tick — App Platform no tiene cron nativo simple para
# pegarle a otro servicio; la forma más directa es un "Scheduled Job"
# component en el mismo app-spec.yaml, tipo job con un curl cada minuto
# (mismo patrón que el cron de B.2)

# Verificar
curl https://TU-URL.ondigitalocean.app/health
```

---

## C. Cómo darle esto a un agente de IA para que despliegue solo

Si vas a usar un agente (Claude Code u otro) para hacer el build+deploy en
vez de teclearlo tú, esto es lo que necesita tener disponible **antes** de
empezar, y las reglas que debe seguir.

### Qué credencial darle, por proveedor

| Proveedor | Cómo se autentica el agente |
|---|---|
| Google Cloud Run | `gcloud auth login` ya hecho en la sesión (o una cuenta de servicio con rol `roles/run.admin` + `roles/cloudbuild.builds.editor` si es headless), y `gcloud config set project` apuntando al proyecto correcto |
| Docker en servidor propio | Acceso SSH con clave (no contraseña) al servidor, con un usuario que pueda ejecutar `docker` |
| AWS | Perfil de `aws configure` (o variables `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`) con permisos de ECR + App Runner/ECS |
| Azure | `az login` ya hecho, con acceso al resource group del cliente |
| DigitalOcean | Token de `doctl auth init` con permisos de escritura en Apps |

### Reglas para el agente (aplica sin importar el proveedor)

1. **Nunca crear o borrar recursos facturables sin confirmación explícita
   del humano en esa sesión** — un `gcloud run deploy`, `aws apprunner
   create-service`, etc. es una acción que cuesta dinero real y no es
   trivialmente reversible. Pide confirmación antes de cada uno, no solo al
   principio.
2. **Nunca rotar ni regenerar claves/tokens existentes** sin que el humano
   lo pida — romper `API_TOKEN` en producción tumba la integración con n8n y
   con Odoo sin aviso.
3. **Corre los 27 tests (`pytest api/tests/ -v`) antes de cualquier build**
   — si fallan, el problema está en el código, no se debe desplegar igual.
4. **Verifica siempre con `/health` y una prueba real después de desplegar**
   (no basta con que el comando de deploy termine sin error — hay que
   probar que el servicio responde).
5. Este mismo documento (`v4/DESPLIEGUE.md`) es la fuente de verdad de los
   comandos — si algo cambió y no está aquí, hay que actualizar el
   documento, no solo ejecutar el comando nuevo y seguir.

### Plantilla para arrancar una sesión de despliegue con un agente nuevo

```
Aquí está el repo del bot (chatbot_odoo/v4). Voy a desplegarlo para un
cliente nuevo en <PROVEEDOR>. Las credenciales del cliente son: <pegar
GROQ_API_KEY, datos de Odoo, etc — nunca las claves de la nube en texto
plano si puedes evitarlo, mejor autentica la sesión de la CLI primero>.

Sigue v4/DESPLIEGUE.md, sección B.<X> para el despliegue y sección D para
la integración con Odoo. Pídeme confirmación explícita antes de crear
cualquier recurso que genere costo. Corre los tests antes del build.
```

---

## D. Conectar Odoo — sincronización de stock

El endpoint `POST /stock/sync` es el punto de entrada real (implementado y
probado en producción). Acepta:

- Un producto suelto: `{"default_code": "...", "name": "...", "qty_available": N, "list_price": N}`
- Una lista de productos: `[{...}, {...}]`
- Un objeto envolvente: `{"productos": [{...}, {...}]}`

Autenticación — **dos formas**, usa la que tu Odoo permita:
- Header `x-api-key: TU_API_TOKEN` (preferido, no aparece en logs de URL)
- Query param `?api_key=TU_API_TOKEN` (existe específicamente porque el
  Webhook nativo de Odoo Online, plan gratuito, no tiene campo de Headers)

**Comportamiento**: hace *upsert* por `default_code` — actualiza los
productos que vienen en el payload y **no borra** los que no vienen. Es
seguro mandar el catálogo completo en cada llamada o solo lo que cambió.

**Requisito previo obligatorio**: el Google Sheet debe tener las 5 pestañas
con estos encabezados exactos (no las crea el backend solo — hay que
crearlas una vez, a mano o por API, antes del primer sync):

| Pestaña | Encabezados |
|---|---|
| `Stock_Real` | `default_code`, `name`, `list_price`, `stock_real` |
| `Clientes` | `telefono`, `chat_id`, `nombre`, `canal`, `direccion`, `creado_en`, `ultimo_contacto` |
| `Carritos` | `telefono`, `default_code`, `name`, `qty`, `precio_unitario`, `actualizado_en` |
| `Pedidos` | `pedido_id`, `telefono`, `cliente`, `canal`, `destino`, `direccion_entrega`, `estado`, `total`, `detalle`, `lineas_json`, `creado_en`, `pago_referencia`, `pago_validado_en`, `factura_numero`, `facturado_en` |
| `Envios` | `pedido_id`, `telefono`, `canal`, `destino`, `estado`, `direccion_destino`, `transportadora`, `numero_guia`, `creado_en`, `eta_at`, `estado_notificado`, `confirmado_en`, `nota` |

(Ojo con el nombre exacto de la columna de stock: es `stock_real`, no
`qty_available` — ese es el campo que manda Odoo en el payload, pero la
columna del Sheet donde se guarda se llama distinto.)

### D.1 Odoo Online, plan gratuito

El plan free bloquea `import requests` en Acciones de Servidor por Python
(por seguridad, para que su nube no se use como plataforma de integraciones
sin pagar el plan correspondiente) y no tiene disparadores instantáneos
tipo Regla de Automatización sobre cambios de campo. La solución que sí
funciona en free:

**1. Requisito previo**: Ajustes → hasta el final de la página → "Activar
modo desarrollador".

**2. Acción de Servidor (el mensajero)**
- Ruta: Ajustes → Técnico → Automatización → Acciones de Servidor
- Modelo: Producto (`product.template`)
- Tipo de acción: **Enviar notificación de Webhook**
- Método HTTP: POST
- URL: `https://TU-URL/stock/sync?api_key=TU_API_TOKEN`
- Campos a enviar: Referencia interna (`default_code`), Nombre (`name`),
  Cantidad real (`qty_available`), Precio de venta (`list_price`)

**3. Acción Planificada (el reloj — hace de disparador cada minuto)**
- Ruta: Ajustes → Técnico → Automatización → Acciones Planificadas
- Modelo: Producto (`product.template`)
- Usuario del planificador: tu usuario administrador
- Intervalo: 1 minuto
- Tipo de ejecución: Ejecutar código Python
  ```python
  # Reemplaza 353 por el ID real de la Acción de Servidor del paso 2
  # (se ve en la URL del navegador al editarla)
  action = env['ir.actions.server'].browse(353)
  products = env['product.template'].search([('active', '=', True)])
  action.with_context(active_ids=products.ids).run()
  ```

**Limitación conocida**: como se manda el catálogo completo de productos
activos cada minuto (no por evento de cambio), un producto que se
**desactive** en Odoo deja de aparecer en el payload — su última cantidad
queda congelada en el Sheet, no se pone en cero automáticamente. Si eso
importa para el negocio del cliente, hay que agregar un paso manual (o de
código) que limpie productos inactivos.

**Costo**: a 1 llamada/minuto no genera cobro en Cloud Run ni en Sheets API
(ver capa gratuita en la sección B.1). Tampoco tiene costo de "ejecuciones"
en Odoo — solo consumiría cuota si el proveedor de nube del bot no tuviera
capa gratuita suficiente.

### D.2 Odoo de pago / on-premise

Con un plan pagado o una instalación propia, el camino es mejor en dos
sentidos:

- **Instantáneo, sin reloj**: se usa una Regla de Automatización real
  (`base.automation`) con disparador "Al actualizar" y campo modificado
  `qty_available` — el bot se entera en cuanto se valida un albarán, no
  hasta 60 segundos después.
- **Headers reales**: la Acción de Servidor tipo Webhook trae pestaña de
  "Cabeceras", así que la clave va como header `x-api-key` en vez de
  query param — no queda expuesta en ningún log de URL.
- **`BACKEND=odoo` directo es viable**: con Odoo de pago hay API externa
  (XML-RPC) habilitada, así que en vez de todo este puente por Sheets, el
  bot puede leer el inventario directo de Odoo (`api/backends/odoo.py`, ya
  escrito, pendiente de probar contra una instancia real — ver
  `AIMemory/ESTADO.md`). Esto elimina el Sheet, el Webhook y la Acción
  Planificada por completo — es el camino recomendado si el cliente tiene
  Odoo de pago.

---

## Checklist final de verificación (cualquier proveedor)

```bash
curl https://TU-URL/health
# {"ok":true,"version":"4.0.0"}

curl -X POST https://TU-URL/chat \
  -H "Content-Type: application/json" \
  -H "x-api-key: TU_API_TOKEN" \
  -d '{"usuario":"573000000000","mensaje":"hola","canal":"telegram"}'

curl -X POST "https://TU-URL/stock/sync?api_key=TU_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"default_code":"TEST-01","name":"Producto de prueba","qty_available":5,"list_price":100}'
# {"ok":true,"actualizados":1}
```

Si los tres responden bien, el servicio está listo para conectar n8n y
Telegram/WhatsApp por encima (ver `README.md`, sección "Flujos n8n").

### `N8N_NOTIFICAR_URL` tiene que apuntar al flujo que entrega PDFs

Es la variable por la que salen los mensajes que la API genera sola: el
comprobante del pedido, el link de pago y la factura. Tiene que terminar en un
flujo capaz de mandar `archivo_b64` como documento. Hay **dos entradas
válidas**:

| Ruta | Flujo | Qué hace |
|---|---|---|
| `/webhook/enviar-mensaje-v5` | `02 — Enviar mensaje` | El switch Telegram/WhatsApp que de verdad entrega el documento. |
| `/webhook/notificar-v5` | `04 — Notificador proactivo` | Reempaqueta el mensaje tal cual (`archivo_b64` incluido) y se lo pasa al flujo 02. Proxy delante del 02, también sirve. |

Producción usa hoy la segunda (`notificar-v5`). Si se usa esa, hay un detalle
que sí hay que revisar en n8n: el nodo `Llamar flujo 02` del flujo 04 lleva la
URL del 02 **escrita a mano**, así que tiene que apuntar al mismo tenant de
n8n donde vive el webhook — si el flujo 04 se importó desde otro tenant, esa
URL queda apuntando al viejo y los PDFs se pierden en ese salto.

Apuntada a cualquier otro flujo, los mensajes de texto pueden salir y los PDFs
no — el cliente recibe "ya le envié el comprobante" y nunca le llega nada.

Verificación rápida tras desplegar:

```bash
gcloud run services describe TU-SERVICIO --region TU-REGION \
  --format='value(spec.template.spec.containers[0].env)' | tr ',' '\n' | grep N8N_NOTIFICAR
```

Un fallo de entrega ya no pasa en silencio: la API compara cuántos mensajes
aceptó n8n contra cuántos mandó y, si no cuadran, deja un `ESCALAMIENTO_HUMANO`
con motivo `entrega_fallida_n8n` y un `log.error` con cuántos eran documentos.
Si ese evento aparece en `/analitica/*`, la causa casi siempre es esta variable.
