"""Regresiones del transcript; referencias comprobadas en el inventario real."""

import pytest

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import EntradaConsultarStock, _consultar_stock
from ..herramientas.registro import Contexto
from ..inventario import inferir_modelo
from ..modelos import Cliente, Producto


@pytest.fixture
def catalogo_transcript(config):
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(default_code=ref, name=nombre, stock_real=stock, list_price=precio)
        for ref, nombre, stock, precio in [
            ('81750 05500LM', 'TAPIZADO BAUL HD. ATOS', 1975, 52155),
            ('85740 05060LM', 'TAPIZADO BAUL DER. HD. ATOS 05/', 2816, 32895),
            ('73700 05500', 'TAPA BAUL HD. ATOS', 1798, 265500),
            ('0K60E 41920', 'BOMBA EMBRAGUE AUX. KIA K-2.7', 1143, 52560),
            ('41600-4E000', 'BOMBA EMBRAGUE PPAL. KIA K-2.7/3.0 (ALUMINIO)', 3443, 78570),
            ('BOMBA-3.0', 'BOMBA EMBRAGUE AUX. KIA K-3.0', 2000, 50000),
            ('8200190304', 'BOCEL ESTRIBO IZQ. TWINGO', 3667, 50000),
            ('8200190306', 'BOCEL ESTRIBO DER. TWINGO', 2523, 50000),
        ]
    ])
    return Contexto(config=config, backend=backend, cliente=Cliente())


def test_tapizado_no_ofrece_tapa_del_baul(catalogo_transcript):
    salida = _consultar_stock(EntradaConsultarStock(consulta='tapizado baul', modelo='Atos'), catalogo_transcript)
    assert '81750 05500LM' in salida and '85740 05060LM' in salida
    assert '73700 05500' not in salida


@pytest.mark.parametrize('consulta,esperada,excluida', [
    ('TAPIZADO BAUL HD. ATOS', '81750 05500LM', '85740 05060LM'),
    ('BOMBA EMBRAGUE AUX. KIA K-2.7', '0K60E 41920', '41600-4E000'),
])
def test_nombre_exacto_resuelve_solo_la_pieza_elegida(catalogo_transcript, consulta, esperada, excluida):
    salida = _consultar_stock(EntradaConsultarStock(consulta=consulta), catalogo_transcript)
    assert esperada in salida
    assert excluida not in salida


@pytest.mark.parametrize('texto', ['k 2.7', 'K-2.7', 'KIA K-2.7', 'K‑2.7'])
def test_reconoce_modelo_kia_del_cliente(texto):
    assert inferir_modelo(texto) == 'K-2.7'


def test_modelo_kia_no_confunde_cilindrajes(catalogo_transcript):
    salida = _consultar_stock(EntradaConsultarStock(consulta='bomba embrague', modelo='k 2.7'), catalogo_transcript)
    assert '0K60E 41920' in salida
    assert 'BOMBA-3.0' not in salida


def test_typo_wingo_encuentra_ambos_boceles(catalogo_transcript):
    backend = catalogo_transcript.backend
    backend.reemplazar_productos(backend.listar_productos() + [Producto(
        default_code='7711371804', name='BOCEL BOMPER DEL. DER. TWINGO', stock_real=4000,
    )])
    salida = _consultar_stock(EntradaConsultarStock(consulta='bocel estribo', modelo='wingo'), catalogo_transcript)
    assert '8200190304' in salida and '8200190306' in salida
    assert 'KIA' not in salida
    assert '7711371804' not in salida


def test_bomba_auxiliar_no_incluye_principal_en_consulta_corta(catalogo_transcript):
    salida = _consultar_stock(EntradaConsultarStock(consulta='bomba embrague aux.', modelo='k 2.7'), catalogo_transcript)
    assert '0K60E 41920' in salida
    assert '41600-4E000' not in salida


def test_k_27_no_se_reduce_al_cilindraje(catalogo_transcript):
    backend = catalogo_transcript.backend
    backend.reemplazar_productos(backend.listar_productos() + [Producto(
        default_code='TUCSON-27', name='BOMBA EMBRAGUE HD. TUCSON 2.7', stock_real=4000,
    )])
    salida = _consultar_stock(EntradaConsultarStock(consulta='bomba embrague', modelo='k 2.7'), catalogo_transcript)
    assert '0K60E 41920' in salida
    assert 'TUCSON-27' not in salida


def test_nombre_exacto_conserva_proveedores_de_la_misma_pieza(catalogo_transcript):
    backend = catalogo_transcript.backend
    backend.reemplazar_productos(backend.listar_productos() + [Producto(
        default_code='81750-GTI', name='TAPIZADO BAUL HD. ATOS', stock_real=5, marca='GTI',
    )])
    salida = _consultar_stock(EntradaConsultarStock(consulta='TAPIZADO BAUL HD. ATOS'), catalogo_transcript)
    assert '81750 05500LM' in salida and '81750-GTI' in salida
    assert '85740 05060LM' not in salida


def test_oferta_muestra_variantes_antes_de_repetir_proveedores(catalogo_transcript):
    backend = catalogo_transcript.backend
    backend.reemplazar_productos(backend.listar_productos() + [Producto(
        default_code=ref, name=nombre, stock_real=stock,
    ) for ref, nombre, stock in [
        ('0S089 41400', 'BOMBA EMBRAGUE PPAL. KIA PREGIO/K-2.7/3.0 (HIERRO)', 3700),
        ('0S089-41400/', 'BOMBA EMBRAGUE PPAL. KIA PREGIO/K-2.7/3.0 (HIERRO)', 3600),
        ('41600-OTRO', 'BOMBA EMBRAGUE PPAL. KIA K-2.7/3.0 (ALUMINIO)', 3500),
    ]])
    salida = _consultar_stock(EntradaConsultarStock(consulta='bomba embrague', modelo='k 2.7'),
                             catalogo_transcript, para_cliente=True)
    assert '0K60E 41920' in salida
    assert 'ALUMINIO' in salida and 'HIERRO' in salida


@pytest.mark.parametrize('texto', [
    'dame 10 boceles estribo para twingo',
    'no quiero un bocel estribo para twingo',
    'bocel estribo y tapizado para twingo',
    'bocel estribo para twingo y atos',
    'dame mejor un tapizado para baul',
])
def test_consulta_directa_deja_cantidades_negaciones_y_ambiguedades_al_agente(catalogo_transcript, texto):
    from ..ia.consultas import resolver_consulta_catalogo

    assert resolver_consulta_catalogo(texto, [], catalogo_transcript.backend) is None


def test_consulta_directa_conserva_anio_explicito(catalogo_transcript):
    from ..ia.consultas import resolver_consulta_catalogo

    entrada = resolver_consulta_catalogo('bocel estribo para twingo 2012', [], catalogo_transcript.backend)
    assert entrada.modelo == 'TWINGO'
    assert entrada.anio == 2012


@pytest.mark.asyncio
@pytest.mark.parametrize('pedido,respuesta_modelo,esperadas,excluidas', [
    ('no, mejor dame un tapizado para baul', 'atos', ['81750 05500LM', '85740 05060LM'], ['73700 05500']),
    ('dame mejor una bomba de embrague para un kia', 'k 2.7', ['0K60E 41920', '41600-4E000'], ['BOMBA-3.0']),
    ('necesito una correa para un aveo', 'es este TAPIZADO BAUL HD. ATOS', ['81750 05500LM'], ['85740 05060LM']),
    ('tapizado para baul', 'es este BOMBA EMBRAGUE AUX. KIA K-2.7', ['0K60E 41920'], ['41600-4E000']),
    ('bomba para kia', 'dame mejor un bocel estribo para wingo', ['8200190304', '8200190306'], ['0K60E 41920']),
])
async def test_turno_busca_sin_repreguntar_modelo_ni_cambiar_seleccion(
    catalogo_transcript, pedido, respuesta_modelo, esperadas, excluidas,
):
    from ..herramientas.catalogo import herramientas
    from ..ia.agente import Agente, MemoriaConversaciones
    from ..ia.rotador import RespuestaIA

    class ModeloQueRepiteLaPregunta:
        async def completar(self, mensajes, esquemas):
            return RespuestaIA(proveedor='prueba', modelo='prueba', mensaje={
                'content': 'Hola Juan, ¿me indica el modelo del vehículo?'
            })

    memoria = MemoriaConversaciones()
    memoria.agregar('transcript', 'user', pedido)
    memoria.agregar('transcript', 'assistant', '¿Para qué modelo de vehículo necesita el repuesto?')
    agente = Agente(ModeloQueRepiteLaPregunta(), herramientas(), memoria, config=catalogo_transcript.config)
    resultado = await agente.responder('transcript', respuesta_modelo, '', catalogo_transcript)
    assert 'consultar_stock' in resultado.herramientas_usadas
    for ref in esperadas:
        assert ref in resultado.texto
    for ref in excluidas:
        assert ref not in resultado.texto
    assert 'indica el modelo' not in resultado.texto
    assert 'Hola' not in resultado.texto
    assert 'completo' not in resultado.texto.lower()
    assert memoria.leer('transcript')[-1]['content'] == resultado.texto
