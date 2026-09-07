# ADR-0002: El cierre del pedido no lo decide el modelo

- **Estado:** Aceptado. Implementado.
- **Fecha:** 2026-09-06
- **Decide:** el negocio (Juan Vegas), a partir de un transcript real de producción.

## Contexto

Transcript real: el cliente pidió 10 mofles, el bot le mostró el resumen, el
cliente dijo que sí — y no pasó nada. Ni pedido, ni comprobante, ni link de
pago. El cliente insistió varias veces y el bot siguió contestando como si
estuviera por hacerlo.

La causa no era el candado de confirmación (`herramientas/pedidos.py`), que
funcionaba: mostraba el resumen, guardaba un hash de lo cotizado y exigía un
"sí" determinista sobre ESE resumen. La causa era que **el disparo del segundo
paso dependía de que el modelo volviera a llamar `registrar_pedido`**. Cuando
el rotador cae a modo degradado (proveedores gratuitos agotados, sin function
calling) o el modelo simplemente contesta "listo, registrando su pedido" en
texto plano, ese segundo paso nunca ocurre. Ya había guardarraíles para no
*mentirle* al cliente en ese caso (`_FRASES_CONFIRMACION_PEDIDO` en `main.py`),
pero ninguno que **cerrara la venta igual**.

En paralelo, la dirección de entrega venía de dos sitios a la vez: un campo
`direccion_entrega` que el modelo llenaba con lo que el cliente escribiera en
el chat, o la ficha. Una dirección propuesta por el chat terminaba en el pedido
y en la guía sin que nadie la validara.

## Decisión

### 1. El cierre se intercepta antes del agente

`main.py::_interceptar_cierre_pedido` corre **después de todos los gates**
(consentimiento, identificación, NIT, registro, KYC) y **antes del agente**.
Solo actúa si hay un resumen pendiente (`cliente.pedido_por_confirmar_hash`):

- Cierre natural → registra el pedido llamando la misma `_registrar_pedido` de
  siempre, con el carrito persistido como fuente de verdad. El agente no corre
  ese turno.
- Freno ("todavía no", "ahorita no") → cancela **solo** la confirmación
  pendiente. El carrito se conserva intacto.
- Cualquier otra cosa → invalida el resumen pendiente (para que un "sí"
  posterior no lo reviva) y deja seguir el turno hacia el agente.

### 2. El "sí" es natural, no un ritual

La pregunta de cierre pasó de `"¿Confirmo el pedido? Dígame sí para
registrarlo."` a `"¿Se lo dejo listo?"`. Nadie en una llamada le exige a su
cliente una palabra exacta.

`_confirmacion_natural` acepta cómo se cierra un pedido de verdad —"listo",
"hágale", "de una", "eso", "perfecto"— y es **deliberadamente conservador**:
ante cualquier duda devuelve `None` y el turno va al agente. En concreto, un
mensaje con matices ("sí, pero ponme 5") **no** dispara el registro: el carrito
todavía tiene lo viejo, así que cerrar ahí crearía justo el pedido sobre el que
el cliente acaba de cambiar de opinión. Un falso negativo cuesta un turno de
conversación; un falso positivo crea un pedido que nadie pidió.

### 3. La dirección sale de la ficha, y solo se muestra al cerrar

- Se **eliminó** el campo `direccion_entrega` de `EntradaRegistrarPedido`. La
  entrega va siempre a `cliente.direccion`, que solo toca personal interno.
- La dirección entra al resumen (`Entrega a: …`) y al hash de confirmación: si
  un asesor la corrige entre el resumen y el "sí", el hash deja de cuadrar y se
  vuelve a pedir confirmación en vez de despachar a otro lado.
- Se muestra **únicamente** en el resumen del pedido. Ni al identificarse, ni
  en un saludo.

### 4. Dos caminos van a un asesor, no al chat

- **Cliente sin dirección en la ficha** — típicamente uno que se autorregistró
  por chat, porque `gate_registro` pide nombre, ciudad y correo, nunca
  dirección. Puede consultar, cotizar y armar carrito; el **cierre** lo completa
  un asesor, que es quien carga la dirección. Nunca se le pide por chat.
- **Cliente que dice que la dirección está mal** ("esa no es", "me mudé",
  "cambien la dirección") — el cierre se cancela, no se crea el pedido, y se
  deriva. La ficha no se toca desde el chat.

Ambos emiten `ESCALAMIENTO_HUMANO` con su motivo y avisan al vendedor.

### 5. Un fallo de entrega deja de ser silencioso

`Notificador.enviar_todos` siempre devolvió cuántos mensajes aceptó n8n y nadie
leía ese número. Ahora `main.py::_entregar_avisos` lo compara con cuántos se
mandaron; si no cuadra, emite `ESCALAMIENTO_HUMANO` con motivo
`entrega_fallida_n8n` y, si lo que se perdió era el comprobante, **le dice la
verdad al cliente** en vez de afirmar que ya lo tiene.

Requisito operativo asociado: `N8N_NOTIFICAR_URL` debe terminar en un flujo
que entregue PDFs — el `02 — Enviar mensaje` directo, o el `04 — Notificador
proactivo`, que reenvía al 02 (es el que usa producción). Ver `DESPLIEGUE.md`.

## Consecuencias

- El pedido se cierra **aunque la IA esté caída**. Es el punto de todo esto.
- El modelo pierde la capacidad de proponer una dirección de entrega. Es
  intencional: era la vía por la que entraban direcciones sin validar.
- Un cliente autorregistrado por chat ya no puede cerrar un pedido solo. Es un
  costo aceptado a cambio de no despachar a direcciones que nadie confirmó; si
  molesta en la práctica, la salida es pedir la dirección en `gate_registro`,
  no devolverle el campo al modelo.
- Los clientes de prueba necesitan `direccion` en la ficha para registrar un
  pedido. Los fixtures existentes se actualizaron.
- Los guardarraíles de texto (`_corregir_pedido_no_registrado` y compañía)
  siguen donde estaban: cubren el turno en que el modelo alucina un registro
  fuera del camino de confirmación. El interceptor los complementa, no los
  reemplaza.

## Alternativas descartadas

- **Más prompt.** Ya se intentó (ver `FLUJO_VENTA` en `ia/persona.py`, que ya
  decía explícitamente "NUNCA respondas 'confirmo' sin llamar la herramienta").
  Un modelo degradado no puede obedecer un prompt sobre llamar herramientas
  cuando no tiene function calling.
- **Exigir la palabra "sí".** Resuelve el determinismo y rompe la
  conversación. El cliente es un mecánico sin tiempo, no un formulario.
- **Interceptar también los casos de stock insuficiente o pedido duplicado.**
  Esos necesitan negociar ("solo hay 7, ¿le sirven?"), que es exactamente para
  lo que sirve el modelo. `_interceptar_cierre_pedido` devuelve `None` ahí y
  deja correr al agente con la herramienta en la mano.
