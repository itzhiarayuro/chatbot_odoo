"use client";

import { use } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useDatos } from "@/lib/useDatos";
import { Aviso, Cargando, Tarjeta } from "@/components/Estado";
import { formatearFecha, formatearMoneda } from "@/lib/formato";

export default function ClienteDetallePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { datos, error, cargando } = useDatos((url, token) => api.cliente(url, token, id), [id]);

  return (
    <main className="mx-auto max-w-3xl w-full px-4 py-6 flex flex-col gap-6">
      <div>
        <Link href="/clientes" className="text-sm text-neutral-500 hover:underline">
          ← Clientes
        </Link>
        <h1 className="text-lg font-semibold mt-1">{datos?.nombre || id}</h1>
      </div>

      {error && <Aviso texto={error} />}
      {cargando && <Cargando />}

      {datos && (
        <>
          <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Tarjeta titulo="Pedidos" valor={datos.total_pedidos} />
            <Tarjeta titulo="Valor total" valor={formatearMoneda(datos.valor_total)} />
            <Tarjeta titulo="Tipo" valor={datos.tipo || "—"} />
            <Tarjeta
              titulo="Último pedido"
              valor={datos.ultimo_pedido_en ? formatearFecha(datos.ultimo_pedido_en) : "—"}
            />
          </section>

          <section>
            <h2 className="text-sm font-medium text-neutral-500 mb-2">Productos habituales</h2>
            {datos.productos_habituales.length === 0 ? (
              <p className="text-sm text-neutral-500">Sin historial de pedidos todavía.</p>
            ) : (
              <div className="rounded-lg border border-neutral-200 dark:border-neutral-800 divide-y divide-neutral-100 dark:divide-neutral-900">
                {datos.productos_habituales.map((p) => (
                  <div key={p.referencia} className="px-4 py-2 flex justify-between text-sm">
                    <span>{p.referencia}</span>
                    <span className="text-neutral-500">{p.veces} unidades compradas</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </main>
  );
}
