"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useDatos } from "@/lib/useDatos";
import { Aviso, Esqueleto, Kpi, Panel, Tarjeta } from "@/components/Estado";
import { AreaTendencia, BarrasTop, Donut, EmbudoBarras } from "@/components/graficas";
import { etiquetaAtribucion, formatearMoneda, formatearPct } from "@/lib/formato";

function isoHaceDias(dias: number): string {
  const d = new Date();
  d.setDate(d.getDate() - dias);
  return d.toISOString().slice(0, 10);
}

export default function DashboardPage() {
  const [desde, setDesde] = useState("");
  const [hasta, setHasta] = useState("");

  const embudo = useDatos((u, t) => api.embudo(u, t, desde, hasta), [desde, hasta]);
  const atribucion = useDatos((u, t) => api.atribucion(u, t, desde, hasta), [desde, hasta]);
  const crossSell = useDatos((u, t) => api.crossSell(u, t, desde, hasta), [desde, hasta]);
  const serie = useDatos((u, t) => api.serieDiaria(u, t, desde, hasta), [desde, hasta]);

  const error = embudo.error || atribucion.error || crossSell.error || serie.error;
  const cargando = embudo.cargando || atribucion.cargando || crossSell.cargando;

  const ventasCanal = atribucion.datos?.total ?? 0;
  const ventasCount = embudo.datos?.ventas ?? 0;
  const conversaciones = embudo.datos?.conversaciones ?? 0;
  const ticket = ventasCount > 0 ? ventasCanal / ventasCount : 0;
  const tasaCierre = conversaciones > 0 ? ventasCount / conversaciones : 0;

  const etapas = embudo.datos
    ? [
        { label: "Conversaciones", valor: embudo.datos.conversaciones },
        { label: "Cotizaciones", valor: embudo.datos.cotizaciones },
        { label: "Pedidos", valor: embudo.datos.pedidos },
        { label: "Pagos", valor: embudo.datos.pagos_confirmados },
        { label: "Ventas", valor: embudo.datos.ventas },
        { label: "Despachos", valor: embudo.datos.despachos },
      ]
    : [];

  const segmentos = atribucion.datos
    ? Object.entries(atribucion.datos.por_tipo)
        .map(([tipo, monto]) => ({ label: etiquetaAtribucion(tipo), valor: monto }))
        .sort((a, b) => b.valor - a.valor)
    : [];

  const preset = (dias: number | null) => {
    setHasta("");
    setDesde(dias === null ? "" : isoHaceDias(dias));
  };
  const activo = (dias: number | null) =>
    (dias === null && !desde) || (dias !== null && desde === isoHaceDias(dias));

  return (
    <main className="mx-auto max-w-6xl w-full px-4 py-6 flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold">Resultados del canal IA</h1>
        <p className="text-sm text-muted mt-1">
          No cuántas conversaciones tuvo el bot — cuánto negocio generó, qué venta
          recuperó, qué venta incrementó y de dónde vino cada peso.
        </p>
      </div>

      <div className="flex flex-wrap gap-3 items-end text-sm">
        <div className="flex gap-1">
          {[
            { l: "7 días", d: 7 },
            { l: "30 días", d: 30 },
            { l: "90 días", d: 90 },
            { l: "Todo", d: null as number | null },
          ].map((p) => (
            <button
              key={p.l}
              onClick={() => preset(p.d)}
              className={`px-3 py-1.5 rounded-md border text-xs ${
                activo(p.d)
                  ? "bg-accent text-white border-transparent"
                  : "border-borde text-muted hover:text-foreground"
              }`}
              style={activo(p.d) ? { background: "var(--accent)" } : undefined}
            >
              {p.l}
            </button>
          ))}
        </div>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Desde
          <input
            type="date"
            className="border border-borde rounded px-2 py-1 bg-transparent text-foreground"
            value={desde}
            onChange={(e) => setDesde(e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Hasta
          <input
            type="date"
            className="border border-borde rounded px-2 py-1 bg-transparent text-foreground"
            value={hasta}
            onChange={(e) => setHasta(e.target.value)}
          />
        </label>
      </div>

      {error && <Aviso texto={error} />}

      {/* KPIs */}
      {cargando ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[0, 1, 2, 3].map((i) => (
            <Esqueleto key={i} alto="h-28" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <Kpi
            titulo="Ventas del canal"
            valor={formatearMoneda(ventasCanal)}
            sub={`${ventasCount} ventas confirmadas`}
            acento
          />
          <Kpi
            titulo="Ticket promedio"
            valor={formatearMoneda(ticket)}
            sub="por venta atribuida"
          />
          <Kpi
            titulo="Cierre conversación → venta"
            valor={formatearPct(tasaCierre, 1)}
            sub={`${conversaciones} conversaciones`}
          />
          <Kpi
            titulo="Venta incremental"
            valor={formatearMoneda(crossSell.datos?.valor_incremental ?? 0)}
            sub={`venta cruzada · ${formatearPct(crossSell.datos?.conversion ?? 0)} aceptación`}
          />
        </div>
      )}

      {/* Tendencia */}
      <Panel
        titulo="Ventas del canal por día"
        descripcion="Monto atribuido al canal IA, día a día."
      >
        {serie.cargando ? <Esqueleto alto="h-56" /> : <AreaTendencia puntos={serie.datos ?? []} />}
      </Panel>

      {/* Embudo + Atribución */}
      <div className="grid lg:grid-cols-2 gap-6">
        <Panel titulo="Embudo comercial" descripcion="Cuánto avanza cada conversación.">
          {embudo.cargando ? <Esqueleto alto="h-56" /> : <EmbudoBarras etapas={etapas} />}
        </Panel>
        <Panel titulo="De dónde vino la venta" descripcion="Atribución del monto vendido.">
          {atribucion.cargando ? (
            <Esqueleto alto="h-56" />
          ) : (
            <Donut
              segmentos={segmentos}
              centroTitulo="Total"
              centroValor={formatearMoneda(ventasCanal)}
            />
          )}
        </Panel>
      </div>

      {/* Venta cruzada */}
      <Panel titulo="Venta cruzada" descripcion="Sugerencias del bot y cuánto se convierten.">
        <div className="grid sm:grid-cols-4 gap-3 mb-5">
          <Tarjeta titulo="Ofrecidas" valor={crossSell.datos?.ofrecidas ?? "—"} />
          <Tarjeta titulo="Aceptadas" valor={crossSell.datos?.aceptadas ?? "—"} />
          <Tarjeta
            titulo="Conversión"
            valor={crossSell.datos ? formatearPct(crossSell.datos.conversion) : "—"}
          />
          <Tarjeta
            titulo="Valor incremental"
            valor={crossSell.datos ? formatearMoneda(crossSell.datos.valor_incremental) : "—"}
          />
        </div>
        <h3 className="text-xs font-medium text-muted mb-2">Referencias más sugeridas</h3>
        <BarrasTop
          items={(crossSell.datos?.top_ofrecidas ?? []).map(([label, valor]) => ({ label, valor }))}
        />
      </Panel>
    </main>
  );
}
