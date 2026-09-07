"""Cierre de pedido determinista: la venta no depende del modelo.

Bug de producción: con el resumen del pedido ya mostrado, el cierre dependía
de que el modelo volviera a llamar `registrar_pedido`. Cuando el rotador cae a
modo degradado (proveedores gratuitos agotados) o el modelo contesta "listo,
registrando su pedido" sin llamar la herramienta, el cliente decía que sí y no
pasaba absolutamente nada: ni pedido, ni comprobante, ni link de pago.

Estas pruebas entran por `/chat` completo —no llamando la herramienta
directo— porque justo lo que falló en vivo fue el cableado entre el turno y la
herramienta, no la herramienta.
"""

import pytest
from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..herramientas.pedidos import EntradaRegistrarPedido, _registrar_pedido
from ..herramientas.registro import Contexto
from ..ia.agente import MemoriaConversaciones
from ..modelos import Carrito, Cliente, Consentimiento, EtapaFlujo, LineaPedido

TELEFONO = "3007770001"
DIRECCION_FICHA = "Cra 45 #12-30, Bogotá"


class _NotificadorFalso:
    """Se queda con lo que la API quiso enviarle a n8n."""

    def __init__(self, aceptar: bool = True):
        self.enviados = []
        self._aceptar = aceptar

    async def enviar_todos(self, mensajes):
        self.enviados.extend(mensajes)
        return len(mensajes) if self._aceptar else 0

    async def aclose(self):
        """Lo llama el cierre del ciclo de vida de la app en otros tests, que
        heredan este notificador por el global del módulo."""

    @property
    def documentos(self):
        return [m for m in self.enviados if m.tipo == "documento"]


class _AgenteQueNuncaDebeCorrer:
    """Si el cierre es determinista, el agente no se toca en ese turno."""

    async def responder(self, **_):
        raise AssertionError("el agente corrió: el cierre NO fue determinista")


def _montar(direccion: str = DIRECCION_FICHA, aceptar_envio: bool = True):
    """Cliente ya pasado por todos los gates, con carrito y con el resumen del
    pedido esperando respuesta — el estado exacto del transcript real."""
    backend = BackendMemoria()
    fijar_backend(backend)
    main_module._config = Config()
    main_module._memoria = MemoriaConversaciones()
    main_module._buffer_lock = None
    notificador = _NotificadorFalso(aceptar=aceptar_envio)
    main_module._notificador = notificador

    cliente = Cliente(
        telefono=TELEFONO,
        chat_id="cierre-1",
        canal="telegram",
        id_cliente="CLI-CIERRE",
        nombre="Taller La 45",
        direccion=direccion,
        consentimiento_aceptado=True,
        kyc_verificado=True,
        etapa=EtapaFlujo.ASESORIA,
    )
    backend.guardar_cliente(cliente)
    backend.guardar_consentimiento(
        Consentimiento(
            id_cliente="CLI-CIERRE", canal="telegram", destino="cierre-1", aceptado=True
        )
    )

    producto = backend.listar_productos()[0]
    backend.escribir_carrito(
        Carrito(
            telefono=TELEFONO,
            lineas=[
                LineaPedido(
                    default_code=producto.default_code,
                    name=producto.name,
                    qty=10,
                    precio_unitario=producto.list_price,
                )
            ],
        )
    )

    # Primera llamada: deja el resumen pendiente de respuesta (no registra).
    ctx = Contexto(config=main_module._config, backend=backend, cliente=cliente)
    _registrar_pedido(EntradaRegistrarPedido(), ctx)
    backend.guardar_cliente(cliente)

    return TestClient(main_module.app), backend, notificador


def _decir(client, texto):
    return client.post(
        "/chat",
        json={
            "canal": "telegram",
            "chat_id": "cierre-1",
            "telefono": TELEFONO,
            "texto": texto,
        },
    )


# --- el cierre en sí ---------------------------------------------------------


@pytest.mark.parametrize("respuesta", ["sí", "listo", "hágale", "de una", "eso"])
def test_confirmacion_natural_cierra_el_pedido_sin_la_ia(respuesta):
    """El cliente no tiene que decir la palabra mágica. Cualquier cierre
    natural —el que usaría por teléfono— registra el pedido, y el agente ni
    siquiera corre en ese turno."""
    client, backend, notificador = _montar()
    main_module._agente = _AgenteQueNuncaDebeCorrer()

    r = _decir(client, respuesta)

    assert r.status_code == 200
    pedidos = backend.listar_pedidos(TELEFONO)
    assert len(pedidos) == 1, f"'{respuesta}' no cerró el pedido"
    assert pedidos[0].lineas[0].qty == 10  # la cantidad real, no un 1 perdido
    assert len(notificador.documentos) == 1  # el comprobante salió de verdad


def test_ia_caida_no_impide_el_cierre():
    """El caso que rompió en vivo: la IA no llama ninguna herramienta (o ni
    responde). El pedido igual queda registrado y el comprobante igual sale."""
    client, backend, notificador = _montar()

    class _IADegradada:
        async def responder(self, **_):
            raise RuntimeError("ningún proveedor de IA respondió")

    main_module._agente = _IADegradada()

    r = _decir(client, "sí")

    assert r.status_code == 200
    assert len(backend.listar_pedidos(TELEFONO)) == 1
    assert len(notificador.documentos) == 1


def test_confirmar_dos_veces_no_crea_dos_pedidos():
    """Un "sí" de más devuelve el estado del pedido que ya existe; no crea
    otro ni reserva el stock una segunda vez."""
    client, backend, _ = _montar()
    main_module._agente = _AgenteQueNuncaDebeCorrer()

    _decir(client, "sí")
    pedidos_tras_el_primero = backend.listar_pedidos(TELEFONO)
    assert len(pedidos_tras_el_primero) == 1

    # El segundo "sí" ya no tiene resumen pendiente: cae al agente, que con la
    # herramienta en la mano encuentra el pedido duplicado y no crea otro.
    cliente = backend.obtener_cliente_por_telefono(TELEFONO)
    assert cliente.pedido_por_confirmar_hash == ""  # el candado quedó limpio

    ctx = Contexto(config=main_module._config, backend=backend, cliente=cliente)
    ctx.ultima_entrada_afirmativa = True
    _registrar_pedido(EntradaRegistrarPedido(), ctx)
    assert len(backend.listar_pedidos(TELEFONO)) == 1


def test_negativa_cancela_la_confirmacion_pero_conserva_el_carrito():
    client, backend, _ = _montar()
    main_module._agente = _AgenteQueNuncaDebeCorrer()

    r = _decir(client, "todavía no")

    assert r.status_code == 200
    assert backend.listar_pedidos(TELEFONO) == []
    cliente = backend.obtener_cliente_por_telefono(TELEFONO)
    assert cliente.pedido_por_confirmar_hash == ""
    # El carrito NO se toca: el cliente dijo "ahora no", no "cancele todo".
    assert backend.leer_carrito(TELEFONO).lineas[0].qty == 10


def test_si_con_matiz_no_registra_nada():
    """"Sí, pero ponme 5" empieza por sí y NO es un cierre: el carrito todavía
    tiene 10, así que registrar acá crearía justo el pedido que el cliente
    acaba de cambiar. Va al agente, que sí sabe leer el matiz."""
    client, backend, _ = _montar()

    class _AgenteMudo:
        async def responder(self, **_):
            from ..ia.agente import ResultadoAgente

            return ResultadoAgente(texto="Listo, se lo dejo en 5 entonces.")

    main_module._agente = _AgenteMudo()

    r = _decir(client, "sí pero ponme 5")

    assert r.status_code == 200
    assert backend.listar_pedidos(TELEFONO) == []
    # El resumen mostrado deja de valer: un "sí" posterior no puede revivirlo.
    assert backend.obtener_cliente_por_telefono(TELEFONO).pedido_por_confirmar_hash == ""


# --- dirección ---------------------------------------------------------------


def test_el_resumen_muestra_la_direccion_de_la_ficha():
    """La dirección se le enseña al cliente en un solo momento: cuando está
    cerrando el pedido. Ni al identificarse ni en ningún saludo."""
    _, backend, _ = _montar()
    cliente = backend.obtener_cliente_por_telefono(TELEFONO)
    assert DIRECCION_FICHA in cliente.pedido_por_confirmar_resumen


def test_direccion_dada_por_chat_no_cambia_la_ficha_ni_el_pedido():
    """El cliente puede escribir la dirección que quiera: la entrega va a la
    de su ficha. Antes, `registrar_pedido` aceptaba una dirección propuesta
    por el modelo y esa era la que terminaba en la guía."""
    client, backend, _ = _montar()

    class _AgenteQueRegistra:
        async def responder(self, **kwargs):
            from ..ia.agente import ResultadoAgente

            ctx = kwargs["contexto"]
            ctx.ultima_entrada_afirmativa = True
            texto, salientes = _registrar_pedido(EntradaRegistrarPedido(), ctx)
            return ResultadoAgente(texto=texto, adjuntos=list(salientes))

    main_module._agente = _AgenteQueRegistra()

    # El mensaje trae una dirección: no es un cierre limpio, así que pasa al
    # agente — que registra usando la ficha, no lo que dice el chat.
    _decir(client, "sí, mándelo a la Calle 100 #20-30 apto 501")

    cliente = backend.obtener_cliente_por_telefono(TELEFONO)
    assert cliente.direccion == DIRECCION_FICHA  # la ficha no se tocó
    for pedido in backend.listar_pedidos(TELEFONO):
        assert pedido.direccion_entrega == DIRECCION_FICHA
        assert "Calle 100" not in pedido.direccion_entrega


def test_cliente_sin_direccion_no_cierra_y_se_deriva_a_asesor():
    """Cliente autorregistrado por chat (gate_registro pide nombre, ciudad y
    correo, nunca dirección): puede cotizar, pero el cierre lo completa un
    asesor. Nunca se le pide la dirección por chat."""
    backend = BackendMemoria()
    fijar_backend(backend)
    config = Config()
    cliente = Cliente(
        telefono="3007770099", chat_id="sin-dir", canal="telegram",
        id_cliente="AUTO-3007770099", nombre="Nuevo", direccion="",
        consentimiento_aceptado=True, kyc_verificado=True, etapa=EtapaFlujo.ASESORIA,
    )
    backend.guardar_cliente(cliente)
    producto = backend.listar_productos()[0]
    backend.escribir_carrito(
        Carrito(telefono="3007770099", lineas=[
            LineaPedido(default_code=producto.default_code, name=producto.name,
                        qty=2, precio_unitario=producto.list_price),
        ])
    )
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    texto_modelo, salientes = _registrar_pedido(EntradaRegistrarPedido(), ctx)

    assert backend.listar_pedidos("3007770099") == []
    assert "asesor" in texto_modelo.lower()
    al_cliente = [m for m in salientes if m.destino == ctx.destino]
    assert al_cliente and "asesor" in al_cliente[0].texto.lower()
    # No se le pide la dirección por chat: eso es lo que se está eliminando.
    assert "cuál es su dirección" not in al_cliente[0].texto.lower()


def test_decir_que_la_direccion_esta_mal_cancela_el_cierre_y_escala():
    client, backend, notificador = _montar()
    main_module._agente = _AgenteQueNuncaDebeCorrer()

    r = _decir(client, "no, esa dirección está mal")

    assert r.status_code == 200
    assert backend.listar_pedidos(TELEFONO) == []
    assert backend.obtener_cliente_por_telefono(TELEFONO).pedido_por_confirmar_hash == ""
    assert "asesor" in r.json()["respuesta"].lower()


# --- entrega de los mensajes -------------------------------------------------


def test_si_n8n_no_acepta_el_comprobante_no_se_le_dice_al_cliente_que_lo_tiene():
    """El pedido sí queda registrado, pero afirmar que el comprobante salió
    cuando n8n lo rechazó es exactamente la mentira que este cambio evita."""
    client, backend, _ = _montar(aceptar_envio=False)
    main_module._agente = _AgenteQueNuncaDebeCorrer()

    r = _decir(client, "listo")

    assert len(backend.listar_pedidos(TELEFONO)) == 1
    respuesta = r.json()["respuesta"].lower()
    assert "problema" in respuesta and "asesor" in respuesta


# --- lectura de la respuesta del cliente -------------------------------------


@pytest.mark.parametrize("texto", [
    "sí", "si", "listo", "dale", "hágale", "de una", "eso", "perfecto",
    "claro", "sí señor", "ok",
])
def test_lee_como_cierre(texto):
    assert main_module._confirmacion_natural(texto) is True


@pytest.mark.parametrize("texto", [
    "no", "todavía no", "ahorita no", "más tarde", "no gracias",
])
def test_lee_como_freno(texto):
    assert main_module._confirmacion_natural(texto) is False


@pytest.mark.parametrize("texto", [
    "sí pero ponme 5",
    "listo, pero mejor el otro",
    "¿cuánto es?",
    "sí, y agrega un filtro",
    "dale, aunque primero dime si hay descuento",
    "",
])
def test_no_lee_como_cierre_y_lo_deja_al_agente(texto):
    assert main_module._confirmacion_natural(texto) is None
