"""Todos los switches del sistema, en un solo archivo.

Esta es la pieza que hace que el bot sea vendible: cambiar de canal, de backend,
de facturación o de proveedor de IA es cambiar una variable de entorno. Ningún
otro archivo lee `os.environ` directamente.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _txt(clave: str, defecto: str = "") -> str:
    return (os.getenv(clave) or defecto).strip()


def _bool(clave: str, defecto: bool = False) -> bool:
    crudo = _txt(clave)
    if not crudo:
        return defecto
    return crudo.lower() in ("1", "true", "si", "sí", "yes", "on")


def _num(clave: str, defecto: float) -> float:
    try:
        return float(_txt(clave) or defecto)
    except ValueError:
        return defecto


def _lista(clave: str, defecto: str = "") -> list[str]:
    return [p.strip() for p in (_txt(clave) or defecto).split(",") if p.strip()]


# ---------------------------------------------------------------------------
# Proveedores de IA
# ---------------------------------------------------------------------------
# Todos hablan el protocolo de OpenAI (/chat/completions), así que agregar uno
# nuevo es añadir una entrada acá y meterlo en IA_ORDEN. Nada más.

CATALOGO_PROVEEDORES: dict[str, dict[str, str]] = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        # llama-3.3-70b-versatile fue retirado por Groq (404 confirmado en
        # producción, todas las llamadas fallaban antes de rotar). gpt-oss-120b
        # sí existe, soporta tool-calling y ya está probado (mismo modelo que
        # usan groq_respaldo y cerebras).
        "modelo": "openai/gpt-oss-120b",
        "env_key": "GROQ_API_KEY",
    },
    "nvidia": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "modelo": "meta/llama-3.3-70b-instruct",
        "env_key": "NVIDIA_API_KEY",
    },
    "groq_respaldo": {
        "base_url": "https://api.groq.com/openai/v1",
        "modelo": "openai/gpt-oss-120b",
        "env_key": "GROQ_API_KEY",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        # OpenRouter retira modelos gratis con frecuencia — si este deja de
        # funcionar, ver modelos ":free" vigentes en https://openrouter.ai/models
        "modelo": "openai/gpt-oss-20b:free",
        "env_key": "OPENROUTER_API_KEY",
    },
    "cerebras": {
        "base_url": "https://api.cerebras.ai/v1",
        # llama-3.3-70b no existe en el catálogo de Cerebras (404 confirmado).
        # gpt-oss-120b sí, y soporta tool-calling — verificado en producción.
        "modelo": "gpt-oss-120b",
        "env_key": "CEREBRAS_API_KEY",
    },
}


@dataclass(frozen=True)
class ProveedorIA:
    nombre: str
    base_url: str
    modelo: str
    api_key: str

    @property
    def utilizable(self) -> bool:
        return bool(self.api_key)


def proveedores_ia() -> list[ProveedorIA]:
    """Devuelve los proveedores en orden de preferencia, ya con su llave.

    Se omiten los que no tengan llave configurada: así el mismo `.env` sirve
    para quien tiene tres proveedores y para quien solo tiene Groq.
    """
    salida: list[ProveedorIA] = []
    for nombre in _lista("IA_ORDEN", "groq,nvidia,groq_respaldo"):
        base = CATALOGO_PROVEEDORES.get(nombre)
        if not base:
            continue
        sufijo = nombre.upper()
        proveedor = ProveedorIA(
            nombre=nombre,
            base_url=_txt(f"{sufijo}_BASE_URL", base["base_url"]),
            modelo=_txt(f"{sufijo}_MODELO", base["modelo"]),
            api_key=_txt(base["env_key"]),
        )
        if proveedor.utilizable:
            salida.append(proveedor)
    return salida


# ---------------------------------------------------------------------------
# Configuración general
# ---------------------------------------------------------------------------


@dataclass
class Config:
    # --- switches principales -------------------------------------------------
    modo_simulado: bool = field(default_factory=lambda: _bool("MODO_SIMULADO", False))
    backend: str = field(default_factory=lambda: _txt("BACKEND", "sheets").lower())
    # Dónde se guardan los eventos del canal (trazabilidad y atribución).
    # Sheets no es opción: un log append-only revienta su cuota y no agrega.
    eventos: str = field(default_factory=lambda: _txt("EVENTOS", "memoria").lower())
    google_cloud_project: str = field(
        default_factory=lambda: _txt("GOOGLE_CLOUD_PROJECT", "")
    )
    # Vigilante (Fase 1 — solo detección): "apagado" no lee ni escribe nada.
    # "observa" corre las reglas y guarda incidentes, sin ejecutar ninguna
    # acción — la Capa 2 de remediación no existe todavía. NUNCA "auto" por
    # defecto: activar reintentos automáticos con umbrales sin calibrar
    # contra tráfico real genera una tormenta de reintentos, no la resuelve.
    vigilante_modo: str = field(
        default_factory=lambda: _txt("VIGILANTE_MODO", "apagado").lower()
    )
    # Bot de Telegram DEDICADO a las alertas del Vigilante (no el que habla
    # con clientes). A propósito por fuera de N8N_NOTIFICAR_URL: si n8n es
    # justo lo que está fallando (ver Regla.ENTREGA_FALLIDA_N8N), avisar por
    # el mismo camino roto no avisa nada. Se llama directo a la API de
    # Telegram — una dependencia menos entre el incidente y el aviso.
    vigilante_alerta_telegram_token: str = field(
        default_factory=lambda: _txt("VIGILANTE_ALERTA_TELEGRAM_TOKEN", "")
    )
    vigilante_alerta_telegram_chat_id: str = field(
        default_factory=lambda: _txt("VIGILANTE_ALERTA_TELEGRAM_CHAT_ID", "")
    )
    # Tope de la Capa 2: al llegar acá el circuito se abre y deja de alertar
    # automático hasta el próximo redeploy — más allá de esto, algo se está
    # cayendo en cadena y seguir avisando uno por uno ya no ayuda.
    vigilante_max_alertas_hora: int = field(
        default_factory=lambda: int(_num("VIGILANTE_MAX_ALERTAS_HORA", 5))
    )
    # Cuánto silencio corta una conversación y abre otra. Es para agrupar los
    # eventos de una misma gestión comercial — nada que ver con la ventana de
    # 24 h de WhatsApp (`whatsapp_ventana_horas`), que es una regla de Meta.
    conversacion_ventana_minutos: float = field(
        default_factory=lambda: _num("CONVERSACION_VENTANA_MINUTOS", 30)
    )
    canal: str = field(default_factory=lambda: _txt("CANAL", "telegram").lower())
    facturacion: str = field(default_factory=lambda: _txt("FACTURACION", "pdf").lower())
    logistica: str = field(default_factory=lambda: _txt("LOGISTICA", "simulada").lower())

    # --- negocio --------------------------------------------------------------
    negocio_nombre: str = field(
        default_factory=lambda: _txt("NEGOCIO_NOMBRE", "La Tienda Del Repuesto")
    )
    negocio_nit: str = field(default_factory=lambda: _txt("NEGOCIO_NIT", "900.000.000-0"))
    negocio_direccion: str = field(
        default_factory=lambda: _txt("NEGOCIO_DIRECCION", "Cra 45 #12-30, Bogotá")
    )
    negocio_telefono: str = field(default_factory=lambda: _txt("NEGOCIO_TELEFONO", ""))
    # Marcas que sí se venden. Si el cliente pide otra, el bot lo dice de una
    # vez sin buscar a ciegas.
    negocio_marcas: str = field(default_factory=lambda: _txt("NEGOCIO_MARCAS", ""))
    # Sinónimos para que la búsqueda no falle cuando el cliente dice el producto
    # distinto a como está escrito en el catálogo. Grupos separados por ";",
    # términos por ",". Si la consulta toca cualquier término del grupo, se
    # agregan los demás antes de buscar. El default está calibrado con el
    # catálogo Hyundai/Kia (p.ej. "HD" en los nombres = Hyundai; las pastillas
    # de freno están como "ANTIRUIDO ... PASTILLA", no "balata").
    negocio_sinonimos: str = field(
        default_factory=lambda: _txt(
            "NEGOCIO_SINONIMOS",
            "hyundai,hd;"
            "balata,balatas,pastilla,pastillas,antiruido;"
            "aceite,lubricante;"
            "refrigerante,liquido,anticongelante,coolant;"
            "amortiguador,amortiguadores,shock;"
            "delantero,del,delantera,adelante;"
            "trasero,tras,trasera,atras",
        )
    )
    # Datos que el bot puede responder sin herramientas (evitan que invente o
    # que dé vueltas). Todos vacíos por defecto = no se inyectan al prompt.
    negocio_zona_entrega: str = field(default_factory=lambda: _txt("NEGOCIO_ZONA_ENTREGA", ""))
    negocio_horario: str = field(default_factory=lambda: _txt("NEGOCIO_HORARIO", ""))
    negocio_tiempo_entrega: str = field(default_factory=lambda: _txt("NEGOCIO_TIEMPO_ENTREGA", ""))
    negocio_metodos_pago: str = field(default_factory=lambda: _txt("NEGOCIO_METODOS_PAGO", ""))
    negocio_envio: str = field(default_factory=lambda: _txt("NEGOCIO_ENVIO", ""))
    negocio_garantia: str = field(default_factory=lambda: _txt("NEGOCIO_GARANTIA", ""))
    negocio_nota: str = field(default_factory=lambda: _txt("NEGOCIO_NOTA", ""))
    moneda: str = field(default_factory=lambda: _txt("MONEDA", "$"))
    iva_pct: float = field(default_factory=lambda: _num("IVA_PCT", 0))
    factura_leyenda: str = field(
        default_factory=lambda: _txt(
            "FACTURA_LEYENDA",
            "Documento de soporte comercial. No es factura electrónica DIAN.",
        )
    )
    datos_pago: str = field(
        default_factory=lambda: _txt(
            "DATOS_PAGO", "Nequi 300 000 0000 a nombre de Refaccionaria de Autopartes"
        )
    )

    # --- vendedor -------------------------------------------------------------
    vendedor_destino: str = field(default_factory=lambda: _txt("VENDEDOR_DESTINO", ""))
    vendedor_canal: str = field(
        default_factory=lambda: _txt("VENDEDOR_CANAL", "").lower()
    )

    # --- pagos ----------------------------------------------------------------
    pago_autovalidar: bool = field(
        default_factory=lambda: _bool("PAGO_AUTOVALIDAR", True)
    )
    pago_leer_comprobante: bool = field(
        default_factory=lambda: _bool("PAGO_LEER_COMPROBANTE", False)
    )
    pago_modelo_vision: str = field(
        default_factory=lambda: _txt(
            "PAGO_MODELO_VISION", "meta-llama/llama-4-scout-17b-16e-instruct"
        )
    )
    pago_tolerancia: float = field(default_factory=lambda: _num("PAGO_TOLERANCIA", 0.02))

    # --- Wompi (pasarela: Nequi + PSE + Bancolombia) ---------------------------
    # PAGO=wompi activa el link de pago real (sandbox o producción según las
    # llaves); si no está seteado, sigue el flujo actual de foto+comprobante.
    pago: str = field(default_factory=lambda: _txt("PAGO", "comprobante").lower())
    wompi_public_key: str = field(default_factory=lambda: _txt("WOMPI_PUBLIC_KEY", ""))
    wompi_integrity_secret: str = field(
        default_factory=lambda: _txt("WOMPI_INTEGRITY_SECRET", "")
    )
    wompi_events_secret: str = field(
        default_factory=lambda: _txt("WOMPI_EVENTS_SECRET", "")
    )
    wompi_checkout_url: str = field(
        default_factory=lambda: _txt(
            "WOMPI_CHECKOUT_URL", "https://checkout.wompi.co/p/"
        )
    )

    # --- 2FA por correo (Fase 6) ------------------------------------------------
    # Gmail gratis (SMTP + app-password), no SMS de pago. Si no hay
    # credenciales, el código queda en el log y el flujo sigue sin bloquear
    # la demo — pero un pedido con correo en ficha SÍ exige el código.
    gmail_usuario: str = field(default_factory=lambda: _txt("GMAIL_USUARIO", ""))
    gmail_app_password: str = field(default_factory=lambda: _txt("GMAIL_APP_PASSWORD", ""))
    # 15 min, no 5: en WhatsApp/Telegram entre que el cliente confirma, abre
    # el link, paga y vuelve al chat se van varios minutos. Con 5 el código
    # vencía antes de que alcanzara a escribirlo — pasó en producción con un
    # pedido ya pagado de $6.5M.
    # Habeas Data (Ley 1581/2012, Colombia): modo del consentimiento inicial.
    # "explicito" (default) — el flujo original: bloquea hasta que el cliente
    # responda Acepto/No acepto a una pregunta directa.
    # "implicito" — se muestra un AVISO (no una pregunta) una sola vez; el
    # siguiente mensaje del cliente, sea cual sea, cuenta como haber
    # continuado la conversación y por tanto como autorización, salvo que
    # rechace explícitamente. Ver ADR-0001 y flujo.gate_consentimiento.
    #
    # Cualquier valor que no sea "implicito" cae al comportamiento explícito
    # — es la opción MÁS protectora, así que un typo en la env var no puede
    # aflojar el consentimiento por accidente (falla cerrado, mismo criterio
    # que _verificar_token).
    habeas_data_modo: str = field(
        default_factory=lambda: _txt("HABEAS_DATA_MODO", "explicito").lower()
    )
    otp_ttl_minutos: float = field(default_factory=lambda: _num("OTP_TTL_MINUTOS", 15))
    otp_max_intentos: int = field(default_factory=lambda: int(_num("OTP_MAX_INTENTOS", 3)))
    # Tope de códigos NUEVOS por pedido (el inicial + cada reenvío). Sin esto,
    # equivocarse o dejar vencer un código no cuesta nada: basta pedir otro,
    # con otros 3 intentos de adivinanza cada vez — intentos infinitos en la
    # práctica. Reportado en vivo: un cliente pidió 3 códigos seguidos.
    # Escape para el vendedor: con PAGO=wompi, /pagos/aprobar está cerrado por
    # defecto (el pago solo lo confirma el webhook firmado del banco). Si el
    # comercio de verdad necesita aprobar a mano —el cliente pagó en efectivo
    # en mostrador, por ejemplo— se habilita explícitamente y queda registrado
    # como evento. Nunca por defecto: con el token compartido con n8n, esto
    # facturaba y despachaba pedidos sin que Wompi hubiera cobrado un peso.
    permitir_aprobacion_manual: bool = field(
        default_factory=lambda: _bool("PERMITIR_APROBACION_MANUAL", False)
    )
    otp_max_reenvios: int = field(default_factory=lambda: int(_num("OTP_MAX_REENVIOS", 3)))

    # --- reservas con vencimiento (Fase 7) -------------------------------------
    reserva_ttl_horas: float = field(default_factory=lambda: _num("RESERVA_TTL_HORAS", 24))

    # --- cartera / crédito -------------------------------------------------------
    cartera_telefono: str = field(default_factory=lambda: _txt("CARTERA_TELEFONO", "555 55 55"))

    # --- flete (placeholder mientras no hay integración real con Odoo) --------
    flete_pct: float = field(default_factory=lambda: _num("FLETE_PCT", 3.0))

    # --- logística de demo ----------------------------------------------------
    demo_minutos_entrega: float = field(
        default_factory=lambda: _num("DEMO_MINUTOS_ENTREGA", 10)
    )
    origen_lat: float = field(default_factory=lambda: _num("ORIGEN_LAT", 4.648_620))
    origen_lng: float = field(default_factory=lambda: _num("ORIGEN_LNG", -74.062_300))
    destino_lat: float = field(default_factory=lambda: _num("DESTINO_LAT", 4.710_989))
    destino_lng: float = field(default_factory=lambda: _num("DESTINO_LNG", -74.072_092))
    transportadora: str = field(
        default_factory=lambda: _txt("TRANSPORTADORA", "Mensajería Express")
    )

    # --- proactivo ------------------------------------------------------------
    proactivo_activo: bool = field(default_factory=lambda: _bool("PROACTIVO_ACTIVO", True))
    proactivo_carrito_horas: float = field(
        default_factory=lambda: _num("PROACTIVO_CARRITO_HORAS", 2)
    )
    proactivo_cotizacion_horas: float = field(
        default_factory=lambda: _num("PROACTIVO_COTIZACION_HORAS", 24)
    )
    proactivo_max_por_cliente: int = field(
        default_factory=lambda: int(_num("PROACTIVO_MAX_POR_CLIENTE", 2))
    )
    # WhatsApp solo permite escribir libre dentro de 24 h desde el último mensaje
    # del cliente. Fuera de esa ventana hay que usar plantillas aprobadas por Meta.
    whatsapp_ventana_horas: float = field(
        default_factory=lambda: _num("WHATSAPP_VENTANA_HORAS", 24)
    )
    whatsapp_plantilla_seguimiento: str = field(
        default_factory=lambda: _txt("WHATSAPP_PLANTILLA_SEGUIMIENTO", "seguimiento_pedido")
    )

    # --- IA -------------------------------------------------------------------
    # Zona horaria del NEGOCIO. Los eventos se guardan en UTC (modelos.ahora),
    # pero el panel filtra por días calendario: sin esto, "hoy" en el panel
    # arranca a las 7 p.m. de ayer hora Colombia, y toda venta entre las 7 p.m.
    # y medianoche —el cierre del día— se contabiliza al día siguiente.
    zona_horaria: str = field(default_factory=lambda: _txt("ZONA_HORARIA", "America/Bogota"))
    ia_temperatura: float = field(default_factory=lambda: _num("IA_TEMPERATURA", 0.6))
    ia_max_tokens: int = field(default_factory=lambda: int(_num("IA_MAX_TOKENS", 900)))
    ia_timeout_s: float = field(default_factory=lambda: _num("IA_TIMEOUT_S", 30))
    # Techo de tiempo para TODA la rotación de proveedores, no por llamada.
    # El nodo HTTP de n8n que llama /chat (n8n/v2/01 — Canal de entrada.json)
    # espera como máximo 60s. Sin este techo, con varios proveedores en
    # IA_ORDEN cada uno puede agotar sus 30s completos (timeout, 429, 5xx)
    # antes de rotar, y el último intento sin herramientas recorre todos otra
    # vez: el peor caso supera con holgura los 60s de n8n. n8n se rinde y no
    # reenvía nada al cliente, aunque el bot sí termine componiendo una
    # respuesta — le llega tarde a nadie. 40s deja margen para el
    # procesamiento local (eventos, correctores de texto) antes de que la
    # respuesta salga del proceso.
    ia_presupuesto_total_s: float = field(
        default_factory=lambda: _num("IA_PRESUPUESTO_TOTAL_S", 40)
    )
    ia_max_iteraciones: int = field(
        default_factory=lambda: int(_num("IA_MAX_ITERACIONES", 6))
    )
    ia_turnos_memoria: int = field(
        default_factory=lambda: int(_num("IA_TURNOS_MEMORIA", 12))
    )
    ia_fallos_para_abrir: int = field(
        default_factory=lambda: int(_num("IA_FALLOS_PARA_ABRIR", 3))
    )
    ia_segundos_castigo: float = field(
        default_factory=lambda: _num("IA_SEGUNDOS_CASTIGO", 120)
    )

    # --- Google Sheets --------------------------------------------------------
    # SHEETS_DOCUMENTO_ID = el Sheet OPERATIVO nuevo de v5 (clientes de crédito,
    # condiciones, pedidos, carritos, envíos, consentimientos). NO es el de v4.
    sheets_documento_id: str = field(
        default_factory=lambda: _txt("SHEETS_DOCUMENTO_ID", "")
    )
    sheets_credenciales_json: str = field(
        default_factory=lambda: _txt("SHEETS_CREDENCIALES_JSON", "")
    )
    # Inventario en un Sheet APARTE (el que ya alimenta Odoo automáticamente).
    # Si se deja vacío, el inventario se lee del mismo SHEETS_DOCUMENTO_ID. El
    # bot trata este documento como solo-lectura: Odoo es el dueño del stock.
    sheets_inventario_documento_id: str = field(
        default_factory=lambda: _txt("SHEETS_INVENTARIO_DOCUMENTO_ID", "")
    )
    sheets_inventario_pestana: str = field(
        default_factory=lambda: _txt("SHEETS_INVENTARIO_PESTANA", "Stock_Real")
    )

    # --- Odoo (cuando el cliente compre el plan de pago) ----------------------
    odoo_url: str = field(default_factory=lambda: _txt("ODOO_URL", ""))
    odoo_db: str = field(default_factory=lambda: _txt("ODOO_DB", ""))
    odoo_usuario: str = field(default_factory=lambda: _txt("ODOO_USUARIO", ""))
    odoo_password: str = field(default_factory=lambda: _txt("ODOO_PASSWORD", ""))

    # --- facturación externa (Siigo, Alegra, Factus, el que tenga el cliente) --
    factura_externa_url: str = field(
        default_factory=lambda: _txt("FACTURA_EXTERNA_URL", "")
    )
    factura_externa_token: str = field(
        default_factory=lambda: _txt("FACTURA_EXTERNA_TOKEN", "")
    )

    # --- salida hacia n8n -----------------------------------------------------
    n8n_notificar_url: str = field(default_factory=lambda: _txt("N8N_NOTIFICAR_URL", ""))
    n8n_notificar_token: str = field(
        default_factory=lambda: _txt("N8N_NOTIFICAR_TOKEN", "")
    )
    api_token: str = field(default_factory=lambda: _txt("API_TOKEN", ""))
    # Token propio de /admin/config — separado de api_token a propósito: ese
    # token lo comparten n8n, el webhook de Odoo y el panel de pagos, y no
    # debería alcanzar para reescribir credenciales de pago.
    config_admin_token: str = field(
        default_factory=lambda: _txt("CONFIG_ADMIN_TOKEN", "")
    )
    # Token de SOLO LECTURA para /analitica/*, el que se le da a cada vendedor
    # que abre el panel comercial. Tiene que ser distinto de
    # config_admin_token: ese abre POST /admin/config/guardar, que reescribe
    # wompi_integrity_secret, wompi_events_secret y las credenciales de Odoo.
    # Dárselo a un vendedor —y encima guardarlo en localStorage de un origen
    # aparte, donde cualquier XSS o dependencia comprometida lo alcanza— es
    # entregar el control del cobro a cambio de ver métricas.
    # Vacío = se acepta config_admin_token, solo para no romper despliegues
    # existentes mientras se migra.
    analitica_token: str = field(
        default_factory=lambda: _txt("ANALITICA_TOKEN", "")
    )
    # Origen del panel comercial (React/Next, hosting aparte) para el que se
    # habilita CORS en /analitica/*. Vacío = CORS deshabilitado — /panel y
    # /admin/config no lo necesitan porque los sirve esta misma API.
    panel_analitica_origen: str = field(
        default_factory=lambda: _txt("PANEL_ANALITICA_ORIGEN", "")
    )

    def __post_init__(self) -> None:
        # En modo simulado nada externo debe intentar conectarse.
        if self.modo_simulado:
            self.backend = "memoria"
        else:
            self._aplicar_config_mutable()

    def _aplicar_config_mutable(self) -> None:
        """Odoo, Wompi y qué backend/pasarela está activo se pueden cambiar
        sin redeploy desde `/admin/config`, que los guarda en Secret Manager
        (ver `secretos.py`). Si no hay proyecto configurado, si el secreto
        no existe todavía, o si Secret Manager no responde, se sigue
        exactamente con lo que vino de las variables de entorno — nunca
        debe tumbar el arranque."""
        try:
            from .secretos import leer_config_mutable

            mutable = leer_config_mutable()
        except Exception:
            return
        for campo in (
            "backend", "odoo_url", "odoo_db", "odoo_usuario", "odoo_password",
            "pago", "wompi_public_key", "wompi_integrity_secret",
            "wompi_events_secret",
        ):
            valor = mutable.get(campo)
            if valor:
                setattr(self, campo, valor)

    @property
    def proveedores(self) -> list[ProveedorIA]:
        return proveedores_ia()


_config: Config | None = None


def obtener_config(recargar: bool = False) -> Config:
    """Config global. `recargar=True` la vuelve a leer del entorno (tests)."""
    global _config
    if _config is None or recargar:
        _config = Config()
    return _config
