"""Confirmación de entrega: cuál envío se marca como recibido/no recibido."""

from ..backends.memoria import BackendMemoria
from ..config import Config
from ..herramientas.envios import EntradaConfirmarEntrega, _confirmar_entrega
from ..herramientas.registro import Contexto
from ..modelos import Cliente, EstadoEnvio, Envio


def _ctx(backend, telefono="3001112233"):
    return Contexto(config=Config(), backend=backend, cliente=Cliente(telefono=telefono))


def test_pide_aclaracion_si_hay_dos_envios_abiertos_sin_pedido_id():
    """Bug reportado: con dos pedidos en tránsito a la vez, confirmar entrega
    sin decir cuál tomaba el último de la lista y marcaba el envío
    equivocado como recibido. Debe pedir que aclare cuál, no adivinar."""
    backend = BackendMemoria()
    telefono = "3001112233"
    backend.guardar_envio(Envio(
        pedido_id="PED-000001", telefono=telefono, estado=EstadoEnvio.EN_RUTA,
    ))
    backend.guardar_envio(Envio(
        pedido_id="PED-000002", telefono=telefono, estado=EstadoEnvio.EN_RUTA,
    ))
    ctx = _ctx(backend, telefono)

    salida = _confirmar_entrega(EntradaConfirmarEntrega(recibido=True), ctx)

    assert "PED-000001" in salida and "PED-000002" in salida
    assert "¿Cuál" in salida


def test_confirma_directo_si_solo_hay_un_envio_abierto():
    backend = BackendMemoria()
    telefono = "3001112233"
    backend.guardar_envio(Envio(
        pedido_id="PED-000001", telefono=telefono, estado=EstadoEnvio.EN_RUTA,
    ))
    ctx = _ctx(backend, telefono)

    resultado = _confirmar_entrega(EntradaConfirmarEntrega(recibido=True), ctx)

    envio = backend.listar_envios(telefono)[0]
    assert envio.estado == EstadoEnvio.RECIBIDO_OK


def test_confirma_el_correcto_cuando_el_cliente_da_el_pedido_id():
    """Con dos envíos abiertos, si el cliente SÍ dice cuál, se confirma ese
    exacto sin pedir aclaración."""
    backend = BackendMemoria()
    telefono = "3001112233"
    backend.guardar_envio(Envio(
        pedido_id="PED-000001", telefono=telefono, estado=EstadoEnvio.EN_RUTA,
    ))
    backend.guardar_envio(Envio(
        pedido_id="PED-000002", telefono=telefono, estado=EstadoEnvio.EN_RUTA,
    ))
    ctx = _ctx(backend, telefono)

    _confirmar_entrega(
        EntradaConfirmarEntrega(recibido=True, pedido_id="PED-000002"), ctx
    )

    envios = {e.pedido_id: e for e in backend.listar_envios(telefono)}
    assert envios["PED-000002"].estado == EstadoEnvio.RECIBIDO_OK
    assert envios["PED-000001"].estado == EstadoEnvio.EN_RUTA
