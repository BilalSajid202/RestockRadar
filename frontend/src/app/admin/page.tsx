"use client";

import React, { useCallback, useState } from "react";
import { useAuth } from "@/context/AuthContext";
import { errorText, formatTime } from "@/lib/api";
import { useApiData } from "@/lib/useApiData";
import type { ShelfState } from "@/lib/types";
import { Card, PageHeader, ShelfSelect, SignInNotice, useShelves } from "@/components/ui";

type Row = Record<string, unknown>;
type Roi = { x1: string; y1: string; x2: string; y2: string };

// Mirrors SETTING_RULES on the backend (the server validates again).
const SETTINGS: Array<{ key: string; label: string; min: number; max: number; step: number; help: string }> = [
  { key: "detector_confidence", label: "Detector confidence", min: 0, max: 1, step: 0.01, help: "Minimum box confidence for Stage A." },
  { key: "sku_confidence", label: "SKU confidence", min: 0, max: 1, step: 0.01, help: "Below this a crop is UNKNOWN." },
  { key: "unknown_rate_alert_threshold", label: "UNKNOWN-rate alert", min: 0, max: 1, step: 0.05, help: "Alert when this share of detections is UNKNOWN." },
  { key: "consistency_frames", label: "Consistency frames", min: 1, max: 20, step: 1, help: "A change must persist this many frames before an event." },
  { key: "count_change_tolerance", label: "Count tolerance", min: 0, max: 1000, step: 1, help: "Changes up to this size are ignored." },
];

export default function AdminPage() {
  const { token, api, can } = useAuth();
  const isAdmin = can("admin");
  const { shelves, shelfId, setShelfId } = useShelves();
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [roiDraft, setRoiDraft] = useState<Roi | null>(null);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);

  const adminFetcher = useCallback(async () => {
    const [st, u, s, sup, aud] = await Promise.all([
      api<Row[]>("/admin/settings"),
      api<Row[]>("/auth/users"),
      api<Row[]>("/admin/sources"),
      api<Row[]>("/admin/suppliers"),
      api<Row[]>("/admin/audit-logs?limit=50"),
    ]);
    return {
      settings: st.ok ? Object.fromEntries(st.data.map((r) => [String(r.key), String(r.value)])) : {},
      users: u.ok ? u.data : [],
      sources: s.ok ? s.data : [],
      suppliers: sup.ok ? sup.data : [],
      audit: aud.ok ? aud.data : [],
    };
  }, [api]);
  const { data: adminData, reload } = useApiData(token ? adminFetcher : null);
  const { users = [], sources = [], suppliers = [], audit = [] } = adminData ?? {};
  const values = { ...(adminData?.settings ?? {}), ...drafts };

  const roiFetcher = useCallback(
    () => api<ShelfState>(`/shelves/${shelfId}/state`).then((r) => (r.ok ? r.data.roi_polygon : null)),
    [shelfId, api]
  );
  const { data: roiPolygon, reload: reloadRoi } = useApiData(token && shelfId ? roiFetcher : null);
  const roiSet = !!roiPolygon && roiPolygon.length >= 3;
  const roi: Roi = roiDraft ?? (roiSet
    ? {
        x1: String(Math.min(...roiPolygon!.map((p) => p[0]))),
        y1: String(Math.min(...roiPolygon!.map((p) => p[1]))),
        x2: String(Math.max(...roiPolygon!.map((p) => p[0]))),
        y2: String(Math.max(...roiPolygon!.map((p) => p[1]))),
      }
    : { x1: "0", y1: "0", x2: "1", y2: "1" });

  const saveSetting = async (key: string) => {
    const spec = SETTINGS.find((s) => s.key === key)!;
    const v = Number(values[key]);
    if (!Number.isFinite(v) || v < spec.min || v > spec.max || (spec.step === 1 && !Number.isInteger(v))) {
      return setMsg({ text: `${spec.label} must be ${spec.step === 1 ? "a whole number" : "a number"} between ${spec.min} and ${spec.max}.`, error: true });
    }
    const r = await api(`/admin/settings/${key}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ value: v, scope: "vision" }),
    });
    setMsg(r.ok ? { text: `${spec.label} set to ${v}. Snapshots taken before and after a threshold change are not compared.` } : { text: errorText(r.data), error: true });
    if (r.ok)
      setDrafts((d) => {
        const next = { ...d };
        delete next[key];
        return next;
      });
    await reload();
  };

  const saveRoi = async (clear: boolean) => {
    let polygon: number[][] | null = null;
    if (!clear) {
      const [x1, y1, x2, y2] = [roi.x1, roi.y1, roi.x2, roi.y2].map(Number);
      if ([x1, y1, x2, y2].some((v) => !Number.isFinite(v) || v < 0 || v > 1) || x2 <= x1 || y2 <= y1) {
        return setMsg({ text: "ROI values are fractions of the frame (0–1) with x2 > x1 and y2 > y1.", error: true });
      }
      polygon = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
    }
    const r = await api(`/admin/shelves/${shelfId}/roi`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ polygon }),
    });
    setMsg(r.ok ? { text: clear ? "ROI cleared: the whole frame is analysed." : "ROI saved. The next snapshot will not be compared with earlier ones." } : { text: errorText(r.data), error: true });
    if (r.ok) setRoiDraft(null);
    await reloadRoi();
  };

  if (!token) {
    return (
      <div className="page">
        <PageHeader title="Administration" />
        <SignInNotice what="administration" />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader title="Administration" subtitle="Runtime thresholds, shelf region of interest, sources, users and the audit trail." />
      {msg && <div className={`status-line${msg.error ? " error" : ""}`}>{msg.text}</div>}

      <div className="grid-2">
        <Card title="Vision settings" actions={!isAdmin && <span className="small muted">Admin role required to change</span>}>
          <table className="table">
            <tbody>
              {SETTINGS.map((s) => (
                <tr key={s.key}>
                  <td>
                    <strong>{s.label}</strong>
                    <div className="small muted">{s.help}</div>
                  </td>
                  <td style={{ width: "110px" }}>
                    <input
                      className="input tnum"
                      type="number"
                      min={s.min}
                      max={s.max}
                      step={s.step}
                      value={values[s.key] ?? ""}
                      disabled={!isAdmin}
                      onChange={(e) => setDrafts((d) => ({ ...d, [s.key]: e.target.value }))}
                      style={{ width: "96px" }}
                    />
                  </td>
                  <td style={{ width: "70px" }}>
                    <button className="btn-sm secondary" disabled={!isAdmin} onClick={() => saveSetting(s.key)}>
                      Save
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Shelf region of interest" actions={<ShelfSelect shelves={shelves} shelfId={shelfId} onChange={(id) => { setRoiDraft(null); setShelfId(id); }} />}>
          <p className="small muted" style={{ marginBottom: "10px", lineHeight: 1.5 }}>
            Only this rectangle of the frame is sent to the detector. Values are fractions of the frame width and height.{" "}
            {roiSet ? "An ROI is set." : "No ROI: the whole frame is analysed."}
          </p>
          <div className="row">
            {(["x1", "y1", "x2", "y2"] as const).map((k) => (
              <label key={k} className="row small muted">
                {k}
                <input
                  className="input tnum"
                  type="number"
                  min={0}
                  max={1}
                  step={0.01}
                  value={roi[k]}
                  disabled={!can("configure")}
                  onChange={(e) => setRoiDraft({ ...roi, [k]: e.target.value })}
                  style={{ width: "76px" }}
                />
              </label>
            ))}
          </div>
          <div className="row" style={{ marginTop: "10px" }}>
            <button className="btn-sm" disabled={!can("configure")} onClick={() => saveRoi(false)}>
              Save ROI
            </button>
            <button className="btn-sm secondary" disabled={!can("configure") || !roiSet} onClick={() => saveRoi(true)}>
              Clear ROI
            </button>
          </div>
        </Card>
      </div>

      <div className="grid-2">
        <Card title={`Sources (${sources.length})`}>
          <table className="table">
            <tbody>
              {sources.map((s) => (
                <tr key={String(s.camera_id)}>
                  <td>#{String(s.camera_id)}</td>
                  <td>{String(s.name)}</td>
                  <td className="small">{String(s.source_type)}</td>
                  <td className="small muted">{s.last_seen ? formatTime(String(s.last_seen)) : "never"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3 className="card-title" style={{ margin: "14px 0 6px" }}>Suppliers ({suppliers.length})</h3>
          {suppliers.map((s) => (
            <div key={String(s.supplier_id)} className="small" style={{ padding: "4px 0" }}>
              {String(s.name)} <span className="muted">· {String(s.email)} · {s.is_authorized ? "authorized" : "disabled"}</span>
            </div>
          ))}
        </Card>

        <Card title={`Users (${users.length})`}>
          <table className="table">
            <tbody>
              {users.map((u) => (
                <tr key={String(u.user_id)}>
                  <td>{String(u.email)}</td>
                  <td className="small">{String(u.role)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>

      <Card title={`Audit trail (latest ${audit.length})`}>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Resource</th>
              </tr>
            </thead>
            <tbody>
              {audit.map((a) => (
                <tr key={String(a.audit_id)}>
                  <td className="small">{formatTime(a.created_at as string | null)}</td>
                  <td>{String(a.action)}</td>
                  <td className="small">{String(a.actor_type)}</td>
                  <td className="small">
                    {String(a.resource_type ?? "")} {a.resource_id ? `#${String(a.resource_id)}` : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
