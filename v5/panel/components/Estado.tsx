export function Aviso({ texto }: { texto: string }) {
  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200 px-4 py-3 text-sm">
      {texto}
    </div>
  );
}

export function Cargando() {
  return <p className="text-sm text-neutral-500">Cargando…</p>;
}

export function Tarjeta({
  titulo,
  valor,
  sub,
}: {
  titulo: string;
  valor: string | number;
  sub?: string;
}) {
  return (
    <div className="rounded-lg border border-neutral-200 dark:border-neutral-800 p-4">
      <div className="text-xs text-neutral-500">{titulo}</div>
      <div className="text-2xl font-semibold mt-1 tabular-nums">{valor}</div>
      {sub && <div className="text-xs text-neutral-500 mt-1">{sub}</div>}
    </div>
  );
}
