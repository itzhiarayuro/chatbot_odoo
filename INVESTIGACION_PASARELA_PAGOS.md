# Prompt de investigación — Verificación de pagos Bancolombia / Nequi

> Copia todo lo que está dentro del bloque de abajo y pégalo en tu herramienta de
> investigación (Claude, Perplexity, ChatGPT con búsqueda, o un asesor humano de
> pagos). Trae de vuelta el resultado **completo** y lo integramos a la Fase 7 del
> `PLAN_V5.md`. Entre más específico el resultado (nombres de API, endpoints,
> requisitos de cuenta, costos, sandbox), mejor.

---

```
CONTEXTO
Estoy construyendo un bot de ventas B2B (repuestos automotrices) para un negocio
en Colombia llamado "La Tienda Del Repuesto". El cliente final paga por
transferencia (Bancolombia y/o Nequi) y hoy manda una FOTO del comprobante de la
transacción por chat. Quiero dejar de depender de la foto y VERIFICAR el pago de
forma programática, porque un screenshot se puede falsificar. Necesito soportar
PAGOS PARCIALES: el cliente puede pagar en 2 o más transferencias y el pedido solo
se libera cuando la suma llega al 100% del total de la factura.

PREGUNTAS QUE NECESITO RESPONDER (una por una, con fuentes oficiales)

1. NEQUI
   - ¿Nequi tiene una API pública para NEGOCIOS que permita CONFIRMAR/RECIBIR
     pagos entrantes? (Nequi Connect / api.nequi.com.co / "Recepción de pago" /
     "Pago con QR" / "Reporte de pagos").
   - ¿Existe webhook o notificación cuando llega un pago, con monto y referencia?
   - Requisitos para acceder: ¿cuenta Nequi normal o "Nequi para negocios"?
     ¿registro de empresa, NIT, contrato? ¿hay sandbox de pruebas?
   - Costos por transacción y mensuales.

2. BANCOLOMBIA
   - ¿Bancolombia ofrece API para confirmar transferencias entrantes a una cuenta?
   - ¿Wompi (la pasarela de Bancolombia) sirve? ¿Qué métodos soporta (PSE, Nequi,
     Bancolombia a la mano, tarjetas) y tiene WEBHOOK de confirmación con monto,
     referencia y estado?
   - ¿Se puede generar un LINK o QR de pago por pedido, con una referencia única
     que yo controle, para conciliar cada pago contra su factura?
   - Requisitos de cuenta, KYC, sandbox, costos.

3. CONCILIACIÓN DE PAGOS PARCIALES
   - Con la opción que recomiendes, ¿cómo asocio cada transferencia a una factura
     específica? (¿campo de referencia/glosa editable por el cliente? ¿link único
     por pedido?)
   - ¿Cómo detecto que la SUMA de varias transferencias llegó al 100% del total?
   - ¿Qué pasa si el cliente paga de más o de menos?

4. ALTERNATIVA SIN API BANCARIA (plan B realista para negocio pequeño)
   - Si las APIs bancarias exigen empresa grande o son caras: ¿qué pasarela de
     terceros (Wompi, ePayco, Mercado Pago, PayU, Bold) da webhook de
     confirmación, links de pago por pedido y soporta Nequi/PSE en Colombia, con
     el menor costo y el onboarding más simple?
   - ¿Cuál tiene sandbox para probar sin dinero real?

5. LECTURA DEL COMPROBANTE POR IMAGEN (mientras no haya API)
   - Si toca seguir leyendo la foto: ¿qué datos del comprobante de Nequi/
     Bancolombia son confiables para validar (número de aprobación, fecha, monto,
     cuenta destino)? ¿Hay forma de detectar comprobantes falsos?

6. WHATSAPP
   - Cuando migre el bot a WhatsApp Business (Meta Cloud API): ¿cambia algo del
     cobro? (WhatsApp Pay NO opera en Colombia, así que asumo que el cobro sigue
     siendo por link/QR externo — confírmalo).

FORMATO DE LA RESPUESTA
Para cada opción viable dame: nombre exacto del producto/API, enlace a la doc
oficial, requisitos de cuenta, si tiene sandbox, costos, si tiene webhook de
confirmación (sí/no), y una recomendación final ordenada de "más simple y barato
para un negocio pequeño" a "más robusto". Marca claramente cuál permite conciliar
PAGOS PARCIALES contra una factura.
```

---

## Qué haré yo con tu resultado

En cuanto me pases lo que encuentres, aterrizo la **Fase 7** del `PLAN_V5.md`:
- Si hay API/webhook → el pedido se libera con confirmación real del banco
  (nada de confiar en la foto).
- Si no hay API viable → dejamos la lectura por visión como apoyo + panel de Oscar
  como respaldo, y documentamos el riesgo de fraude honestamente.
- En ambos casos, la lógica de **acumular pagos parciales hasta el 100%** es la
  misma; lo único que cambia es de dónde sale el "monto confirmado".
