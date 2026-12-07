"use client";

/*
 * Hand-rolled SVG charts (no chart dependency). Palette: dark categorical slots 1-3
 * (blue, orange, aqua), validated against the #111827 card surface (CVD dE 12.8, contrast >= 3:1).
 * Text always uses text tokens; colour identifies marks only. Every chart has a table view.
 */
import React, { useEffect, useRef, useState } from "react";

export const SERIES = ["#338ced", "#e76624", "#00a888"] as const;
const SURFACE = "#111827";
const GRID = "#1f2937";
const AXIS = "#374151";
const INK_2 = "#94a3b8";
const NEUTRAL = "#64748b";

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T | null>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((entries) => setW(Math.max(240, entries[0].contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/** Axis with whole-number steps of 1, 2 or 5 x 10^n and about four intervals. */
function niceScale(dataMax: number): { max: number; ticks: number[] } {
  const raw = Math.max(1, dataMax) / 4;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = Math.max(1, ([1, 2, 5, 10].find((m) => m * mag >= raw) ?? 10) * mag);
  const max = Math.max(step, Math.ceil(Math.max(1, dataMax) / step) * step);
  return { max, ticks: Array.from({ length: Math.round(max / step) + 1 }, (_, i) => i * step) };
}

function TableToggle({ on, setOn }: { on: boolean; setOn: (v: boolean) => void }) {
  return (
    <button className="btn-link" onClick={() => setOn(!on)} aria-pressed={on}>
      {on ? "Show chart" : "Show table"}
    </button>
  );
}

function Tooltip({ x, y, width, children }: { x: number; y: number; width: number; children: React.ReactNode }) {
  const left = Math.min(Math.max(8, x + 12), width - 190);
  return (
    <div className="viz-tooltip" style={{ left, top: Math.max(0, y - 10) }} role="status">
      {children}
    </div>
  );
}

/* ----------------------------------------------------------------------------- line chart */

export interface LineSeries {
  key: string;
  label: string;
}

export function LineChart({
  title,
  series,
  points,
  height = 240,
  onSelect,
}: {
  title: string;
  series: LineSeries[];
  points: Array<{ label: string; id?: number; values: Record<string, number> }>;
  height?: number;
  onSelect?: (id: number) => void;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const m = { top: 12, right: 64, bottom: 28, left: 40 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;
  const { max, ticks: yTicks } = niceScale(Math.max(...points.flatMap((p) => series.map((s) => p.values[s.key] ?? 0)), 0));
  const x = (i: number) => m.left + (points.length <= 1 ? iw / 2 : (i / (points.length - 1)) * iw);
  const y = (v: number) => m.top + ih - (v / max) * ih;

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * width;
    if (points.length === 0) return;
    const i = points.length === 1 ? 0 : Math.round(((px - m.left) / iw) * (points.length - 1));
    setHover(Math.min(points.length - 1, Math.max(0, i)));
  };

  // End labels: drop any that would collide with one already placed (legend + tooltip carry it).
  const last = points[points.length - 1];
  const placed: number[] = [];
  const endLabels = last
    ? series.flatMap((s, si) => {
        const yy = y(last.values[s.key] ?? 0);
        if (placed.some((p) => Math.abs(p - yy) < 13)) return [];
        placed.push(yy);
        return [{ si, yy, v: last.values[s.key] ?? 0 }];
      })
    : [];

  return (
    <div className="viz" ref={ref}>
      <div className="viz-head">
        <div className="viz-title">{title}</div>
        <div className="row">
          <div className="legend">
            {series.map((s, i) => (
              <span key={s.key} className="legend-item">
                <span className="legend-line" style={{ background: SERIES[i] }} />
                {s.label}
              </span>
            ))}
          </div>
          <TableToggle on={table} setOn={setTable} />
        </div>
      </div>
      {points.length === 0 ? (
        <div className="empty">No snapshots yet.</div>
      ) : table ? (
        <DataTable
          columns={["Snapshot", ...series.map((s) => s.label)]}
          rows={points.map((p) => [p.label, ...series.map((s) => p.values[s.key] ?? 0)])}
        />
      ) : (
        <div style={{ position: "relative" }}>
          <svg
            width={width}
            height={height}
            role="img"
            aria-label={title}
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
            onClick={() => hover !== null && points[hover].id && onSelect?.(points[hover].id!)}
            style={{ display: "block", cursor: onSelect ? "pointer" : "default", touchAction: "none" }}
          >
            {yTicks.map((t) => (
              <g key={t}>
                <line x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? AXIS : GRID} strokeWidth={1} />
                <text x={m.left - 8} y={y(t) + 4} textAnchor="end" fontSize={11} fill={INK_2} className="tnum">
                  {t}
                </text>
              </g>
            ))}
            {[0, Math.floor((points.length - 1) / 2), points.length - 1]
              .filter((v, i, a) => a.indexOf(v) === i)
              .map((i) => (
                <text key={i} x={x(i)} y={height - 8} textAnchor={i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"} fontSize={11} fill={INK_2}>
                  {points[i].label}
                </text>
              ))}
            {series.map((s, si) => (
              <polyline
                key={s.key}
                fill="none"
                stroke={SERIES[si]}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
                points={points.map((p, i) => `${x(i)},${y(p.values[s.key] ?? 0)}`).join(" ")}
              />
            ))}
            {last &&
              series.map((s, si) => (
                <circle key={s.key} cx={x(points.length - 1)} cy={y(last.values[s.key] ?? 0)} r={4} fill={SERIES[si]} stroke={SURFACE} strokeWidth={2} />
              ))}
            {endLabels.map((l) => (
              <text key={l.si} x={x(points.length - 1) + 10} y={l.yy + 4} fontSize={12} fill="#e2e8f0" className="tnum">
                {l.v}
              </text>
            ))}
            {hover !== null && (
              <g>
                <line x1={x(hover)} x2={x(hover)} y1={m.top} y2={m.top + ih} stroke={INK_2} strokeWidth={1} />
                {series.map((s, si) => (
                  <circle key={s.key} cx={x(hover)} cy={y(points[hover].values[s.key] ?? 0)} r={4} fill={SERIES[si]} stroke={SURFACE} strokeWidth={2} />
                ))}
              </g>
            )}
          </svg>
          {hover !== null && (
            <Tooltip x={x(hover)} y={m.top} width={width}>
              <div className="viz-tooltip-title">{points[hover].label}</div>
              {series.map((s, si) => (
                <div key={s.key} className="viz-tooltip-row">
                  <span className="legend-line" style={{ background: SERIES[si] }} />
                  <strong className="tnum">{points[hover].values[s.key] ?? 0}</strong>
                  <span>{s.label}</span>
                </div>
              ))}
              {onSelect && <div className="viz-tooltip-hint">Click to open this snapshot</div>}
            </Tooltip>
          )}
        </div>
      )}
    </div>
  );
}

/* ----------------------------------------------------------------------------- bar list */

export function BarList({
  title,
  items,
  unit = "",
  maxRows = 12,
}: {
  title: string;
  items: Array<{ label: string; value: number; note?: string }>;
  unit?: string;
  maxRows?: number;
}) {
  const [table, setTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const sorted = [...items].sort((a, b) => b.value - a.value);
  const shown = sorted.slice(0, maxRows);
  const rest = sorted.slice(maxRows);
  const rows = rest.length
    ? [...shown, { label: `Other (${rest.length})`, value: rest.reduce((a, b) => a + b.value, 0), note: rest.map((r) => r.label).join(", ") }]
    : shown;
  const max = Math.max(1, ...rows.map((r) => r.value));

  return (
    <div className="viz">
      <div className="viz-head">
        <div className="viz-title">{title}</div>
        <TableToggle on={table} setOn={setTable} />
      </div>
      {rows.length === 0 ? (
        <div className="empty">Nothing to show.</div>
      ) : table ? (
        <DataTable columns={["Label", "Value"]} rows={sorted.map((r) => [r.label, r.value])} />
      ) : (
        <div className="barlist">
          {rows.map((r, i) => (
            <div
              key={r.label}
              className={`barlist-row${hover === i ? " is-hover" : ""}`}
              tabIndex={0}
              onPointerEnter={() => setHover(i)}
              onPointerLeave={() => setHover(null)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
              title={`${r.label}: ${r.value}${unit}${r.note ? ` (${r.note})` : ""}`}
            >
              <span className="barlist-label">{r.label}</span>
              <span className="barlist-track">
                <span className="barlist-bar" style={{ width: `${(r.value / max) * 100}%`, background: SERIES[0] }} />
                <span className="barlist-value tnum">
                  {r.value}
                  {unit}
                </span>
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ----------------------------------------------------------------------------- histogram */

export function ConfidenceHistogram({
  title,
  values,
  threshold,
  height = 200,
}: {
  title: string;
  values: number[];
  threshold?: number;
  height?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const bins = Array.from({ length: 10 }, (_, i) => ({ lo: i / 10, hi: (i + 1) / 10, n: 0 }));
  values.forEach((v) => {
    bins[Math.min(9, Math.max(0, Math.floor(v * 10)))].n += 1;
  });
  const m = { top: 18, right: 12, bottom: 28, left: 36 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;
  const { max, ticks: yTicks } = niceScale(Math.max(...bins.map((b) => b.n)));
  const band = iw / bins.length;
  const bw = Math.min(24, band - 2);
  const y = (v: number) => m.top + ih - (v / max) * ih;
  const below = (b: { hi: number }) => threshold !== undefined && b.hi <= threshold + 1e-9;

  return (
    <div className="viz" ref={ref}>
      <div className="viz-head">
        <div className="viz-title">{title}</div>
        <div className="row">
          {threshold !== undefined && (
            <div className="legend">
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: SERIES[0] }} /> at/above threshold
              </span>
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: NEUTRAL }} /> below (UNKNOWN)
              </span>
            </div>
          )}
          <TableToggle on={table} setOn={setTable} />
        </div>
      </div>
      {values.length === 0 ? (
        <div className="empty">No detections.</div>
      ) : table ? (
        <DataTable columns={["Confidence", "Detections"]} rows={bins.map((b) => [`${b.lo.toFixed(1)}–${b.hi.toFixed(1)}`, b.n])} />
      ) : (
        <div style={{ position: "relative" }}>
          <svg width={width} height={height} role="img" aria-label={title} style={{ display: "block" }}>
            {yTicks.map((t) => (
              <g key={t}>
                <line x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? AXIS : GRID} strokeWidth={1} />
                <text x={m.left - 8} y={y(t) + 4} textAnchor="end" fontSize={11} fill={INK_2} className="tnum">
                  {t}
                </text>
              </g>
            ))}
            {bins.map((b, i) => {
              const cx = m.left + band * i + band / 2;
              const h = Math.max(0, y(0) - y(b.n));
              const r = Math.min(4, h);
              const x0 = cx - bw / 2;
              const top = y(b.n);
              const d =
                h <= 0
                  ? ""
                  : `M${x0},${y(0)} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x0 + bw - r} Q${x0 + bw},${top} ${x0 + bw},${top + r} V${y(0)} Z`;
              return (
                <g
                  key={i}
                  tabIndex={0}
                  onPointerEnter={() => setHover(i)}
                  onPointerLeave={() => setHover(null)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                >
                  <rect x={m.left + band * i} y={m.top} width={band} height={ih} fill="transparent" />
                  {d && <path d={d} fill={below(b) ? NEUTRAL : SERIES[0]} opacity={hover === null || hover === i ? 1 : 0.55} />}
                </g>
              );
            })}
            {[0, 0.5, 1].map((t) => (
              <text key={t} x={m.left + iw * t} y={height - 8} textAnchor={t === 0 ? "start" : t === 1 ? "end" : "middle"} fontSize={11} fill={INK_2}>
                {t.toFixed(1)}
              </text>
            ))}
            {threshold !== undefined && (
              <g>
                <line x1={m.left + iw * threshold} x2={m.left + iw * threshold} y1={m.top - 6} y2={m.top + ih} stroke="#e2e8f0" strokeWidth={1} />
                <text x={m.left + iw * threshold + 4} y={m.top - 6} fontSize={11} fill="#e2e8f0">
                  SKU threshold {threshold.toFixed(2)}
                </text>
              </g>
            )}
          </svg>
          {hover !== null && (
            <Tooltip x={m.left + band * hover + band / 2} y={y(bins[hover].n)} width={width}>
              <div className="viz-tooltip-row">
                <strong className="tnum">{bins[hover].n}</strong>
                <span>
                  detections at {bins[hover].lo.toFixed(1)}–{bins[hover].hi.toFixed(1)}
                </span>
              </div>
            </Tooltip>
          )}
        </div>
      )}
    </div>
  );
}

export function DataTable({ columns, rows }: { columns: string[]; rows: Array<Array<React.ReactNode>> }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {columns.map((c, j) => (
              <th key={c} className={rows.length && typeof rows[0][j] === "number" ? "num" : undefined}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j} className={typeof c === "number" ? "tnum num" : undefined}>
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
