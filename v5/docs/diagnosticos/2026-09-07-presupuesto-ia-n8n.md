# Sin respuesta tras un "Sí": presupuesto de tiempo de la rotación de IA

## Evidencia y límites

Transcript real (Telegram, sin timestamps ni eventos recuperables — producción
corría con `EVENTOS=memoria`, así que no hay traza de este turno específico
en Firestore; ver la misma limitación en
`docs/diagnosticos/2026-09-07-busqueda-catalogo.md`):

```
Cliente: Quiero una balata para un Chevrolet
Bot:     ¿Para qué modelo de Chevrolet necesita la balata?
Cliente: Para cuáles tienes
Bot:     ¿Me dice el modelo del Chevrolet (por ejemplo Aveo, Spark, etc.)?
Cliente: Aveo
Bot:     ¿Le sirve la balata del Chevrolet Spark? (es la única disponible)
Cliente: Si
Bot:     (sin respuesta)
```

Sin los eventos originales no se puede confirmar qué pasó exactamente en ese
turno. Lo que sí se puede establecer, por análisis estático del código y
reproducción local, es una causa estructural capaz de producir exactamente
este síntoma — silencio total tras un turno normal — de forma reproducible.

## Causa

El nodo HTTP de n8n que llama `/chat` tiene un timeout de 60 segundos
(`n8n/v2/01 — Canal de entrada.json`, parámetro `options.timeout: 60000`).

`api/ia/rotador.py::Rotador.completar()` no tenía ningún techo de tiempo para
la rotación completa — solo `ia_timeout_s` (30s) por llamada individual. Con
`IA_ORDEN=groq,nvidia,groq_respaldo` (3 proveedores) el peor caso real:

- 3 proveedores × hasta 30s cada uno en el intento normal.
- Reintento de reparación (mismo proveedor) cuando el fallo es de generación:
  hasta 30s más por proveedor que lo dispare.
- Último recurso sin herramientas: recorre los 3 proveedores otra vez, hasta
  30s cada uno.

Ese peor caso supera los 60 segundos de n8n con holgura — incluso una
degradación parcial (dos proveedores lentos por rate limit, no caídos del
todo) alcanza para agotar el presupuesto de n8n. Cuando eso pasa, n8n se
rinde y no reenvía nada a Telegram, **aunque el backend eventualmente sí
componga una respuesta** (la frase de emergencia de `persona.py` o una
respuesta degradada): llega, pero ya no hay quien la esté esperando del otro
lado del webhook.

Es la misma familia de fallo que el 13 de agosto (Groq devolviendo errores
sin backup, documentada en `DECISIONES.md`), pero en la dimensión de tiempo
en vez de disponibilidad: el bot SÍ tenía a dónde ir, solo tardó más de lo
que n8n estaba dispuesto a esperar.

## Corrección

`Config.ia_presupuesto_total_s` (default 40s, variable `IA_PRESUPUESTO_TOTAL_S`):
un techo de tiempo para TODA la función `Rotador.completar()`, no por llamada.

- Se corta ANTES de empezar una llamada nueva (nunca a mitad de una en
  vuelo), tanto en el bucle principal como en el último recurso sin
  herramientas.
- Cada llamada individual se acota al tiempo que queda del presupuesto
  (`min(ia_timeout_s, restante)`), para que la última llamada tampoco pueda
  por sí sola exceder el techo.
- Si el presupuesto se agota, `completar()` deja de intentar más proveedores
  y `Agente.responder` cae en `TodosLosProveedoresFallaron` → responde con
  `frase_de_emergencia()` de inmediato — degradado, pero dentro de la
  ventana de n8n.
- 40s por defecto deja ~20s de margen bajo los 60s de n8n para el
  procesamiento local del turno (eventos, correctores de texto, escritura en
  Sheets), que es rápido pero no instantáneo.

Detalle de implementación: `httpx` trata `timeout=None` explícito como "sin
timeout" (infinito), no como "usa el del cliente" — el código nuevo nunca
pasa `None`, usa el centinela `httpx.USE_CLIENT_DEFAULT` cuando no hay
acotación que aplicar.

## Verificación

```bash
.venv/bin/python -m pytest -q api/tests/test_rotador.py
.venv/bin/python -m pytest -q
```

Casos nuevos en `test_rotador.py`:

- 3 proveedores lentos (simulados, sin red) no pueden exceder el presupuesto
  configurado, ni siquiera con un `ia_timeout_s` por proveedor mucho mayor.
- La llamada que arranca cerca del límite recibe el tiempo que queda del
  presupuesto, no el timeout completo del proveedor.
- El caso feliz (un proveedor sano responde rápido) no cambia.

Suite completa verde: 421 pruebas sobre la base commiteada de la rama `v5`
(no incluye el trabajo sin commitear del checkout activo — búsqueda de
catálogo, tipos de repuesto — que es independiente de este cambio y no toca
ninguno de los mismos archivos).

No se desplegó a Cloud Run desde esta sesión ni se tocó el flujo de n8n en
producción: el cambio vive enteramente en el backend y no requiere editar
ningún workflow.

## Fuera de alcance a propósito

- **No se subió el timeout del nodo HTTP de n8n.** Sería un cambio en un
  sistema de producción fuera de este repositorio (n8n Cloud), sin control
  de versiones ni revisión de diff, y el mismo resultado se logra
  garantizando que el backend responda dentro de la ventana actual — más
  seguro y reversible con un solo redeploy.
- **La oferta de sustitución cruzada de modelo (Aveo → Spark)** que aparece
  en el transcript no se investigó a fondo en este documento: una
  reproducción local contra el código actual (que ya incluye el guard "con
  vehículo dado no hay margen de cortesía", visto en el diff sin commitear
  de `catalogo.py`) devuelve correctamente "No tengo esa pieza para Aveo…"
  en vez de ofrecer el Spark. Es decir, el trabajo de búsqueda ya en curso en
  el checkout activo parece cubrir ese síntoma por separado; vale la pena
  confirmarlo cuando ese trabajo se commitee y despliegue.
- **Sin producción con `EVENTOS=firestore`, este tipo de incidente sigue
  siendo invisible hasta que un cliente lo reporta.** Ese es un problema de
  observabilidad aparte, no de esta corrección puntual.
