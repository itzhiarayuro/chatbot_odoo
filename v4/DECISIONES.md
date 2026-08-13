# Por qué está diseñado así

No hace falta leer esto para trabajar. Ábrelo cuando vayas a cambiar algo de
estas piezas y quieras saber qué problema resolvía.

---

## El origen: la demo que se cayó

El bot v2 llevaba días funcionando. En una presentación empezó a responder
*"Hubo un problema procesando tu solicitud"* una y otra vez. El error real, de Groq:

```
Bad request - please check your parameters
Failed to call a function. Please adjust your prompt. See 'failed_generation'
```

Cuatro causas, no una:

1. **Un solo proveedor de IA.** Si Groq falla, no hay a dónde ir.
2. **La memoria se envenenaba sola.** n8n guardaba el JSON de la llamada a
   herramienta (`[{"name":"consultar_stock",...,"type":"tool_call"}]`) como si
   fuera texto que el asistente había *dicho*. El modelo lo leía en el historial,
   aprendía a imitar ese formato como texto plano, y producía llamadas
   malformadas. Eso es literalmente lo que significa `failed_generation`.
3. **`consultar_stock` no filtraba.** Pedías "balatas" y devolvía las 5
   referencias del catálogo. Por eso el bot contestaba *"no tengo más balatas"*
   justo después de recibir una lista con filtros y bujías.
4. **El catálogo entero se repetía cada turno** y se quedaba 15 turnos en
   memoria. El prompt se inflaba y con él la probabilidad de error.

Y sonaba a robot: el mismo saludo textual tres veces, *"¿En qué puedo ayudarte
hoy?"* seis veces, el catálogo volcado en viñetas dos veces.

---

## Rotación de IA — `ia/rotador.py`

Todos los proveedores hablan el protocolo de OpenAI, así que es un solo cliente
cambiando `base_url`. Añadir uno es una entrada en `CATALOGO_PROVEEDORES`.

Estrategia, en orden:

1. Falla el proveedor → pasa al siguiente sin que el cliente lo note.
2. `429`, `5xx` o timeout → rota de una.
3. `400 failed_generation` → **un intento de reparación** en el mismo proveedor,
   inyectando una nota que corrige el formato, y luego rota.
4. Si todos fallan con herramientas → último intento **sin herramientas**. Un bot
   que responde de palabra es mejor que uno que dice "hubo un problema".
5. Si aun así nada → frase de emergencia de `persona.py`. Nunca un error crudo.

**Circuit breaker:** 3 fallos seguidos y ese proveedor queda fuera 120 s. El
castigo se multiplica según el tipo de fallo (un 429 castiga distinto que un 500).

Cada intento se registra con proveedor, latencia y error → trazabilidad.

## Memoria — `ia/agente.py`

`MemoriaConversaciones` guarda **solo `role` + `content` de texto**. Los
`tool_calls` y sus resultados viven únicamente dentro del turno en curso, en su
campo propio del mensaje. Nunca serializados en `content`.

Esto hace imposible por construcción el envenenamiento del punto 2.

El estado real (carrito, pedidos, envíos) **no depende de que el modelo se
acuerde**: se relee del backend cada turno y se inyecta en el mensaje de sistema.
Si se pierde la memoria, no se pierde nada.

Se poda por pares usuario/asistente para no cortar un intercambio a la mitad.

`aperturas_recientes()` devuelve las primeras líneas de las últimas respuestas y
se inyectan como "ya dijiste esto, no lo repitas". Es lo que mata la repetición.

## Validación de herramientas

Los argumentos se validan con Pydantic. Si vienen mal, el error **vuelve al
modelo como mensaje `tool`** para que se corrija solo, en vez de tumbar la
ejecución. Una herramienta que revienta tampoco tumba el chat: se captura y se
devuelve el error al modelo.

## Búsqueda — `herramientas/catalogo.py`

Coincidencia difusa con `SequenceMatcher` + puntuación por tokens sobre nombre y
referencia. Umbral 0.34, máximo 5 resultados.

`comprometido()` calcula lo ya reservado en pedidos activos.
`productos_disponibles()` = `stock_real` − comprometido. Nunca se guarda en la
hoja, para que no quede desactualizado.

## Carrito — `herramientas/carrito.py`

`qty` es la cantidad **total deseada**, no un incremento. Si el cliente tenía 2 y
pide una más, el modelo manda 3. Ambigüedad menos, errores menos.

Valida disponibilidad antes de agregar y responde con el número real que hay.

## Pedidos — `herramientas/pedidos.py`

El stock se recalcula **justo antes de escribir**. v2 comprobaba que la
referencia existiera pero nunca que hubiera existencias: con un cliente no se
nota, con dos a la vez se vende dos veces lo mismo.

Si no alcanza, el pedido se rechaza con el detalle exacto de qué faltó, para que
el asesor pueda ofrecer ajustar cantidades.

El carrito se vacía al convertirse en pedido, para que no se pida doble.

## Facturación — `ciclo.py`

`FACTURACION=pdf` → motor propio. `FACTURACION=externo` → se llama al servicio
del cliente (Siigo, Alegra, Factus, Odoo de pago) con este contrato:

```
POST {FACTURA_EXTERNA_URL}
→ {"numero": "FV-123", "pdf_base64": "..."}
```

Si el servicio externo falla, **se emite la factura propia igual**. Que el
proveedor del cliente se caiga no puede dejar una venta sin soporte.

El resto del flujo no se entera: pago, envío y mensajes siguen idénticos.

## PDF — `documentos/pdf.py`

PDF 1.4 escrito a mano, sin dependencias. Helvetica + WinAnsiEncoding, que cubre
todo el español. Multipágina a 32 líneas por página.

Sin librerías = sin conflictos de versiones en el contenedor y arranque más rápido.

## Logística — `logistica/simulador.py`

Odoo gratis no trae Inventario, así que el envío se simula.

Dos propiedades que lo hacen fiable:

- Los estados salen del **tiempo transcurrido**, no de un contador en memoria. Si
  el servicio se durmió y se perdieron ticks, el siguiente se pone al día solo.
- Cada estado se avisa **una sola vez** (`estado_notificado`), así que repetir un
  tick no llena el chat de duplicados.

| Avance | Estado | Mensaje |
|---|---|---|
| 0 % | `CONFIRMADO` | "Pago confirmado, ya lo estamos alistando" |
| 10 % | `PREPARANDO` | "Está en alistamiento" |
| 25 % | `EN_RUTA` | "Salió de bodega, llega en ~X min" + mapa |
| 75 % | `CERCA` | "Ya casi, faltan X min" |
| 100 % | `ENTREGADO_PENDIENTE` | "¿Me confirma que lo recibió?" |

La posición del mapa se interpola en línea recta entre bodega y destino.
`DEMO_MINUTOS_ENTREGA` comprime días a minutos para que el ciclo quepa en una
presentación; en producción se pone en días y el mismo código sirve.

## Persona — `ia/persona.py`

Cada regla nació de leer la transcripción real del v2. Las importantes:

- Prohibido repetir un saludo ya usado.
- Prohibido volcar el catálogo en viñetas. Máximo tres productos, en prosa.
- No decir que es una IA, ni "funciono correctamente".
- Cierra: propone el siguiente paso concreto en vez de esperar.
- Si necesita el teléfono, responde empezando con `[PEDIR_TELEFONO]` y el sistema
  muestra el botón de compartir contacto.

## Hosting: Cloud Run

Elegido por encima de Render por una razón concreta: Render free duerme a los 15
minutos y tarda ~50 s en despertar — exactamente el modo de falla que hay que
evitar en una presentación. Cloud Run arranca en 2-5 s.

Además la cuenta de servicio de Sheets sale de la misma consola, así que la API
se autentica contra la hoja sin archivo de credenciales.

Cloud Scheduler cada minuto → `POST /logistica/tick` resuelve dos cosas: mantiene
la instancia caliente y avanza los envíos. Un solo job (el free tier da 3).

El `Dockerfile` es estándar: si mañana prefieres Render o Fly.io, corre igual.

## Fuera de alcance (a propósito)

- **Factura electrónica con validez DIAN.** El PDF es soporte comercial; la
  validez fiscal la pone el servicio del cliente con `FACTURACION=externo`.
- **Rastreo real de transportadora.** El simulador ocupa ese lugar hasta que haya API.
- **Escribir en Odoo Ventas/Inventario.** El adaptador está escrito pero requiere
  plan de pago del cliente.
