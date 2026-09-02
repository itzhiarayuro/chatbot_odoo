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
    <header className="border-b border-neutral-200 dark:border-neutral-800">
      <div className="mx-auto max-w-6xl px-4 py-3 flex flex-wrap items-center gap-4">
        <span className="font-semibold text-sm tracking-tight whitespace-nowrap">
          Canal comercial IA
        </span>
        <nav className="flex gap-4 text-sm">
          {ENLACES.map((e) => (
            <Link
              key={e.href}
              href={e.href}
              className={
                pathname === e.href
                  ? "font-medium underline underline-offset-4"
                  : "text-neutral-500 hover:text-neutral-900 dark:hover:text-neutral-100"
              }
            >
              {e.etiqueta}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2 text-xs">
          <input
            className="border border-neutral-300 dark:border-neutral-700 rounded px-2 py-1 w-56 bg-transparent"
            placeholder="URL de la API (ej. http://localhost:8080)"
            value={listo ? apiUrl : ""}
            onChange={(e) => setApiUrl(e.target.value)}
          />
          <input
            className="border border-neutral-300 dark:border-neutral-700 rounded px-2 py-1 w-44 bg-transparent"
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
