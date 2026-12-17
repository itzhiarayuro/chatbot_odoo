# Sesión de alineación — 2026-08-24 (para continuar)

Grilling (`/grill-with-docs`) sobre: estado actual de v5, bugs reales a resolver, próximos pasos.
Sesión en curso — **retomar en la Ronda 2 (Q4-Q7), aún sin responder.**

## Chequeo de salud previo (hecho, servicio estable)

- Revisión activa en Cloud Run: `chatbot-odoo-v5-00028-q2n` — más reciente que la última
  documentada en `../PLAN_V5.md` (`-00021`), ese doc de ESTADO ACTUAL está desactualizado.
- `/health` → 200 OK. `/admin/inventario` → 200 OK, **15.712 productos** reales cargados
  (`SHEETS_INVENTARIO_DOCUMENTO_ID` ya apunta al Sheet nuevo
  `<ID_SHEET_INVENTARIO_NUEVO>` y ya tiene data —
  el plan decía que estaba vacío, quedó resuelto en algún commit posterior sin documentar).
  `/admin/fichas` → 200 OK, 20 clientes demo.
- Wompi confirmado por el usuario: **sandbox**, no producción.
- Fase 8 (WhatsApp real) y Fase 9 (multi-tenant): **no ahora** — el usuario quiere
  primero resolver los bugs de abajo, no seguir el plan documentado tal cual.

## Decisión de alcance (Q1-Q3, respondidas)

- **Q1**: los bugs son reales, ya vistos/preocupantes (no hay issues abiertos en GitHub
  todavía — no se han documentado en el tracker).
- **Q2**: decidir el destino de la sesión (¿queda solo en alineación? ¿se desvía a
  `/diagnosing-bugs`? ¿termina en `/to-spec`+`/to-tickets`?) **al final**, en orden.
- **Q3**: próximos pasos = resolver estos bugs, no continuar Fase 8/9 del plan por ahora.

## Bug 1 — Sustitución por marca propia al no haber stock

**Síntoma que reporta el usuario:** cuando el cliente ya dio marca/modelo/año del vehículo
y el producto exacto no tiene stock, el bot debe ofrecer el equivalente de **marca propia
(GTI)** dentro del mismo tipo de producto/vehículo — nunca sugerir algo de un vehículo
distinto al que el cliente ya especificó (ejemplo real que dio: pide una batería para
Aveo/Emotion/Five/Optra, y el bot no debe salirse a ofrecer algo de "un Chevrolet" genérico
u otro modelo no relacionado).

**Hallazgos de código (ya verificados, no repetir la investigación):**

1. `api/herramientas/catalogo.py` — `EntradaConsultarStock.marca` **no es la marca del
   vehículo**, es una etiqueta interna del producto (fix del commit `d01792ca`). No existe
   ningún parámetro de la herramienta para filtrar por marca de vehículo — solo `modelo`,
   `categoria`, `anio`.
2. **Inconsistencia real encontrada**: `api/ia/persona.py:123` (`BUSQUEDA_VEHICULO`)
   todavía le instruye al modelo "pregúntale primero MARCA y MODELO del vehículo... ej.
   'Nissan Versa'" — pero la herramienta no tiene forma de usar eso. El prompt quedó
   desalineado con el fix de `marca`.
3. En el inventario real (`/admin/inventario?q=...`), el campo `marca` es un **código
   numérico crudo** (`"5"`, `"20"`, `"29"`, `"139"`...) sin diccionario en el código que lo
   traduzca a nombre — viene tal cual del export de Odoo.
4. "GTI" aparece en el catálogo en **dos sentidos no relacionados**:
   - Como **prefijo de referencia** (`GTI04-068+`, `GTI02-008+`...) en decenas de ejes
     homocinéticos para modelos muy distintos (Captiva, D-Max, Clio, Duster, Accent...) —
     esto parece ser la "marca propia" real que menciona el usuario.
   - Como parte del **nombre** de un producto no relacionado con marca — ej.
     `"BATERIA AVEO EMOTION/GTI/FIVE/OPTRA 34I-1000"`, donde "GTI" es una variante/versión
     compatible del Chevrolet Aveo, no una marca.
5. `buscar()` en `catalogo.py` hoy hace fallback a "lo más parecido" (top-3 por score de
   texto) **dentro del catálogo ya filtrado por vehículo** cuando no hay match exacto — pero
   si el modelo del cliente no vino bien poblado en la llamada de la herramienta (por el
   punto 2), ese filtro no aplica y el fallback puede salirse del vehículo correcto.

**Preguntas abiertas (Ronda 2, sin responder):**

- **Q4** — ¿"GTI" es siempre la línea de marca propia (por prefijo de referencia), y su
  aparición dentro del nombre de la batería es coincidencia de texto a ignorar? Recomendado:
  sí, definir la sustitución por **prefijo de `default_code` = "GTI"**, nunca por texto
  libre en el nombre.
- **Q5** — ¿El usuario tiene acceso a la tabla real de marcas de Odoo (`product.brand` o
  similar) para resolver los códigos numéricos a nombres? Si no, seguimos sin depender de
  ella (solo por prefijo de referencia, Q4).
- **Q6** — Secuencia exacta de sustitución cuando no hay stock del producto exacto:
  1. Buscar el mismo producto en línea GTI, restringido al mismo modelo/categoría.
  2. Si tampoco hay GTI de ese modelo → ¿"no hay existencias" o derivar a asesor humano?
  3. ¿Apagar del todo el fallback "más parecido de otro modelo" cuando el cliente ya dio su
     vehículo? (Recomendado: sí — es justo el comportamiento que el usuario no quiere).

## Bug 2 — Amplitud del "sí acepto" en Habeas Data

**Preocupación del usuario:** el bot va a Presidencia (cliente de alto perfil) — debe
reconocer variantes coloquiales de aceptación ("yes", "ok", "si", "sisas", "acepto"...) sin
margen de error, sabiendo que en WhatsApp normalmente se resuelve con botón pero aquí no
puede fallar.

**Hallazgo de código (ya verificado, no repetir):**

- `api/flujo.py::interpretar_consentimiento` ya usa un set fijo de palabras exactas
  (`acepto, si, sí, ok, okay, de acuerdo, autorizo, aceptar, claro, dale, listo, yes...`).
- Dato clave: cuando **no reconoce** la respuesta, el gate (`gate_consentimiento`) **nunca
  acepta por error** — vuelve a mostrar `MENSAJE_HABEAS` y pide de nuevo. El riesgo de falso
  positivo ya está cerrado por diseño; lo que falta es solo ampliar la *lista* de palabras.

**Pregunta abierta (Ronda 2, sin responder):**

- **Q7** — ¿Confirmar que el objetivo es solo ampliar la lista fija de palabras
  reconocidas (bajo riesgo), o el usuario quiere que un LLM interprete el consentimiento en
  lenguaje libre? Recomendado: mantener lista fija y ampliarla — comportamiento
  determinístico y auditable para un contrato con Presidencia, no la variabilidad de un LLM.

## Cómo retomar mañana

1. Cargar este archivo de contexto.
2. Relanzar `/grill-with-docs` (o seguir directo en conversación) y hacer la Ronda 2:
   preguntas Q4, Q5, Q6, Q7 tal como están arriba, con sus recomendaciones.
3. Según las respuestas, decidir el destino (Q2): quedarse en alineación pura, pasar a
   `/diagnosing-bugs` si algún bug resulta ser una regresión reproducible, o cerrar con
   `/to-spec` + `/to-tickets` si hay que construir la lógica de sustitución nueva.
4. No se ha tocado código todavía — esta sesión es 100% de alineación/diagnóstico.
