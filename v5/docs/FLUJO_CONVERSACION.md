# Flujo de conversación del bot (cara al cliente)

Documenta la lógica que vive la conversación en WhatsApp, sin detalles de
implementación. El bot es "Oscar", asesor de mostrador — nunca se presenta
como IA ni como bot.

Hay dos capas que actúan juntas en cada turno:

- **Guardarraíles deterministas** (etapas obligatorias: Habeas Data, tipo de
  cliente, registro): el sistema decide si se puede vender o no, y le entrega
  al modelo el mensaje exacto a mandar. El modelo no puede saltarse estas
  etapas ni "convencerse" de avanzar solo.
- **Conversación libre con el modelo** (asesoría, catálogo, cierre de venta,
  posventa): una vez superadas las etapas obligatorias, el modelo conduce la
  charla con las herramientas reales (precios, stock, carrito, pedidos).

---

## Etapa 0 — Consentimiento (Habeas Data, Ley 1581)

**Objetivo:** nadie compra sin autorizar el tratamiento de datos.

- **Positivo:** cliente nuevo escribe → el bot pide el consentimiento (2
  botones: Acepto / No acepto) → cliente acepta → queda autorizado, el bot
  pasa a la siguiente etapa sin volver a mencionarlo.
- **Positivo (cliente recurrente):** ya autorizó en una conversación
  anterior → el bot nunca vuelve a pedirlo, sigue directo.
- **Negativo — rechaza:** cliente contesta "No acepto" → el bot se despide
  corto, no insiste, no vuelve a ofrecer productos en esa conversación.
- **Negativo — mensaje ambiguo:** cliente escribe algo que no es ni sí ni no
  ("después te digo") → el bot vuelve a pedir el consentimiento, sin
  avanzar ni asumir una respuesta.

## Etapa 1 — Identificación (cédula / NIT)

**Objetivo:** saber quién es el cliente antes de hablar de crédito/contado.

- **Positivo:** el cliente da su cédula o NIT → el sistema lo valida y pasa
  a la etapa TIPO.
- **Negativo — documento inválido:** número mal formado o vacío → el bot
  vuelve a pedirlo, sin hablar de productos mientras tanto.
- **Negativo — falta el tipo de documento:** el cliente da solo el número
  sin decir si es cédula o NIT → el bot primero pregunta cuál es.

## Etapa 2 — Tipo de cliente (crédito / contado)

**Objetivo:** el sistema decide silenciosamente si el cliente compra a
crédito o de contado; el bot nunca revela cuál es ni por qué.

- **Positivo — contado:** cliente identificado como contado → sigue directo
  a comprar, sin fricción.
- **Positivo — crédito activo:** NIT y cupo validados → compra normal,
  igual que un cliente de contado, sin mencionar el cupo salvo que se agote.
- **Negativo — crédito bloqueado por cartera:** el sistema detecta deuda
  pendiente → el bot avisa que la cuenta está bloqueada por cartera (con el
  monto), no vende nada más y, si el cliente insiste, lo remite a Cartera.
  No hay reintento posible desde el chat.
- **Negativo — NIT incorrecto:** el número no coincide con lo registrado →
  el bot lo rechaza y vuelve a pedirlo, sin exponer el motivo exacto de
  validación.
- **Negativo — cupo insuficiente para un pedido puntual:** el pedido supera
  el cupo disponible → se avisa el faltante, no se registra el pedido hasta
  ajustarlo.

## Etapa 3 — Registro (cliente nuevo)

**Objetivo:** crear la ficha del cliente que no está en la base.

- **Positivo:** el bot pide nombre, ciudad, correo (en ese orden, uno a la
  vez, nunca todos en un solo mensaje) → cliente contesta cada dato → queda
  registrado → mensaje de bienvenida y pasa a asesoría.
- **Negativo — datos incompletos:** el cliente salta un dato o contesta con
  ruido ("no sé", "para qué quieren eso") → el bot vuelve a pedir
  específicamente el dato que falta, no reinicia todo el registro.
- **Negativo — cliente existente que se registra de nuevo:** el sistema
  detecta que ya existe una ficha con ese teléfono/documento → el bot pide
  confirmar si es el mismo cliente antes de crear un duplicado.

## Etapa 4 — KYC (si aplica)

- **Positivo:** validación pasa → sigue a asesoría sin que el cliente note
  nada especial.
- **Negativo — KYC fallido:** el bot informa que no pudo validar la
  identidad y corta la venta hasta que se resuelva (no vende "por si
  acaso").

## Etapa 5 — Asesoría (catálogo y venta)

Esta es la etapa donde vive casi toda la conversación normal.

### Búsqueda de repuesto

- **Positivo — pieza y modelo claros ("balatas del Aveo"):** el bot
  consulta de una vez, sin preguntar año ni marca, y responde con precio y
  disponibilidad en el mismo turno.
- **Positivo — varios productos en un mensaje ("aceite y pastas"):** el bot
  responde por los dos en el mismo turno, no se olvida de ninguno.
- **Negativo — cliente sin modelo ("necesito repuestos para mi carro"):**
  el bot pregunta primero el modelo del vehículo, nunca busca a ciegas ni
  pide la marca (Chevrolet/Nissan no filtra nada en el inventario).
- **Negativo — pieza sin stock exacto:** el bot lo dice de frente ("eso
  puntual no lo tengo") y solo ofrece el equivalente real de la misma línea
  para el mismo vehículo — nunca una pieza de otro carro.
- **Negativo — marca que no se maneja:** si el negocio solo vende ciertas
  marcas y preguntan por otra, el bot lo dice de inmediato sin ir a
  buscarla ni insistir reformulando.
- **Negativo — repuesto con variantes por año:** solo si la herramienta
  indica que ESE repuesto puntual tiene versiones distintas por año, el bot
  pregunta el año — nunca de entrada.

### Armado del carrito y cierre

- **Positivo:** cliente dice que quiere algo → queda guardado en el carrito
  de inmediato (sin esperar a que diga "confirmo mi pedido").
- **Positivo — retomar carrito abandonado:** el cliente vuelve días después
  → el bot lo retoma con naturalidad, sin recitar toda la lista si el
  cliente ya está hablando de otra cosa.
- **Negativo — cantidad no cubierta completa:** al registrar el pedido, si
  no hay unidades suficientes para toda la cantidad pedida, el bot informa
  exactamente cuánto sí se puede confirmar (nunca antes de ese punto).
- **Regla dura:** el bot siempre confirma el resumen (productos, cantidades
  y total) antes de registrar el pedido — nunca cierra sin ese resumen.

## Etapa 6 — Verificación 2FA por correo

- **Positivo:** al registrar el pedido llega un código de 6 dígitos al
  correo del cliente → el cliente lo escribe (aunque sea suelto, sin que el
  bot lo pida explícitamente) → el bot lo verifica y confirma.
- **Negativo — código incorrecto o vencido:** el bot lo rechaza y pide que
  lo reintente; el pedido queda retenido, no se despacha aunque ya esté
  pagado.
- **Negativo — pago confirmado pero sin código:** el bot es explícito en
  que falta la verificación, nunca dice que el pedido va en camino sin
  ella.

## Etapa 7 — Pago

- **Positivo — comprobante o link Wompi:** el cliente paga → el sistema lo
  valida solo → el bot avisa únicamente cuando el pago queda realmente
  confirmado (nunca antes, nunca "en breve se confirma").
- **Negativo — comprobante inválido o pago rechazado:** el bot informa el
  rechazo y pide un comprobante válido o reintentar el pago, sin asumir que
  quedó pagado.
- **Regla dura (anti-alucinación):** el bot nunca inventa ni adelanta un
  estado de pago; siempre refleja lo que la herramienta devuelve, incluso en
  modo degradado.

## Etapa 8 — Factura y despacho

- **Positivo:** pago validado **y** código 2FA verificado → se envía la
  factura y el pedido sale a ruta.
- **Negativo:** si falta cualquiera de los dos requisitos, el bot lo dice
  explícitamente en vez de dar el pedido por despachado.

## Etapa 9 — Seguimiento del envío

- **Positivo — pregunta por el envío en curso:** el bot responde al
  instante con ubicación/estado real (nunca "le confirmo en un momento").
- **Positivo — pregunta por un pedido anterior:** el bot da el detalle real
  devuelto por la herramienta (qué incluía, en qué estado quedó).
- **Negativo — el cliente dice que no recibió el pedido pese a marcarse
  como entregado:** el bot pide disculpas y avisa que un asesor humano lo
  va a llamar — no discute ni intenta resolverlo solo.

---

## Reglas transversales (aplican en cualquier etapa)

- Un solo saludo por conversación; nunca repite "¿en qué puedo ayudarte?"
  más de una vez.
- Nunca se declara IA ni explica sus herramientas ("¿funcionas?" → "acá
  estoy, dígame").
- Nunca inventa producto, precio, existencia ni dirección — solo lo que
  devuelven las herramientas o lo que el cliente escribió literalmente.
- Máximo 3 productos por mensaje, sin listas con viñetas ni tablas — los
  nombra en frase.
- Pide el teléfono explícitamente (con botón, `[PEDIR_TELEFONO]`) solo
  cuando lo necesita para carrito/pedido/envío — nunca para solo cotizar.
