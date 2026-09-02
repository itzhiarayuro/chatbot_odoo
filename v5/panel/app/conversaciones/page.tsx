"use client";

import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useDatos } from "@/lib/useDatos";
import { Aviso, Cargando } from "@/components/Estado";
import { formatearFecha } from "@/lib/formato";

export default function ConversacionesPage() {
  const [desde, setDesde] = useState("");
  const [hasta, setHasta] = useState("");
  const [soloConVenta, setSoloConVenta] = useState(false);

  const { datos, error, cargando } = useDatos(
    (url, token) => api.conversaciones(url, token, desde, hasta),
    [desde, hasta]
  );

  const filas = (datos ?? []).filter((c) => !soloConVenta || c.tiene_venta);

  return (
    <main className="mx-auto max-w-6xl w-full px-4 py-6 flex flex-col gap-4">
      <h1 className="text-lg font-semibold">Conversaciones</h1>

      <div className="flex flex-wrap gap-3 items-end text-sm">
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
        <label className="flex items-center gap-2 pb-1.5">
          <input
            type="checkbox"
            checked={soloConVenta}
            onChange={(e) => setSoloConVenta(e.target.checked)}
          />
          Solo con venta
        </label>
      </div>

      {error && <Aviso texto={error} />}
      {cargando && <Cargando />}

      {!cargando && !error && filas.length === 0 && (
        <p className="text-sm text-neutral-500">No hay conversaciones en este rango.</p>
      )}

      {!cargando && filas.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-neutral-200 dark:border-neutral-800">
          <table className="w-full text-sm">
            <thead className="bg-neutral-50 dark:bg-neutral-900 text-left text-neutral-500">
              <tr>
                <th className="px-3 py-2 font-medium">Último evento</th>
                <th className="px-3 py-2 font-medium">Teléfono</th>
                <th className="px-3 py-2 font-medium">Canal</th>
                <th className="px-3 py-2 font-medium">Cliente</th>
                <th className="px-3 py-2 font-medium">Pedido</th>
                <th className="px-3 py-2 font-medium">Venta</th>
                <th className="px-3 py-2 font-medium">Escalada</th>
              </tr>
            </thead>
            <tbody>
              {filas.map((c) => (
                <tr
                  key={c.conversacion_id}
                  className="border-t border-neutral-100 dark:border-neutral-900 hover:bg-neutral-50 dark:hover:bg-neutral-900"
                >
                  <td className="px-3 py-2">
                    <Link
                      href={`/conversaciones/${encodeURIComponent(c.conversacion_id)}`}
                      className="hover:underline"
                    >
                      {formatearFecha(c.ultimo_evento_en)}
                    </Link>
                  </td>
                  <td className="px-3 py-2 tabular-nums">{c.telefono || "—"}</td>
                  <td className="px-3 py-2 capitalize">{c.canal || "—"}</td>
                  <td className="px-3 py-2">{c.cliente_id || "sin identificar"}</td>
                  <td className="px-3 py-2">{c.pedidos.join(", ") || "—"}</td>
                  <td className="px-3 py-2">
                    {c.tiene_venta ? (
                      <span className="text-emerald-700 dark:text-emerald-400">Sí</span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="px-3 py-2">{c.escalada ? "Sí" : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
