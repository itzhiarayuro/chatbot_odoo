export function Aviso({ texto }: { texto: string }) {
  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200 px-4 py-3 text-sm">
      {texto}
    </div>
  );
}

export function Cargando() {
  return <p className="text-sm text-muted">Cargando…</p>;
}

export function Esqueleto({ alto = "h-24" }: { alto?: string }) {
  return <div className={`tarjeta ${alto} animate-pulse`} />;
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
    <div className="tarjeta p-4">
      <div className="text-xs text-muted">{titulo}</div>
      <div className="text-2xl font-semibold mt-1 tabular-nums">{valor}</div>
      {sub && <div className="text-xs text-muted mt-1">{sub}</div>}
    </div>
  );
}

/** KPI destacado — fila superior del dashboard. */
export function Kpi({
  titulo,
  valor,
  sub,
  acento = false,
}: {
  titulo: string;
  valor: string | number;
  sub?: string;
  acento?: boolean;
}) {
  return (
    <div
      className="tarjeta p-5"
      style={acento ? { borderColor: "var(--accent)", background: "var(--accent-soft)" } : undefined}
    >
      <div className="text-xs uppercase tracking-wide text-muted">{titulo}</div>
      <div className="text-3xl font-bold mt-2 tabular-nums">{valor}</div>
      {sub && <div className="text-xs text-muted mt-1.5">{sub}</div>}
    </div>
  );
}

export function Panel({
  titulo,
  descripcion,
  children,
}: {
  titulo: string;
  descripcion?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="tarjeta p-5">
      <h2 className="text-sm font-semibold">{titulo}</h2>
      {descripcion && <p className="text-xs text-muted mt-0.5 mb-4">{descripcion}</p>}
      {!descripcion && <div className="mb-4" />}
      {children}
    </section>
  );
}
