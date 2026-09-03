// Cliente de la API /analitica/* (v5/api/main.py + v5/api/eventos/lecturas.py).
// Los tipos reflejan exactamente lo que devuelve el backend — si un endpoint
// cambia de forma allá, este archivo es lo único que hay que tocar acá.

export type Embudo = {
  conversaciones: number;
  cotizaciones: number;
  pedidos: number;
  pagos_confirmados: number;
  ventas: number;
  despachos: number;
};

export type AtribucionAgregada = {
  total: number;
  por_tipo: Record<string, number>;
};

export type CrossSell = {
  ofrecidas: number;
  aceptadas: number;
  conversion: number;
  valor_incremental: number;
  top_ofrecidas: [string, number][];
};

export type PuntoSerie = {
  fecha: string;
  ventas_monto: number;
  pedidos: number;
  conversaciones: number;
};

export type ConversacionResumen = {
  conversacion_id: string;
  telefono: string;
  canal: string;
  cliente_id: string;
  iniciada_en: string;
  ultimo_evento_en: string;
  tiene_pedido: boolean;
  tiene_venta: boolean;
  escalada: boolean;
  pedidos: string[];
};

export type EventoDetalle = {
  evento_id: string;
  tipo: string;
  ocurrido_en: string;
  actor: string;
  pedido_id: string;
  metadata: Record<string, unknown>;
};

export type AtribucionDetalle = {
  tipo: string;
  monto: number;
  motivo: string;
  pedido_id: string;
};

export type ConversacionDetalle = {
  conversacion_id: string;
  cliente_id: string;
  telefono: string;
  canal: string;
  pedidos: string[];
  eventos: EventoDetalle[];
  atribuciones: AtribucionDetalle[];
};

export type ClienteDetalle = {
  cliente_id: string;
  nombre: string;
  telefono: string;
  canal: string;
  tipo: string;
  total_pedidos: number;
  valor_total: number;
  productos_habituales: { referencia: string; veces: number }[];
  ultimo_pedido_en: string | null;
};

export class ErrorApi extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function pedir<T>(
  apiUrl: string,
  token: string,
  path: string,
  params?: Record<string, string | undefined>
): Promise<T> {
  if (!apiUrl) throw new ErrorApi(0, "Falta la URL de la API (arriba, en la barra superior).");
  if (!token) throw new ErrorApi(0, "Falta el token (CONFIG_ADMIN_TOKEN, arriba en la barra superior).");

  const url = new URL(path, apiUrl);
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v) url.searchParams.set(k, v);
    }
  }
  const res = await fetch(url.toString(), { headers: { "x-api-key": token } });
  if (!res.ok) {
    let detalle = "";
    try {
      const cuerpo = await res.json();
      detalle = cuerpo.detail || cuerpo.detalle || "";
    } catch {
      // el cuerpo no era JSON — se usa el mensaje genérico
    }
    if (res.status === 401) {
      throw new ErrorApi(401, "Token inválido o no configurado.");
    }
    throw new ErrorApi(res.status, detalle || `Error ${res.status} consultando ${path}`);
  }
  return res.json();
}

export const api = {
  embudo: (apiUrl: string, token: string, desde?: string, hasta?: string) =>
    pedir<Embudo>(apiUrl, token, "/analitica/embudo", { desde, hasta }),
  atribucion: (apiUrl: string, token: string, desde?: string, hasta?: string) =>
    pedir<AtribucionAgregada>(apiUrl, token, "/analitica/atribucion", { desde, hasta }),
  crossSell: (apiUrl: string, token: string, desde?: string, hasta?: string) =>
    pedir<CrossSell>(apiUrl, token, "/analitica/cross-sell", { desde, hasta }),
  serieDiaria: (apiUrl: string, token: string, desde?: string, hasta?: string) =>
    pedir<PuntoSerie[]>(apiUrl, token, "/analitica/serie-diaria", { desde, hasta }),
  conversaciones: (apiUrl: string, token: string, desde?: string, hasta?: string) =>
    pedir<ConversacionResumen[]>(apiUrl, token, "/analitica/conversaciones", { desde, hasta }),
  conversacion: (apiUrl: string, token: string, id: string) =>
    pedir<ConversacionDetalle>(apiUrl, token, `/analitica/conversaciones/${encodeURIComponent(id)}`),
  cliente: (apiUrl: string, token: string, id: string) =>
    pedir<ClienteDetalle>(apiUrl, token, `/analitica/clientes/${encodeURIComponent(id)}`),
};
