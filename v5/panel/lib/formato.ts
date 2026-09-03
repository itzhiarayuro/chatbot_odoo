export function formatearMoneda(valor: number): string {
  return "$" + Math.round(valor).toLocaleString("es-CO");
}

/** Compacta para ejes de gráfica: $1,2M, $850k, $0. */
export function formatearMonedaCorta(valor: number): string {
  const n = Math.round(valor);
  if (n >= 1_000_000) return "$" + (n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1).replace(".", ",") + "M";
  if (n >= 1_000) return "$" + Math.round(n / 1_000) + "k";
  return "$" + n;
}

export function formatearPct(fraccion: number, decimales = 0): string {
  return (fraccion * 100).toFixed(decimales).replace(".", ",") + "%";
}

/** "1 sep" — para el eje X de la tendencia. */
export function formatearDiaCorto(iso: string): string {
  try {
    return new Date(iso + "T12:00:00").toLocaleDateString("es-CO", {
      day: "numeric",
      month: "short",
    });
  } catch {
    return iso;
  }
}

export function formatearFecha(iso: string): string {
  try {
    return new Date(iso).toLocaleString("es-CO", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

const ETIQUETAS_ATRIBUCION: Record<string, string> = {
  VENTA_DIRECTA_IA: "Venta directa",
  CROSS_SELL_IA: "Venta cruzada",
  RECOMPRA_IA: "Recompra",
  RECUPERACION_IA: "Recuperación",
  CAMPANA_IA: "Campaña",
  IA_CERRADA_POR_HUMANO: "IA → cerrada por humano",
  HUMANO_CERRADA_POR_IA: "Humano → cerrada por IA",
  ORGANICA: "Orgánica",
  DESCONOCIDA: "Sin clasificar",
};

export function etiquetaAtribucion(tipo: string): string {
  return ETIQUETAS_ATRIBUCION[tipo] ?? tipo;
}

const ETIQUETAS_EVENTO: Record<string, string> = {
  CONVERSACION_INICIADA: "Conversación iniciada",
  MENSAJE_RECIBIDO: "Mensaje del cliente",
  RESPUESTA_ENVIADA: "Respuesta del bot",
  CONSENTIMIENTO_ACEPTADO: "Habeas Data aceptado",
  CONSENTIMIENTO_RECHAZADO: "Habeas Data rechazado",
  CLIENTE_IDENTIFICADO: "Cliente identificado",
  KYC_SUPERADO: "Verificación de seguridad superada",
  KYC_FALLIDO: "Verificación de seguridad fallida",
  PRODUCTO_BUSCADO: "Búsqueda de producto",
  PRODUCTO_ENCONTRADO: "Producto encontrado",
  PRODUCTO_SIN_RESULTADO: "Sin resultado en el catálogo",
  SUSTITUCION_OFRECIDA: "Sustitución de línea propia ofrecida",
  CROSS_SELL_OFRECIDO: "Sugerencia ofrecida",
  CARRITO_ACTUALIZADO: "Carrito actualizado",
  COTIZACION_GENERADA: "Cotización generada",
  PEDIDO_CREADO: "Pedido creado",
  PEDIDO_RECHAZADO_POR_CUPO: "Pedido rechazado (cupo)",
  PEDIDO_RECHAZADO_POR_STOCK: "Pedido rechazado (stock)",
  PAGO_LINK_GENERADO: "Link de pago generado",
  PAGO_CONFIRMADO: "Pago confirmado",
  PAGO_PARCIAL: "Abono parcial recibido",
  PAGO_RECHAZADO: "Pago rechazado",
  SOBREPAGO_DETECTADO: "Sobrepago detectado",
  VENTA_CONFIRMADA: "Venta confirmada",
  FACTURA_EMITIDA: "Factura emitida",
  DESPACHO_LIBERADO: "Despacho liberado",
  RESERVA_EXPIRADA: "Reserva expirada",
  ESCALAMIENTO_HUMANO: "Escalado a un humano",
};

export function etiquetaEvento(tipo: string): string {
  return ETIQUETAS_EVENTO[tipo] ?? tipo;
}
