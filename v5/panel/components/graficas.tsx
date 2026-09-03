"use client";

// Gráficas en SVG a mano — sin librerías. El panel mantiene package.json
// mínimo a propósito (ver README) y así el tema claro/oscuro y el formato en
// pesos quedan bajo control total.

import { useId } from "react";
import {
  formatearDiaCorto,
  formatearMoneda,
  formatearMonedaCorta,
  formatearPct,
} from "@/lib/formato";
import type { PuntoSerie } from "@/lib/api";

export const PALETA = [
  "#1f6feb",
  "#12805c",
  "#b5540a",
  "#7c3aed",
  "#0e7490",
  "#be123c",
  "#4d7c0f",
  "#a16207",
  "#9333ea",
];

function VacioGrafica({ texto }: { texto: string }) {
  return (
    <div className="flex items-center justify-center h-40 text-sm text-muted">
      {texto}
    </div>
  );
}

/* ---------- Tendencia de ventas (área) ---------- */

export function AreaTendencia({ puntos }: { puntos: PuntoSerie[] }) {
  const gradId = useId();
  if (!puntos || puntos.length === 0) {
    return <VacioGrafica texto="Sin ventas en este rango todavía." />;
  }

  const w = 760;
  const h = 240;
  const m = { top: 16, right: 16, bottom: 28, left: 56 };
  const iw = w - m.left - m.right;
  const ih = h - m.top - m.bottom;

  const max = Math.max(1, ...puntos.map((p) => p.ventas_monto));
  const x = (i: number) =>
    m.left + (puntos.length === 1 ? iw / 2 : (i / (puntos.length - 1)) * iw);
  const y = (v: number) => m.top + ih - (v / max) * ih;

  const linea = puntos.map((p, i) => `${i === 0 ? "M" : "L"}${x(i)},${y(p.ventas_monto)}`).join(" ");
  const area = `${linea} L${x(puntos.length - 1)},${m.top + ih} L${x(0)},${m.top + ih} Z`;

  const ticksY = [0, 0.5, 1].map((f) => f * max);
  const pasoX = Math.ceil(puntos.length / 6);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full" role="img" aria-label="Ventas del canal por día">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={PALETA[0]} stopOpacity="0.28" />
          <stop offset="100%" stopColor={PALETA[0]} stopOpacity="0.02" />
        </linearGradient>
      </defs>

      {ticksY.map((t, i) => (
        <g key={i}>
          <line
            x1={m.left}
            x2={w - m.right}
            y1={y(t)}
            y2={y(t)}
            stroke="var(--border)"
            strokeDasharray={i === 0 ? "0" : "3 3"}
          />
          <text x={m.left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted)">
            {formatearMonedaCorta(t)}
          </text>
        </g>
      ))}

      <path d={area} fill={`url(#${gradId})`} />
      <path d={linea} fill="none" stroke={PALETA[0]} strokeWidth="2.5" strokeLinejoin="round" />

      {puntos.map((p, i) => (
        <g key={p.fecha}>
          <circle cx={x(i)} cy={y(p.ventas_monto)} r="3" fill={PALETA[0]}>
            <title>
              {formatearDiaCorto(p.fecha)}: {formatearMoneda(p.ventas_monto)} · {p.pedidos} pedidos
            </title>
          </circle>
          {i % pasoX === 0 && (
            <text x={x(i)} y={h - 8} textAnchor="middle" fontSize="11" fill="var(--muted)">
              {formatearDiaCorto(p.fecha)}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}

/* ---------- Embudo (barras horizontales) ---------- */

export function EmbudoBarras({
  etapas,
}: {
  etapas: { label: string; valor: number }[];
}) {
  const base = etapas[0]?.valor || 0;
  const max = Math.max(1, ...etapas.map((e) => e.valor));

  return (
    <div className="flex flex-col gap-2.5">
      {etapas.map((e, i) => {
        const pct = base > 0 ? e.valor / base : 0;
        return (
          <div key={e.label} className="flex items-center gap-3 text-sm">
            <span className="w-32 shrink-0 text-muted">{e.label}</span>
            <div className="flex-1 h-7 rounded-md relative" style={{ background: "var(--track)" }}>
              <div
                className="h-7 rounded-md flex items-center px-2 text-white text-xs font-medium tabular-nums"
                style={{
                  width: `${Math.max((e.valor / max) * 100, 6)}%`,
                  background: PALETA[0],
                  opacity: 1 - i * 0.1,
                }}
              >
                {e.valor.toLocaleString("es-CO")}
              </div>
            </div>
            <span className="w-12 text-right text-xs text-muted tabular-nums">
              {i === 0 ? "100%" : formatearPct(pct)}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/* ---------- Donut ---------- */

export function Donut({
  segmentos,
  centroTitulo,
  centroValor,
}: {
  segmentos: { label: string; valor: number }[];
  centroTitulo: string;
  centroValor: string;
}) {
  const total = segmentos.reduce((s, x) => s + x.valor, 0);
  if (total <= 0) return <VacioGrafica texto="Sin ventas atribuidas en este rango." />;

  const R = 60;
  const gr = 26;
  const C = 2 * Math.PI * R;

  // Offset acumulado de cada segmento, precalculado sin mutar nada durante
  // el render (la suma previa se obtiene con slice+reduce).
  const arcos = segmentos.map((s, i) => {
    const frac = s.valor / total;
    const previo = segmentos.slice(0, i).reduce((acc, x) => acc + x.valor / total, 0);
    return { frac, offset: -previo * C, color: PALETA[i % PALETA.length], label: s.label };
  });

  return (
    <div className="flex flex-wrap items-center gap-6">
      <svg width="150" height="150" viewBox="0 0 150 150" className="shrink-0">
        <g transform="translate(75 75) rotate(-90)">
          <circle r={R} fill="none" stroke="var(--track)" strokeWidth={gr} />
          {arcos.map((a) => (
            <circle
              key={a.label}
              r={R}
              fill="none"
              stroke={a.color}
              strokeWidth={gr}
              strokeDasharray={`${a.frac * C} ${C}`}
              strokeDashoffset={a.offset}
            />
          ))}
        </g>
        <text x="75" y="70" textAnchor="middle" fontSize="10" fill="var(--muted)">
          {centroTitulo}
        </text>
        <text x="75" y="88" textAnchor="middle" fontSize="15" fontWeight="600" fill="var(--foreground)">
          {centroValor}
        </text>
      </svg>

      <div className="flex flex-col gap-1.5 text-sm min-w-[200px]">
        {segmentos.map((s, i) => (
          <div key={s.label} className="flex items-center gap-2">
            <span
              className="w-2.5 h-2.5 rounded-sm shrink-0"
              style={{ background: PALETA[i % PALETA.length] }}
            />
            <span className="flex-1">{s.label}</span>
            <span className="tabular-nums text-muted">{formatearPct(s.valor / total)}</span>
            <span className="tabular-nums w-24 text-right">{formatearMoneda(s.valor)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ---------- Barras top (venta cruzada) ---------- */

export function BarrasTop({ items }: { items: { label: string; valor: number }[] }) {
  if (!items || items.length === 0) {
    return <VacioGrafica texto="Aún no se han ofrecido sugerencias." />;
  }
  const max = Math.max(1, ...items.map((x) => x.valor));
  return (
    <div className="flex flex-col gap-2 text-sm">
      {items.map((x) => (
        <div key={x.label} className="flex items-center gap-3">
          <span className="w-36 shrink-0 truncate font-mono text-xs" title={x.label}>
            {x.label}
          </span>
          <div className="flex-1 h-5 rounded" style={{ background: "var(--track)" }}>
            <div
              className="h-5 rounded"
              style={{ width: `${(x.valor / max) * 100}%`, background: PALETA[2] }}
            />
          </div>
          <span className="w-8 text-right text-xs text-muted tabular-nums">{x.valor}</span>
        </div>
      ))}
    </div>
  );
}
