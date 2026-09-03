"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useConexion } from "@/lib/conexion";

const ENLACES = [
  { href: "/", etiqueta: "Dashboard" },
  { href: "/conversaciones", etiqueta: "Conversaciones" },
  { href: "/clientes", etiqueta: "Clientes" },
];

export function Nav() {
  const pathname = usePathname();
  const { apiUrl, token, setApiUrl, setToken, listo } = useConexion();

  return (
    <header className="border-b border-borde bg-surface">
      <div className="mx-auto max-w-6xl px-4 py-3 flex flex-wrap items-center gap-4">
        <span className="flex items-center gap-2 font-semibold text-sm tracking-tight whitespace-nowrap">
          <span
            className="inline-flex items-center justify-center w-6 h-6 rounded-md text-white text-xs font-bold"
            style={{ background: "var(--accent)" }}
          >
            TR
          </span>
          La Tienda Del Repuesto
          <span className="text-muted font-normal">· Canal IA</span>
        </span>
        <nav className="flex gap-4 text-sm">
          {ENLACES.map((e) => (
            <Link
              key={e.href}
              href={e.href}
              className={
                pathname === e.href
                  ? "font-medium underline underline-offset-4"
                  : "text-muted hover:text-foreground"
              }
            >
              {e.etiqueta}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2 text-xs">
          <input
            className="border border-borde rounded px-2 py-1 w-56 bg-transparent text-foreground"
            placeholder="URL de la API (ej. http://localhost:8080)"
            value={listo ? apiUrl : ""}
            onChange={(e) => setApiUrl(e.target.value)}
          />
          <input
            className="border border-borde rounded px-2 py-1 w-44 bg-transparent text-foreground"
            placeholder="Token (CONFIG_ADMIN_TOKEN)"
            type="password"
            value={listo ? token : ""}
            onChange={(e) => setToken(e.target.value)}
          />
        </div>
      </div>
    </header>
  );
}
