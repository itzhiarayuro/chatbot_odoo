# ADR-0001: Modo de consentimiento implícito para Habeas Data

- **Estado:** Aceptado. Implementado como feature flag, apagado por defecto.
- **Fecha:** 2026-09-03
- **Decide:** el negocio (Juan Vegas), a pedido de una recomendación externa.

## Contexto

El flujo original (`api/flujo.py::gate_consentimiento`, sin cambios, sigue
siendo el default) exige que el cliente responda explícitamente *Acepto* /
*No acepto* a una pregunta directa antes de que el bot haga nada más. Es
consentimiento **expreso**, y así viene funcionando en producción, endurecido
varias veces (ver historial de commits sobre Habeas Data — incluida la
corrección de que el teléfono/texto del cliente no debía guardarse en el
registro de eventos antes de que aceptara).

Se recibió la recomendación de cambiar ese arranque: en vez de bloquear con
una pregunta, el bot mostraría un aviso ("si continúas, aceptas los términos")
y cualquier mensaje siguiente del cliente contaría como autorización.

## Decisión

Se implementa como **flag de configuración** (`HABEAS_DATA_MODO`), no como
reemplazo del flujo existente:

- `explicito` (default, `HABEAS_DATA_MODO` vacío o no configurado, o
  cualquier valor que no sea exactamente `"implicito"`): comportamiento
  100% igual al de antes de este ADR. Cero cambios en ese camino de código.
- `implicito`: nueva función `flujo._gate_consentimiento_implicito`, separada
  del flujo explícito. Muestra `MENSAJE_HABEAS_IMPLICITO` una sola vez; el
  siguiente mensaje del cliente —cualquiera— cuenta como continuar la
  conversación y por tanto como autorización. Un rechazo explícito (*No
  acepto*, en cualquier turno) siempre se respeta y corta la conversación.

**Por qué feature flag y no un rediseño del gate existente:** el flujo
explícito ya se probó y se corrigió varias veces en producción (bucles,
fuga de PII antes del consentimiento). Tocarlo directamente arriesgaba
reabrir alguno de esos bugs. Con el flag, el código del modo explícito no se
modificó ni una línea — solo se le antepuso un `if` de despacho al inicio de
`gate_consentimiento`.

**Por qué "falla cerrado" en el valor del flag:** cualquier valor que no sea
exactamente `"implicito"` (typo, vacío, `None`) usa el flujo explícito — la
opción más protectora. Un error de configuración no puede aflojar el
consentimiento por accidente.

## Riesgo — este es el punto que hay que leer antes de activar el flag

**Esto no es solo una decisión de producto, es una decisión legal.** La Ley
1581 de 2012 (Habeas Data, Colombia) exige autorización **previa, expresa e
informada** para el tratamiento de datos personales. El consentimiento
tácito ("si continúas, aceptas") es un terreno que la Superintendencia de
Industria y Comercio (SIC) ha objetado en casos concretos — no es una zona
gris cómoda ni un simple ajuste de UX.

Además, el destino final documentado del proyecto es WhatsApp Business (Meta
Cloud API — ver memoria de proyecto), que exige **opt-in explícito propio**,
independiente de Ley 1581.

Este código implementa fielmente el diseño que se pidió. **No certifica que
ese diseño sea válido legalmente** — eso requiere validación con quien
asesore legalmente al negocio, antes de activar `HABEAS_DATA_MODO=implicito`
contra clientes reales (una demo controlada es un riesgo distinto a
producción con datos reales de terceros).

## Reversión

Es un solo valor de configuración:

```bash
# Activar el modo implícito
export HABEAS_DATA_MODO=implicito

# Volver al explícito (o simplemente no definir la variable)
export HABEAS_DATA_MODO=explicito
```

No hace falta revertir código ni un deploy con cambios — el flujo explícito
sigue existiendo intacto en el mismo binario. Cambiar el valor y reiniciar el
proceso (o, si se sirve desde `Config()` releído en caliente, con el próximo
arranque) es suficiente en cualquier dirección.

## Consecuencias

- `Consentimiento` (backend) sigue siendo el mismo modelo y la misma pestaña
  de Sheets — el modo implícito también registra un `Consentimiento`
  (`aceptado=False` en el turno del aviso, `aceptado=True` desde que el
  cliente sigue escribiendo), así que la trazabilidad de "cuándo aceptó"
  queda igual de auditable en ambos modos.
- La protección de no guardar PII (teléfono/texto) antes de
  `cliente.consentimiento_aceptado` (ver `main.py`) sigue aplicando sin
  cambios en modo implícito, porque depende de ese mismo flag y este ADR no
  lo toca — verificado con test dedicado.
- Pruebas: `api/tests/test_habeas_data_implicito.py` (modo nuevo, 8 casos,
  incluido falla-cerrado ante typo) + `api/tests/test_clientes.py` (modo
  explícito, sin cambios, sigue en verde).
