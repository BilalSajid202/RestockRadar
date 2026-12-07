"use client";

import React, { useCallback, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/context/AuthContext";
import { errorText, formatTime } from "@/lib/api";
import { SNAPSHOT_KEY, writeStored } from "@/lib/store";
import { useApiData } from "@/lib/useApiData";
import type { Alert, ShelfEvent, Snapshot } from "@/lib/types";
import AuthImage from "@/components/AuthImage";
import { DataTable, LineChart } from "@/components/charts";
import { Card, PageHeader, ShelfSelect, SignInNotice, Tag, useShelves } from "@/components/ui";

const EVENT_TYPES = ["possible_removal", "possible_addition", "count_changed", "zone_empty", "unknown_detected", "low_quality_frame"];

interface CompareResult {
  comparable: boolean;
  reason?: string;
  previous_snapshot_id?: number;
  current_snapshot_id?: number;
  changes: Array<{ event_type: string; sku_class: string | null; before_count: number; after_count: number; delta: number; zone_name: string | null }>;
}

function shortTime(iso: string | null): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
}

export default function AnalyticsPage() {
  const { token, api, can } = useAuth();
  const router = useRouter();
  const { shelves, shelfId, setShelfId } = useShelves();
  const [eventType, setEventType] = useState("");
  const [sku, setSku] = useState("");
  const [alertStatus, setAlertStatus] = useState<"open" | "acknowledged" | "dismissed" | "">("open");
  const [pair, setPair] = useState<{ a: number | null; b: number | null }>({ a: null, b: null });
  const [evidence, setEvidence] = useState<Alert | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const historyFetcher = useCallback(
    () => api<Snapshot[]>(`/shelves/${shelfId}/history?limit=200`).then((r) => (r.ok ? r.data : [])),
    [shelfId, api]
  );
  const history = useApiData(token && shelfId ? historyFetcher : null).data ?? [];

  const eventsFetcher = useCallback(() => {
    const p = new URLSearchParams({ shelf_id: String(shelfId), limit: "300" });
    if (eventType) p.set("event_type", eventType);
    if (sku) p.set("sku_class", sku);
    return api<ShelfEvent[]>(`/events?${p}`).then((r) => (r.ok ? r.data : []));
  }, [shelfId, eventType, sku, api]);
  const events = useApiData(token && shelfId ? eventsFetcher : null).data ?? [];

  const alertsFetcher = useCallback(() => {
    const p = new URLSearchParams({ shelf_id: String(shelfId) });
    if (alertStatus) p.set("status", alertStatus);
    return api<Alert[]>(`/alerts?${p}`).then((r) => (r.ok ? r.data : []));
  }, [shelfId, alertStatus, api]);
  const { data: alertData, reload: reloadAlerts } = useApiData(token && shelfId ? alertsFetcher : null);
  const alerts = alertData ?? [];

  const compareFetcher = useCallback(() => {
    const p = new URLSearchParams({ shelf_id: String(shelfId) });
    if (pair.a && pair.b) {
      p.set("snapshot_a_id", String(Math.min(pair.a, pair.b)));
      p.set("snapshot_b_id", String(Math.max(pair.a, pair.b)));
    }
    return api<CompareResult>(`/analytics/compare?${p}`).then((r) => (r.ok ? r.data : null));
  }, [shelfId, pair, api]);
  const compare = useApiData(token && shelfId ? compareFetcher : null).data ?? null;

  const decide = async (alert: Alert, action: "acknowledge" | "dismiss") => {
    const r = await api(`/alerts/${alert.alert_id}/${action}`, { method: "POST" });
    setMsg(r.ok ? null : errorText(r.data, "Could not update alert"));
    await reloadAlerts();
  };

  const openSnapshot = (id: number) => {
    writeStored(SNAPSHOT_KEY, String(id));
    router.push("/monitoring");
  };

  if (!token) {
    return (
      <div className="page">
        <PageHeader title="History, events and alerts" />
        <SignInNotice what="history, events and alerts" />
      </div>
    );
  }

  const points = history.map((s) => ({
    label: shortTime(s.captured_at),
    id: s.snapshot_id,
    values: { detected: s.total_detected, classified: s.total_classified, unknown: s.unknown_count },
  }));
  const skuOptions = Array.from(new Set(history.flatMap((h) => Object.keys(h.visible_counts)))).sort();

  return (
    <div className="page">
      <PageHeader
        title="History, events and alerts"
        subtitle="Change events compare snapshots taken under the same conditions (camera, image size, ROI, model versions, thresholds) and must persist for the configured number of frames. A count drop is a possible removal, never a confirmed sale: occlusion, lighting and detection misses cause drops too."
      />

      <Card>
        <ShelfSelect shelves={shelves} shelfId={shelfId} onChange={(id) => { setPair({ a: null, b: null }); setShelfId(id); }} />
      </Card>

      <Card>
        <LineChart
          title="Visible products per snapshot"
          series={[
            { key: "detected", label: "Detected" },
            { key: "classified", label: "Classified" },
            { key: "unknown", label: "UNKNOWN" },
          ]}
          points={points}
          onSelect={(id) => setPair((p) => (p.a && !p.b ? { a: p.a, b: id } : { a: id, b: null }))}
        />
        <div className="small muted" style={{ marginTop: "6px" }}>
          Click two points to compare those snapshots{pair.a ? ` (selected #${pair.a}${pair.b ? ` and #${pair.b}` : ", pick one more"})` : ""}.{" "}
          {pair.a && (
            <button className="btn-link" onClick={() => setPair({ a: null, b: null })}>
              Reset to latest pair
            </button>
          )}
        </div>
      </Card>

      {compare && (
        <Card
          title={
            compare.previous_snapshot_id
              ? `Snapshot #${compare.previous_snapshot_id} → #${compare.current_snapshot_id}`
              : "Snapshot comparison"
          }
          actions={
            compare.current_snapshot_id ? (
              <button className="btn-link" onClick={() => openSnapshot(compare.current_snapshot_id!)}>
                Open #{compare.current_snapshot_id}
              </button>
            ) : null
          }
        >
          {!compare.comparable ? (
            <div className="notice notice-warn">{compare.reason}</div>
          ) : compare.changes.length === 0 ? (
            <div className="empty">No visible change between these snapshots.</div>
          ) : (
            <DataTable
              columns={["Event", "SKU / zone", "Before", "After", "Change"]}
              rows={compare.changes.map((c) => [c.event_type, c.sku_class ?? c.zone_name ?? "all", c.before_count, c.after_count, c.delta])}
            />
          )}
        </Card>
      )}

      <div className="grid-2">
        <Card
          title={`Events (${events.length})`}
          actions={
            <>
              <select className="input" value={eventType} onChange={(e) => setEventType(e.target.value)}>
                <option value="">All types</option>
                {EVENT_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
              <select className="input" value={sku} onChange={(e) => setSku(e.target.value)}>
                <option value="">All SKUs</option>
                {skuOptions.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </>
          }
        >
          {events.length === 0 ? (
            <div className="empty">No events match.</div>
          ) : (
            <DataTable
              columns={["When", "Event", "SKU / zone", "Before", "After", ""]}
              rows={events.map((e) => [
                shortTime(e.occurred_at),
                e.event_type,
                e.sku_class ?? (e.evidence?.zone_name as string | undefined) ?? "-",
                e.before_count,
                e.after_count,
                e.snapshot_id ? (
                  <button key={e.event_id} className="btn-link" onClick={() => openSnapshot(e.snapshot_id!)}>
                    #{e.snapshot_id}
                  </button>
                ) : (
                  ""
                ),
              ])}
            />
          )}
        </Card>

        <Card
          title={`Alerts (${alerts.length})`}
          actions={
            <select className="input" value={alertStatus} onChange={(e) => setAlertStatus(e.target.value as typeof alertStatus)}>
              <option value="open">Open</option>
              <option value="acknowledged">Acknowledged</option>
              <option value="dismissed">Dismissed</option>
              <option value="">All</option>
            </select>
          }
        >
          {msg && <div className="status-line error">{msg}</div>}
          {evidence && (
            <div style={{ marginBottom: "12px" }}>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: "6px" }}>
                <span className="small muted">Evidence for alert #{evidence.alert_id}</span>
                <button className="btn-link" onClick={() => setEvidence(null)}>Close</button>
              </div>
              <AuthImage path={evidence.evidence_url} alt={`Evidence for alert ${evidence.alert_id}`} style={{ width: "100%", borderRadius: "8px" }} />
            </div>
          )}
          {alerts.length === 0 ? (
            <div className="empty">No alerts with this status.</div>
          ) : (
            <div className="table-wrap" style={{ maxHeight: "520px" }}>
              {alerts.map((a) => (
                <div key={a.alert_id} style={{ padding: "10px 0", borderBottom: "1px solid #1e293b", fontSize: "13px" }}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <span className="row">
                      <Tag tone={a.severity === "WARNING" ? "warning" : "neutral"}>{a.alert_type}</Tag>
                      <span className="muted small">{formatTime(a.created_at)}</span>
                    </span>
                    <span className="row">
                      {a.evidence_url && (
                        <button className="btn-link" onClick={() => setEvidence(a)}>
                          Evidence
                        </button>
                      )}
                      {a.status === "open" && can("alerts") ? (
                        <>
                          <button className="btn-sm" onClick={() => decide(a, "acknowledge")}>Acknowledge</button>
                          <button className="btn-sm secondary" onClick={() => decide(a, "dismiss")}>Dismiss</button>
                        </>
                      ) : a.status !== "open" ? (
                        <span className="small muted">
                          {a.status} by {a.acknowledged_by ?? "?"}
                        </span>
                      ) : null}
                    </span>
                  </div>
                  <div style={{ marginTop: "5px", lineHeight: 1.5 }}>{a.message}</div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
