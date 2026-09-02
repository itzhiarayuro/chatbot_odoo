"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useDatos } from "@/lib/useDatos";
import { Aviso, Cargando, Tarjeta } from "@/components/Estado";
import { etiquetaAtribucion, formatearMoneda } from "@/lib/formato";

export default function DashboardPage() {
  const [desde, setDesde] = useState("");
  const [hasta, setHasta] = useState("");

  const embudo = useDatos((url, token) => api.embudo(url, token, desde, hasta), [desde, hasta]);
  const atribucion = useDatos(
    (url, token) => api.atribucion(url, token, desde, hasta),
    [desde, hasta]
  );
  const crossSell = useDatos(
    (url, token) => api.crossSell(url, token, desde, hasta),
    [desde, hasta]
  );

  const error = embudo.error || atribucion.error || crossSell.error;

  return (
    <main className="mx-auto max-w-6xl w-full px-4 py-6 flex flex-col gap-8">
      <div>
        <h1 className="text-lg font-semibold">Dashboard</h1>
        <p className="text-sm text-neutral-500">
          No medimos cuántas conversaciones tuvo la IA. Medimos cuánto negocio generó,
          qué venta recuperó, qué venta incrementó y de dónde vino cada peso.
        </p>
      </div>

      <div className="flex gap-3 items-end text-sm">
        <label className="flex flex-col gap-1">
          Desde
          <input
            type="date"
            className="border border-neutral-300 dark:border-neutral-700 rounded px-2 py-1 bg-transparent"
            value={desde}
            onChange={(e) => setDesde(e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1">
          Hasta
          <input
            type="date"
            className="border border-neutral-300 dark:border-neutral-700 rounded px-2 py-1 bg-transparent"
            value={hasta}
            onChange={(e) => setHasta(e.target.value)}
          />
        </label>
      </div>

      {error && <Aviso texto={error} />}

      <section>
        <h2 className="text-sm font-medium text-neutral-500 mb-2">Embudo comercial</h2>
        {embudo.cargando ? (
          <Cargando />
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            <Tarjeta titulo="Conversaciones" valor={embudo.datos?.conversaciones ?? "—"} />
            <Tarjeta titulo="Cotizaciones" valor={embudo.datos?.cotizaciones ?? "—"} />
            <Tarjeta titulo="Pedidos" valor={embudo.datos?.pedidos ?? "—"} />
            <Tarjeta titulo="Pagos confirmados" valor={embudo.datos?.pagos_confirmados ?? "—"} />
            <Tarjeta titulo="Ventas" valor={embudo.datos?.ventas ?? "—"} />
            <Tarjeta titulo="Despachos" valor={embudo.datos?.despachos ?? "—"} />
          </div>
        )}
      </section>

      <section>
        <h2 className="text-sm font-medium text-neutral-500 mb-2">
          Atribución — de dónde vino la venta
        </h2>
        {atribucion.cargando ? (
          <Cargando />
        ) : (
          <div className="rounded-lg border border-neutral-200 dark:border-neutral-800 p-4">
            {!atribucion.datos || Object.keys(atribucion.datos.por_tipo).length === 0 ? (
              <p className="text-sm text-neutral-500">Sin ventas atribuidas todavía en este rango.</p>
            ) : (
              <div className="flex flex-col gap-2">
                {Object.entries(atribucion.datos.por_tipo)
                  .sort(([, a], [, b]) => b - a)
                  .map(([tipo, monto]) => {
                    const total = atribucion.datos!.total;
                    const pct = total > 0 ? (monto / total) * 100 : 0;
                    return (
                      <div key={tipo} className="flex items-center gap-3 text-sm">
                        <span className="w-44 shrink-0">{etiquetaAtribucion(tipo)}</span>
                        <div className="flex-1 h-2 bg-neutral-100 dark:bg-neutral-900 rounded">
                          <div
                            className="h-2 bg-blue-500 rounded"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="w-28 text-right tabular-nums">
                          {formatearMoneda(monto)}
                        </span>
                      </div>
                    );
                  })}
                <div className="text-right text-sm font-medium pt-2 border-t border-neutral-200 dark:border-neutral-800 mt-2">
                  Total: {formatearMoneda(atribucion.datos.total)}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      <section>
        <h2 className="text-sm font-medium text-neutral-500 mb-2">Venta cruzada</h2>
        {crossSell.cargando ? (
          <Cargando />
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Tarjeta titulo="Ofrecidas" valor={crossSell.datos?.ofrecidas ?? "—"} />
            <Tarjeta titulo="Aceptadas" valor={crossSell.datos?.aceptadas ?? "—"} />
            <Tarjeta
              titulo="Conversión"
              valor={crossSell.datos ? `${(crossSell.datos.conversion * 100).toFixed(0)}%` : "—"}
            />
            <Tarjeta
              titulo="Valor incremental"
              valor={crossSell.datos ? formatearMoneda(crossSell.datos.valor_incremental) : "—"}
            />
          </div>
        )}
      </section>
    </main>
  );
}
