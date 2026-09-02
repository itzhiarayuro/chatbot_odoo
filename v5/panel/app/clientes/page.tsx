"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";

export default function ClientesPage() {
  const [idCliente, setIdCliente] = useState("");
  const router = useRouter();

  function buscar(e: FormEvent) {
    e.preventDefault();
    if (idCliente.trim()) {
      router.push(`/clientes/${encodeURIComponent(idCliente.trim())}`);
    }
  }

  return (
    <main className="mx-auto max-w-2xl w-full px-4 py-6 flex flex-col gap-4">
      <h1 className="text-lg font-semibold">Clientes</h1>
      <p className="text-sm text-neutral-500">
        Busca por el ID de cliente (el mismo que usa la ficha de seguridad / KYC).
      </p>
      <form onSubmit={buscar} className="flex gap-2">
        <input
          className="flex-1 border border-neutral-300 dark:border-neutral-700 rounded px-3 py-2 text-sm bg-transparent"
          placeholder="Ej. CLI-000001"
          value={idCliente}
          onChange={(e) => setIdCliente(e.target.value)}
        />
        <button
          type="submit"
          className="px-4 py-2 rounded text-sm font-medium bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900"
        >
          Ver
        </button>
      </form>
    </main>
  );
}
