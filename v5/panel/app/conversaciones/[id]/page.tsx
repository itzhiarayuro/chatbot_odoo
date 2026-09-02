"use client";

import { use } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useDatos } from "@/lib/useDatos";
import { Aviso, Cargando } from "@/components/Estado";
import { etiquetaAtribucion, etiquetaEvento, formatearFecha, formatearMoneda } from "@/lib/formato";

export default function ConversacionDetallePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const { datos, error, cargando } = useDatos((url, token) => api.conversacion(url, token, id), [id]);

  return (
    <main className="mx-auto max-w-4xl w-full px-4 py-6 flex flex-col gap-6">
      <div>
        <Link href="/conversaciones" className="text-sm text-neutral-500 hover:underline">
          ← Conversaciones
        </Link>
        <h1 className="text-lg font-semibold mt-1">Conversación {id}</h1>
      </div>

      {error && <Aviso texto={error} />}
      {cargando && <Cargando />}

      {datos && (
        <>
          <section className="rounded-lg border border-neutral-200 dark:border-neutral-800 p-4 text-sm grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <div className="text-xs text-neutral-500">Teléfono</div>
              <div className="tabular-nums">{datos.telefono || "—"}</div>
            </div>
            <div>
              <div className="text-xs text-neutral-500">Canal</div>
              <div className="capitalize">{datos.canal || "—"}</div>
            </div>
            <div>
              <div className="text-xs text-neutral-500">Cliente</div>
              <div>
                {datos.cliente_id ? (
                  <Link href={`/clientes/${encodeURIComponent(datos.cliente_id)}`} className="hover:underline">
                    {datos.cliente_id}
                  </Link>
                ) : (
                  "sin identificar"
                )}
              </div>
            </div>
            <div>
              <div className="text-xs text-neutral-500">Pedidos</div>
              <div>{datos.pedidos.join(", ") || "—"}</div>
            </div>
          </section>

          {datos.atribuciones.length > 0 && (
            <section>
              <h2 className="text-sm font-medium text-neutral-500 mb-2">
                Atribución de la venta
              </h2>
              <div className="rounded-lg border border-neutral-200 dark:border-neutral-800 divide-y divide-neutral-100 dark:divide-neutral-900">
                {datos.atribuciones.map((a, i) => (
                  <div key={i} className="px-4 py-3 flex items-center justify-between text-sm gap-4">
                    <div>
                      <div className="font-medium">{etiquetaAtribucion(a.tipo)}</div>
                      <div className="text-neutral-500">{a.motivo}</div>
                    </div>
                    <div className="tabular-nums font-medium whitespace-nowrap">
                      {formatearMoneda(a.monto)}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section>
            <h2 className="text-sm font-medium text-neutral-500 mb-2">
              Línea de tiempo ({datos.eventos.length} eventos)
            </h2>
            <ol className="flex flex-col gap-3">
              {datos.eventos.map((e) => (
                <li
                  key={e.evento_id}
                  className="rounded-lg border border-neutral-200 dark:border-neutral-800 p-3 text-sm"
                >
                  <div className="flex items-center justify-between gap-4">
                    <span className="font-medium">{etiquetaEvento(e.tipo)}</span>
                    <span className="text-xs text-neutral-500 whitespace-nowrap">
                      {formatearFecha(e.ocurrido_en)} · {e.actor}
                    </span>
                  </div>
                  {Object.keys(e.metadata).length > 0 && (
                    <pre className="mt-2 text-xs text-neutral-500 whitespace-pre-wrap break-words">
                      {JSON.stringify(e.metadata, null, 2)}
                    </pre>
                  )}
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </main>
  );
}
