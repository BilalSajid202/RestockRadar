"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/context/AuthContext";
import { formatTime, pct } from "@/lib/api";
import type { Alert, ModelsInfo, Overview, ShelfSummary } from "@/lib/types";
import { Card, OriginBadge, PageHeader, SignInNotice, Stat, Tag } from "@/components/ui";

export default function OverviewPage() {
  const { token, api } = useAuth();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [shelves, setShelves] = useState<ShelfSummary[]>([]);
  const [models, setModels] = useState<ModelsInfo | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);

  useEffect(() => {
    if (!token) return;
    api<Overview>("/analytics/overview").then((r) => r.ok && setOverview(r.data));
    api<ShelfSummary[]>("/shelves").then((r) => r.ok && setShelves(r.data));
    api<ModelsInfo>("/models").then((r) => r.ok && setModels(r.data));
    api<Alert[]>("/alerts?status=open&limit=6").then((r) => r.ok && setAlerts(r.data));
  }, [token, api]);

  return (
    <div className="page">
      <PageHeader
        title="Store overview"
        subtitle="What the cameras can currently see. Counts describe visible products in the camera view, not store or back-room inventory."
      />

      {!token ? (
        <SignInNotice what="shelf status, alerts and model provenance" />
      ) : (
        <>
          <div className="grid-stats">
            <Stat label="Visible products (latest frames)" value={overview?.visible_products_detected ?? "-"} />
            <Stat label="Classified to a known SKU" value={overview?.visible_products_classified ?? "-"} />
            <Stat
              label="UNKNOWN rate"
              value={pct(overview?.unknown_rate)}
              hint={`${overview?.unknown_detections ?? 0} below threshold or unsupported`}
            />
            <Stat label="Open alerts" value={overview?.open_alerts ?? "-"} />
            <Stat
              label="Frames processed"
              value={overview?.frames_processed ?? "-"}
              hint={`${overview?.frames_rejected ?? 0} rejected by quality gate`}
            />
            <Stat label="Open tickets / approvals" value={overview ? `${overview.open_tickets} / ${overview.pending_approvals}` : "-"} />
          </div>

          <Card title={`Monitored shelves (${shelves.length})`}>
            <table className="table">
              <thead>
                <tr>
                  <th>Shelf</th>
                  <th>Source</th>
                  <th className="num">Detected</th>
                  <th className="num">Classified</th>
                  <th className="num">UNKNOWN</th>
                  <th>Last snapshot</th>
                  <th>Origin</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {shelves.map((s) => (
                  <tr key={s.shelf_id}>
                    <td>
                      <strong>{s.name}</strong>
                      <div className="muted small">{s.location_label ?? ""}</div>
                    </td>
                    <td className="small">{s.source_type}</td>
                    <td className="num tnum">{s.total_detected}</td>
                    <td className="num tnum">{s.total_classified}</td>
                    <td className="num tnum">{s.unknown_count}</td>
                    <td className="small">{s.last_updated ? formatTime(s.last_updated) : "No snapshot yet"}</td>
                    <td>
                      <OriginBadge origin={s.data_origin} />
                    </td>
                    <td>
                      <Link
                        href="/monitoring"
                        className="btn-sm secondary"
                        onClick={() => localStorage.setItem("rr_shelf", String(s.shelf_id))}
                      >
                        Inspect
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>

          <div className="grid-2">
            <Card title="Open alerts" actions={<Link href="/analytics" className="btn-link">All alerts</Link>}>
              {alerts.length === 0 ? (
                <div className="empty">No open alerts.</div>
              ) : (
                alerts.map((a) => (
                  <div key={a.alert_id} style={{ padding: "8px 0", borderBottom: "1px solid #1e293b", fontSize: "13px" }}>
                    <div className="row" style={{ justifyContent: "space-between" }}>
                      <Tag tone={a.severity === "WARNING" ? "warning" : "neutral"}>{a.alert_type}</Tag>
                      <span className="muted small">{formatTime(a.created_at)}</span>
                    </div>
                    <div style={{ marginTop: "4px" }}>{a.message}</div>
                  </div>
                ))
              )}
            </Card>

            <Card title="Model provenance">
              {models ? (
                <div style={{ fontSize: "13px", display: "flex", flexDirection: "column", gap: "8px" }}>
                  <div className="row">
                    {models.registry.ok ? (
                      <Tag tone="good">Artifacts present, checksums verified</Tag>
                    ) : (
                      <Tag tone="critical">Model artifact problem</Tag>
                    )}
                  </div>
                  {models.registry.issues.map((i) => (
                    <div key={i} className="status-line error">
                      {i}
                    </div>
                  ))}
                  <div>
                    <strong>Stage A detector</strong> {models.active.detector_version} &middot;{" "}
                    {String(models.registry.detector.dataset ?? "")} &middot; one class (product) &middot; conf ≥{" "}
                    {models.active.detector_confidence}
                  </div>
                  <div>
                    <strong>Stage B classifier</strong> {models.active.classifier_version} &middot;{" "}
                    {String(models.registry.classifier.dataset ?? "")} &middot; {models.active.supported_sku_count} SKUs &middot;
                    below {models.active.sku_confidence} → UNKNOWN
                  </div>
                  <div className="muted small">
                    Device {models.active.inference_device}, detector {models.active.detector_image_size}px, classifier{" "}
                    {models.active.classifier_image_size}px. Trained on public datasets; accuracy on this store&apos;s
                    shelves has not been measured.
                  </div>
                </div>
              ) : (
                <div className="empty">Loading…</div>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
