"""El round-trip Cliente -> fila de Sheets -> Cliente no puede perder campos.

Bug real en producción (v5): `pedido_por_confirmar_hash` y
`pedido_por_confirmar_resumen` se agregaron a `Cliente` pero nunca a las
columnas de la pestaña `Clientes` ni a `fila_desde_cliente`. El candado de
confirmación de pedido escribía el hash en el objeto en RAM, `guardar_cliente`
lo tiraba a la basura, y en el turno siguiente `confirmado` era SIEMPRE False:
el bot volvía a mostrar el resumen en vez de registrar el pedido con el primer
"sí". No se veía en las pruebas porque todas corren con el backend en memoria,
que guarda el objeto entero.

Estas pruebas son la red para el PRÓXIMO campo que se agregue a `Cliente`.
"""

from api.backends.sheets import CABECERAS, cliente_desde_fila, fila_desde_cliente
from api.modelos import Cliente


def test_toda_columna_de_cliente_se_escribe_y_se_lee():
    """Ningún campo de `Cliente` puede quedarse fuera de la hoja en silencio."""
    faltantes = set(Cliente.model_fields) - set(CABECERAS["Clientes"])
    assert not faltantes, (
        f"Campos de Cliente que NO se persisten en Sheets: {sorted(faltantes)}. "
        "Agrégalos a CABECERAS['Clientes'], fila_desde_cliente y cliente_desde_fila."
    )


def test_fila_desde_cliente_llena_todas_las_columnas():
    fila = fila_desde_cliente(Cliente(telefono="573001112233"))
    faltantes = set(CABECERAS["Clientes"]) - set(fila)
    assert not faltantes, f"Columnas declaradas que fila_desde_cliente no escribe: {sorted(faltantes)}"


def test_candado_de_confirmacion_sobrevive_al_round_trip():
    """El caso exacto del bug: el hash tiene que volver igual de la hoja."""
    cliente = Cliente(telefono="573001112233", chat_id="c1", canal="telegram")
    cliente.pedido_por_confirmar_hash = "a" * 64
    cliente.pedido_por_confirmar_resumen = "10 x SOPORTE MANIGUETA IZQ. CB 110\nTotal $6,522,882"

    vuelta = cliente_desde_fila(fila_desde_cliente(cliente))

    assert vuelta.pedido_por_confirmar_hash == cliente.pedido_por_confirmar_hash
    assert vuelta.pedido_por_confirmar_resumen == cliente.pedido_por_confirmar_resumen
