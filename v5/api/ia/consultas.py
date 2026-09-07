"""Consultas inequívocas: nombre elegido o respuesta a un modelo pendiente.

Solo prepara lecturas. Las cantidades, el carrito y el cierre siguen su flujo.
No toma un vehículo anterior cuando el cliente cambia de pieza.
"""

import re

from ..herramientas.catalogo import (
    EntradaConsultarStock, _cabeza_cacheada, _normalizar_cacheado, normalizar,
)
from ..inventario import inferir_anios, inferir_modelo, normalizar_modelo_cliente


def _pieza(texto: str) -> str:
    texto = re.sub(r"^\s*no[,\s]+(?=mejor\b)", "", texto, flags=re.I)
    texto = re.sub(r"^(?:mejor\s+)?(?:necesito|quiero|busco|dame|deme)\s+(?:mejor\s+)?", "", texto, flags=re.I)
    return re.sub(r"^(?:un|una|el|la)\s+", "", texto, flags=re.I).strip()


def _solo_modelo(texto: str) -> bool:
    modelo = inferir_modelo(texto)
    if not modelo:
        return False
    n = normalizar_modelo_cliente(texto).strip(" .,!¿?")
    n = re.sub(r"^(?:(?:es|un|una|el|la|hyundai|kia|chevrolet|renault)\s+)+", "", n)
    return n == normalizar_modelo_cliente(modelo)


def resolver_consulta_catalogo(texto: str, historial: list[dict], backend) -> EntradaConsultarStock | None:
    """Devuelve una lectura segura o deja continuar la conversación con IA."""
    texto = texto.strip()
    seleccion = re.sub(r"^(?:es\s+)?(?:este|esta)\s*[:\-]?\s+", "", texto, flags=re.I)
    seleccion = _pieza(seleccion)
    objetivo = normalizar(seleccion)
    if not objetivo:
        return None
    productos = backend.listar_productos()
    # El nombre completo también identifica productos con modelo desconocido
    # o columna vacía. No se heredan los filtros del repuesto anterior.
    if any(objetivo in (_normalizar_cacheado(p.name), _normalizar_cacheado(p.default_code)) for p in productos):
        return EntradaConsultarStock(consulta=seleccion)

    modelo = inferir_modelo(texto)
    if not modelo:
        return None

    if _solo_modelo(texto):
        if not historial or historial[-1].get('role') != 'assistant':
            return None
        pregunta = normalizar(historial[-1].get('content', ''))
        if '?' not in pregunta or not re.search(r"\b(modelo|vehiculo)\b", pregunta):
            return None
        anterior = next((m['content'] for m in reversed(historial)
                         if m.get('role') == 'user' and not _solo_modelo(m.get('content', ''))), '')
        # "tapizado para baúl" conserva BAÚL, que pertenece a la pieza.
        # Solo se quita el sufijo si nombra un vehículo o una marca.
        pieza = _pieza(anterior)
        partes = re.split(r"\s+para\s+", pieza, maxsplit=1, flags=re.I)
        if len(partes) == 2 and (inferir_modelo(partes[1]) or re.search(
            r"\b(kia|hyundai|chevrolet|renault|vehiculo|carro)\b", partes[1], re.I
        )):
            pieza = partes[0]
    else:
        # Solicitud completa: "bocel estribo para wingo". No intercepta
        # "dame 10 ...": eso requiere procesar una cantidad en el carrito.
        partes = re.split(r"\s+para\s+", seleccion, maxsplit=1, flags=re.I)
        if len(partes) != 2 or not inferir_modelo(partes[1]):
            return None
        if re.search(r"\b(?:y|o)\b", partes[1], re.I):
            return None
        pieza = partes[0]

    if re.search(r"\b(?:y|o|no)\b", pieza, re.I):
        return None
    cabeza = normalizar(pieza).split()[0] if pieza else ''
    if not cabeza or not any(_cabeza_cacheada(p.name) == cabeza for p in productos):
        return None
    desde, hasta = inferir_anios(texto)
    if desde != hasta:
        return None
    return EntradaConsultarStock(consulta=pieza, modelo=modelo, anio=desde)
