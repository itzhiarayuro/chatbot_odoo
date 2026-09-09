# Pendientes

Lo que falta por resolver, para que cualquier sesión nueva lo sepa sin tener
que releer todo el código. Última actualización: 2026-09-09, sesión que
corrigió el timeout de IA y construyó el Vigilante (ver `DECISIONES.md` y
`docs/adr/0003-vigilante-deteccion-y-alerta-automatica.md`).

Juan viene de esa sesión con la intención de **reestructurar el bot** por
varios fallos acumulados — este archivo es el punto de partida para esa
reestructuración, no una lista cerrada. Añade lo que encuentres.

## Sin resolver

### 1. El Vigilante nunca disparó una alerta real de punta a punta

Se probó por partes: el token del bot de Telegram (`@Alertaodoo_bot`) se
verificó con un mensaje manual, y `/vigilante/tick` se verificó corriendo
cada minuto y escribiendo en Firestore. Pero ningún incidente real ocurrió
en esa ventana para ver el circuito completo (detectar → guardar →
alertar) accionarse solo, sin intervención manual.

**Cómo verificarlo:** provocar un incidente controlado — por ejemplo,
apuntar `N8N_NOTIFICAR_URL` a una URL inválida un minuto, cerrar un pedido
desde el chat, restaurar la variable, y confirmar que llega la alerta a
Telegram sin que nadie la dispare a mano.

### 2. `tick-logistica` en Cloud Scheduler apunta al servicio v4 viejo

El único job de Cloud Scheduler que existía antes de esta sesión
(`tick-logistica`, `us-central1`) apunta a
`https://chatbot-odoo-825578762516...` (el servicio `chatbot-odoo`, v4),
**no** a `chatbot-odoo-v5`. Es decir: **v5 no tiene logística ni reservas
corriendo por tick en absoluto** — solo el Vigilante (`tick-vigilante-v5`,
creado en esta sesión) está programado contra el servicio correcto.

**Impacto real:** `POST /logistica/tick` y `POST /reservas/tick` existen en
`api/main.py` y tienen tests, pero nada los llama en producción para v5.
Los envíos no avanzan solos, y las reservas vencidas no se liberan solas.

**Cómo verificarlo:**
```bash
gcloud scheduler jobs list --location=us-central1
gcloud scheduler jobs describe tick-logistica --location=us-central1 --format="value(httpTarget.uri)"
```
**Fix:** crear `tick-logistica-v5` y `tick-reservas-v5` apuntando a
`https://chatbot-odoo-v5-825578762516.us-central1.run.app/logistica/tick`
y `/reservas/tick`, mismo patrón que `tick-vigilante-v5`.

### 3. `desplegar.sh --verificar` tiene un bug de parseo con gcloud nuevo

La verificación de `N8N_NOTIFICAR_URL` al final del script da un falso
rojo ("URL desconocida") con la versión de `gcloud` instalada en esta
sesión (583.0.0), porque `--format='value(...)'` devuelve una estructura
distinta (parece JSON/dict) a la que el script espera parsear con
`tr`/`grep`. Se verificó a mano con `gcloud run services describe --format
json(...)` que la variable SÍ está bien configurada — es cosmético, no
bloquea el despliegue.

**Fix:** cambiar el parseo de esa sección a `--format=json` + `python3 -c
"import json..."`, como se hizo a mano en esta sesión.

### 4. `CONTEXT.md` no existe

`CLAUDE.md` lo referencia como la fuente única de contexto de dominio
("Single-context: `CONTEXT.md` + `docs/adr/` at v5/ root"), pero el
archivo nunca se creó. Es un hueco de antes de esta sesión — construirlo
es trabajo de modelado de dominio (terminología, entidades, invariantes),
no algo que se resuelva en una línea. Si la reestructuración que viene
toca el dominio (estados, entidades, flujo), este es el momento de
escribirlo.

## Descartado a propósito (no es un pendiente)

- **Capa 3 del Vigilante** (un LLM que reconstruye el incidente, escribe
  un fix y una rama lista para aprobar). Se decidió NO construirla — ver
  el porqué completo en `docs/adr/0003-vigilante-deteccion-y-alerta-automatica.md`.
  Si en la reestructuración se reconsidera, empezar por ese ADR, no desde
  cero.
- **Calibrar los umbrales del Vigilante contra una semana de tráfico
  real** antes de activar `VIGILANTE_MODO=auto`. Juan pidió saltárselo
  para la demo (volumen bajo, la única acción automática es avisar a un
  humano). Vale la pena calibrar en cuanto haya tráfico real sostenido —
  hoy los umbrales (`api/vigilante/reglas.py`) son juicio, no datos.

## Contexto rápido para la reestructuración

Si vas a tocar arquitectura, esto ya se investigó a fondo en sesiones
recientes — no lo vuelvas a descubrir desde cero:

- **Dos almacenes separados:** estado de negocio (`BACKEND=sheets`, con
  candado y `--max-instances 1` obligatorio) y eventos/trazabilidad
  (`EVENTOS=firestore`, ya activo en producción desde esta sesión). Ver
  `docs/adr/` y `DECISIONES.md` para el porqué de cada uno.
- **El repo es un monorepo con ramas por versión**, no carpetas separadas
  en la rama principal: `v5/` solo vive en la rama `v5` (ahora rama por
  defecto del repo en GitHub). `v4/` sigue vivo y compartido en Telegram —
  no se toca.
- **Todo lo que se despliega sale del filesystem, no de git HEAD**
  (`gcloud builds submit` empaqueta el directorio tal cual está en disco).
  Puede haber trabajo desplegado y no commiteado — **antes de cualquier
  redeploy, correr `git status` y comparar contra lo que ya está en
  producción**, para no perder cambios en un redeploy desde una rama
  distinta o un checkout limpio.
