# ADR-0003: El Vigilante — detección y alerta automática, sin remediar estado crítico

- **Estado:** Aceptado. Implementado y desplegado.
- **Fecha:** 2026-09-07
- **Decide:** el negocio (Juan Vegas), para la demo con Dispartes.

## Contexto

Nadie se enteraba cuando el bot se colgaba hasta que un cliente lo
reportaba. El caso más reciente: un cliente preguntó por una balata, el
bot ofreció una sustitución, el cliente confirmó con "Sí" — y no llegó
nada. La causa real (`docs/diagnosticos/2026-09-07-presupuesto-ia-n8n.md`):
el nodo HTTP de n8n que llama `/chat` espera máximo 60 s, y la rotación de
proveedores de IA no tenía techo de tiempo total — con varios proveedores
lentos en cadena, el backend eventualmente respondía, pero n8n ya se había
rendido.

Ese bug puntual se corrigió con `Config.ia_presupuesto_total_s` (ver
DECISIONES.md). Pero el problema de fondo seguía: **no hay forma de saber,
desde el estado persistido, si una conversación se quedó sin respuesta**, y
con `EVENTOS=memoria` (el default hasta este cambio) ni siquiera hay rastro
entre reinicios de Cloud Run.

Se propuso originalmente un supervisor de tres capas: detección,
remediación automática y un diagnosticador que reconstruye el incidente y
escribe un parche. Esta ADR documenta qué de eso se construyó y qué no, y
por qué.

## Decisión

### Capa 1 — detección, sobre eventos que ya existen

`api/vigilante/deteccion.py`, funciones puras (eventos + salud de
proveedores → incidentes, sin red ni reloj propio). No inventa
observabilidad nueva: reusa `TipoEvento.MENSAJE_RECIBIDO` /
`RESPUESTA_ENVIADA` / `ESCALAMIENTO_HUMANO`, que `main.py` ya emite.

Prerrequisito que se resolvió el mismo día: `EVENTOS=firestore` +
`GOOGLE_CLOUD_PROJECT`. No había una base Firestore `(default)` en el
proyecto GCP (compartido con otras apps del cliente), y la cuenta de
servicio del bot no tenía ningún rol IAM — se creó la base y se le dio
`roles/datastore.user`, acotado.

### Capa 2 — remediación automática, pero SOLO alertar

`api/vigilante/remediacion.py`. Una única acción en la whitelist: alertar
de inmediato, en la primera detección de un incidente de severidad alta.
**Deliberadamente no incluye** reenviar mensajes, PDFs, ni re-disparar
webhooks: el evento que dispara la detección solo guarda texto recortado
(`TOPE_TEXTO=500` en `eventos/registro.py`), no el `Mensaje` completo.
Reenviar con datos incompletos es peor que no reenviar — el cliente puede
terminar con dos versiones distintas de una misma respuesta.

`CircuitoRemediacion`: tope de alertas por hora, y al abrirse **no se
cierra solo** — reabrirlo es una decisión humana.

### Capa 3 — descartada, no solo pospuesta

El diseño original proponía que un agente reconstruyera el incidente,
escribiera un fix, un test que lo reproduce, y dejara la rama lista para
aprobar. Esto NO se construyó, y no es una tarea pendiente: es la misma
lección que ya vive en `DECISIONES.md` sobre la rotación de proveedores y
en el resto del código (los guardarraíles de texto en `main.py`, el cierre
determinista de ADR-0002) — **un LLM no es confiable para juzgar estado
crítico**, y un LLM que se autodiagnostica y se autoparchea en producción,
sin revisión humana, es ese mismo riesgo con permiso de escritura además.
El expediente de diagnóstico (reconstruir la conversación + eventos +
payloads para pegárselo a un humano) queda como la extensión más barata y
seria si hace falta, pero no está construido.

### Aviso por un canal que no depende de lo que puede estar fallando

Bot de Telegram dedicado (`@Alertaodoo_bot`, `VIGILANTE_ALERTA_TELEGRAM_*`),
llamado directo a la API de Telegram — **no** a través de
`N8N_NOTIFICAR_URL`. Si n8n es justo lo que está fallando (la regla
`entrega_fallida_n8n`), avisar por el mismo camino roto no avisa nada. Cae
al `Notificador`/`VENDEDOR_DESTINO` de siempre si el bot dedicado no está
configurado.

### Se activó `auto` sin la semana de calibración

El diseño original de la Fase 1 recomendaba una semana en modo `observa`
(solo detectar, sin actuar) para calibrar umbrales contra tráfico real
antes de dejar que algo actúe solo. Para la demo, Juan decidió activar
`VIGILANTE_MODO=auto` de inmediato — el volumen de una demo es bajo y la
única acción automática es "avisarle a un humano", no tocar dinero ni
estado de negocio, así que el riesgo de un falso positivo es que alguien
reciba una alerta de más, no que se dañe algo.

## Consecuencias

- Cloud Scheduler no baja de 1 minuto de granularidad: una alerta de Capa 2
  llega en 60-90 s, no en 30 s. El bug real de este incidente (timeout de
  IA) se resuelve mucho más rápido que eso porque se autocorrige DENTRO del
  mismo request, sin depender de ningún tick.
- El Vigilante puede avisar que algo pasó; no puede decir por qué ni
  arreglarlo. Sigue haciendo falta que alguien mire el incidente en
  `GET /vigilante/incidentes` y decida.
- `VIGILANTE_MAX_ALERTAS_HORA` (default 5) es el único freno contra una
  cascada de alertas — no fue calibrado contra tráfico real, solo contra
  el juicio de que 5/hora es razonable para el volumen de una demo.

## Alternativas descartadas

- **Reenviar automáticamente el mensaje/PDF perdido.** Requeriría guardar
  el `Mensaje` completo en cada evento, no solo texto recortado — cambio de
  mayor alcance que se pospuso a propósito para no mezclar "guardar más
  PII de la necesaria" con "avisar rápido".
- **Que el tick corriera cada 15-30 s con un loop de fondo en el proceso.**
  Competiría con el request del cliente en una instancia única de 512Mi
  (`--max-instances 1`, obligatorio mientras el backend sea Sheets) y no
  sobrevive al reciclado de Cloud Run. Un tick vía Cloud Scheduler es el
  mismo patrón ya probado de `/logistica/tick` y `/reservas/tick`.
- **Un servicio Cloud Run aparte para el Vigilante.** Más aislamiento, pero
  costo y despliegue extra que no se justificaba para arrancar; si el
  volumen crece, es el siguiente paso natural.
