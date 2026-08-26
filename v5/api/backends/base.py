"""La interfaz que hace posible el switch a Odoo.

Todo el negocio habla contra `Backend`. Hoy detrás hay una hoja de Google;
mañana, con `BACKEND=odoo`, hay un Odoo de pago. Ningún otro archivo cambia.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from ..modelos import (
    Carrito,
    Cliente,
    CondicionesComerciales,
    Consentimiento,
    Envio,
    FichaCliente,
    PagoParcial,
    Pedido,
    PerfilCliente,
    Producto,
    TipoDocumento,
)


class Backend(ABC):
    """Contrato mínimo que cualquier almacén debe cumplir."""

    nombre: str = "base"

    # --- catálogo -------------------------------------------------------------
    @abstractmethod
    def listar_productos(self) -> list[Producto]: ...

    @abstractmethod
    def reemplazar_productos(self, productos: list[Producto]) -> int:
        """Sustituye el catálogo completo. Lo usa el sync de stock desde Odoo."""

    def refrescar_cache(self) -> None:
        """Mantenimiento opcional: releer del almacén lo que valga la pena tener
        caliente en memoria (el catálogo). Los backends con lectura lenta
        (Sheets) la implementan; los de memoria no la necesitan — no-op."""

    def reiniciar_conversaciones(self) -> dict[str, int]:
        """Borra el estado de CONVERSACIÓN (clientes en curso, consentimientos,
        carritos, pedidos, envíos, perfiles, pagos parciales) para arrancar una
        demo desde cero. NUNCA toca catálogo (Stock_Real) ni la base de clientes
        con crédito/KYC (Clientes_Seguridad, Condiciones_Comerciales) — eso es
        dato de negocio, no algo que se "reinicie". No-op por defecto (memoria
        ya se reinicia sola con cada despliegue/reinicio del proceso)."""
        return {}

    # --- clientes -------------------------------------------------------------
    @abstractmethod
    def listar_clientes(self) -> list[Cliente]: ...

    @abstractmethod
    def guardar_cliente(self, cliente: Cliente) -> None: ...

    def obtener_cliente_por_telefono(self, telefono: str) -> Cliente | None:
        telefono = (telefono or "").strip()
        if not telefono:
            return None
        for c in self.listar_clientes():
            if c.telefono == telefono:
                return c
        return None

    def obtener_cliente_por_chat(self, canal: str, chat_id: str) -> Cliente | None:
        chat_id = str(chat_id or "").strip()
        if not chat_id:
            return None
        for c in self.listar_clientes():
            if c.chat_id == chat_id and c.canal == canal:
                return c
        return None

    # --- fichas de seguridad / consentimiento / perfil (v5) -------------------
    def listar_fichas(self) -> list[FichaCliente]:
        return []

    def guardar_ficha(self, ficha: FichaCliente) -> None:
        raise NotImplementedError

    def obtener_ficha_por_celular(self, celular: str) -> FichaCliente | None:
        celular = re.sub(r"\D", "", celular or "")
        if not celular:
            return None
        for f in self.listar_fichas():
            if re.sub(r"\D", "", f.celular) == celular:
                return f
        return None

    def obtener_ficha_por_nit(self, nit: str) -> FichaCliente | None:
        """Ficha cuyo número de documento coincide (comparando solo dígitos,
        sin el de verificación). Es lo que permite, en la demo por Telegram, que
        desde un mismo número el usuario 'sea' distintos clientes según el
        número que escriba; en producción por WhatsApp el número ya identifica
        al cliente.

        Devuelve la PRIMERA coincidencia — úsalo solo cuando ya se sabe que hay
        como mucho una (p.ej. validando el propio NIT ya cargado). Para buscar
        por un número suelto, sin saber aún de cuál cliente es, usa
        `obtener_ficha_por_numero_y_tipo`: el mismo número puede pertenecer a
        la cédula de un cliente y al NIT de otro."""
        objetivo = re.sub(r"\D", "", nit or "")
        if not objetivo:
            return None
        for f in self.listar_fichas():
            if re.sub(r"\D", "", f.nit) == objetivo:
                return f
        return None

    def obtener_ficha_por_numero_y_tipo(
        self, numero: str, tipo: TipoDocumento | None
    ) -> FichaCliente | None:
        """Ficha cuyo número Y tipo de documento coinciden exactamente.
        Cédula y NIT son identificadores independientes (en Colombia el NIT
        de una persona natural suele ser su propia cédula + dígito de
        verificación), así que el mismo número puede legítimamente pertenecer
        a dos clientes distintos — uno registrado por cédula, otro por NIT.
        Por eso el bot pregunta el tipo ANTES de pedir el número: con los dos
        datos, la búsqueda nunca es ambigua."""
        if tipo is None:
            return None
        objetivo = re.sub(r"\D", "", numero or "")
        if not objetivo:
            return None
        for f in self.listar_fichas():
            if re.sub(r"\D", "", f.nit) == objetivo and f.tipo_documento == tipo:
                return f
        return None

    def obtener_ficha_por_nombre(self, nombre: str) -> FichaCliente | None:
        from difflib import SequenceMatcher

        objetivo = (nombre or "").strip().lower()
        if not objetivo:
            return None
        mejor: FichaCliente | None = None
        puntaje = 0.0
        for f in self.listar_fichas():
            cand = (f.nombre or "").strip().lower()
            if not cand:
                continue
            if objetivo in cand or cand in objetivo:
                return f
            p = SequenceMatcher(None, objetivo, cand).ratio()
            if p > puntaje:
                puntaje, mejor = p, f
        return mejor if puntaje >= 0.72 else None

    def siguiente_id_cliente(self) -> str:
        return self.siguiente_consecutivo(
            "CLI", [f.id_cliente for f in self.listar_fichas()]
        )

    def listar_consentimientos(self) -> list[Consentimiento]:
        return []

    def guardar_consentimiento(self, registro: Consentimiento) -> None:
        raise NotImplementedError

    def listar_perfiles(self) -> list[PerfilCliente]:
        return []

    def guardar_perfil(self, perfil: PerfilCliente) -> None:
        raise NotImplementedError

    # --- condiciones comerciales (precio especial + bodega por cliente) --------
    def listar_condiciones(self) -> list[CondicionesComerciales]:
        """Por defecto ninguna: todos pagan precio de lista y se asigna bodega
        por dirección. Los backends que sí las guardan sobreescriben esto."""
        return []

    def obtener_condiciones(self, id_cliente: str) -> CondicionesComerciales | None:
        if not id_cliente:
            return None
        for c in self.listar_condiciones():
            if c.id_cliente == id_cliente:
                return c
        return None

    # --- pagos parciales (Fase 7) -----------------------------------------------
    def listar_pagos_parciales(self, pedido_id: str) -> list[PagoParcial]:
        return []

    def guardar_pago_parcial(self, registro: PagoParcial) -> None:
        raise NotImplementedError

    # --- carrito --------------------------------------------------------------
    @abstractmethod
    def leer_carrito(self, telefono: str) -> Carrito: ...

    @abstractmethod
    def escribir_carrito(self, carrito: Carrito) -> None:
        """Guarda el carrito completo del cliente (reemplaza lo que hubiera)."""

    # --- pedidos --------------------------------------------------------------
    @abstractmethod
    def listar_pedidos(self, telefono: str | None = None) -> list[Pedido]: ...

    @abstractmethod
    def guardar_pedido(self, pedido: Pedido) -> None:
        """Crea o actualiza según exista `pedido_id`."""

    def obtener_pedido(self, pedido_id: str) -> Pedido | None:
        for p in self.listar_pedidos():
            if p.pedido_id == pedido_id:
                return p
        return None

    # --- envíos ---------------------------------------------------------------
    @abstractmethod
    def listar_envios(self, telefono: str | None = None) -> list[Envio]: ...

    @abstractmethod
    def guardar_envio(self, envio: Envio) -> None: ...

    def obtener_envio(self, pedido_id: str) -> Envio | None:
        for e in self.listar_envios():
            if e.pedido_id == pedido_id:
                return e
        return None

    # --- utilidades comunes ---------------------------------------------------
    def siguiente_consecutivo(self, prefijo: str, existentes: list[str]) -> str:
        """Numeración legible y continua: PED-000001, FAC-000001…"""
        mayor = 0
        for valor in existentes:
            texto = str(valor or "")
            if not texto.startswith(prefijo):
                continue
            cola = texto[len(prefijo) :].lstrip("-")
            if cola.isdigit():
                mayor = max(mayor, int(cola))
        return f"{prefijo}-{mayor + 1:06d}"
