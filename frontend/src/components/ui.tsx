"use client";

import React, { useCallback, useMemo } from "react";
import { useAuth } from "@/context/AuthContext";
import type { ShelfSummary } from "@/lib/types";
import { useApiData } from "@/lib/useApiData";
import { SHELF_KEY, SNAPSHOT_KEY, useStoredValue, writeStored } from "@/lib/store";

export function PageHeader({ title, subtitle }: { title: string; subtitle?: React.ReactNode }) {
  return (
    <div>
      <h1 className="page-title">{title}</h1>
      {subtitle && <p className="page-subtitle">{subtitle}</p>}
    </div>
  );
}

export function Card({
  title,
  actions,
  children,
  style,
}: {
  title?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  style?: React.CSSProperties;
}) {
  return (
    <section className="card" style={style}>
      {(title || actions) && (
        <div className="card-head">
          {title && <h2 className="card-title">{title}</h2>}
          {actions && <div className="row">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

const ORIGIN_LABEL: Record<string, string> = {
  public_dataset: "Public dataset",
  local_test: "Local test",
  real_store: "Real store",
};

/** Every measurement carries its data origin; real-store numbers are never implied. */
export function OriginBadge({ origin }: { origin: string | null | undefined }) {
  if (!origin) return null;
  return (
    <span className={`tag ${origin === "real_store" ? "tag-good" : "tag-neutral"}`} title={`data_origin = ${origin}`}>
      {ORIGIN_LABEL[origin] ?? origin}
    </span>
  );
}

export function Tag({ tone = "neutral", children, title }: { tone?: "good" | "warning" | "critical" | "neutral"; children: React.ReactNode; title?: string }) {
  const icon = tone === "good" ? "✓" : tone === "warning" ? "!" : tone === "critical" ? "✕" : null;
  return (
    <span className={`tag tag-${tone}`} title={title}>
      {icon && <span aria-hidden="true">{icon}</span>}
      {children}
    </span>
  );
}

export function SignInNotice({ what }: { what: string }) {
  return <div className="notice">Sign in from the sidebar to view {what}.</div>;
}

export function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

/** Shelves visible to the signed-in user; the selection is shared by every page. */
export function useShelves() {
  const { token, api } = useAuth();
  const fetcher = useCallback(
    () => api<ShelfSummary[]>("/shelves").then((r) => (r.ok ? r.data : [])),
    [api]
  );
  const { data, reload } = useApiData(token ? fetcher : null);
  const shelves = useMemo(() => data ?? [], [data]);
  const saved = Number(useStoredValue(SHELF_KEY));
  const shelf = shelves.find((s) => s.shelf_id === saved) ?? shelves[0] ?? null;

  const setShelfId = (id: number) => {
    writeStored(SHELF_KEY, String(id));
    writeStored(SNAPSHOT_KEY, null);
  };

  return { shelves, shelfId: shelf?.shelf_id ?? null, setShelfId, shelf, reload };
}

export function ShelfSelect({
  shelves,
  shelfId,
  onChange,
}: {
  shelves: ShelfSummary[];
  shelfId: number | null;
  onChange: (id: number) => void;
}) {
  return (
    <label className="row" style={{ fontSize: "13px", color: "var(--text-secondary)" }}>
      Shelf
      <select className="input" value={shelfId ?? ""} onChange={(e) => onChange(Number(e.target.value))}>
        {shelves.map((s) => (
          <option key={s.shelf_id} value={s.shelf_id}>
            {s.name} ({s.source_type ?? "source"})
          </option>
        ))}
      </select>
    </label>
  );
}
