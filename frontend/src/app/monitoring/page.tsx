"use client";

import React, { useCallback, useMemo, useState } from "react";
import { useAuth } from "@/context/AuthContext";
import { errorText, formatTime } from "@/lib/api";
import { SNAPSHOT_KEY, useStoredValue, writeStored } from "@/lib/store";
import { useApiData } from "@/lib/useApiData";
import type { Detection, ReplayStatus, ShelfState, Snapshot } from "@/lib/types";
import AuthImage from "@/components/AuthImage";
import { BarList, ConfidenceHistogram } from "@/components/charts";
import { Card, OriginBadge, PageHeader, ShelfSelect, SignInNotice, Tag, useShelves } from "@/components/ui";

const LOW_CONFIDENCE = 0.75;

export default function MonitoringPage() {
  const { token, api, can } = useAuth();
  const { shelves, shelfId, setShelfId, shelf, reload: reloadShelves } = useShelves();
  const storedSnapshot = Number(useStoredValue(SNAPSHOT_KEY));
  const snapshotId = storedSnapshot > 0 ? storedSnapshot : null;
  const setSnapshotId = (id: number | null) => writeStored(SNAPSHOT_KEY, id ? String(id) : null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ text: string; error?: boolean } | null>(null);

  const isReplay = shelf?.source_type === "replay";
  const replayCamera = isReplay ? shelf?.camera_id ?? null : null;

  const mainFetcher = useCallback(async () => {
    const q = snapshotId ? `?snapshot_id=${snapshotId}` : "";
    const [st, hi] = await Promise.all([
      api<ShelfState>(`/shelves/${shelfId}/state${q}`),
      api<Snapshot[]>(`/shelves/${shelfId}/history?limit=100`),
    ]);
    return { state: st.ok ? st.data : null, history: hi.ok ? hi.data : [] };
  }, [shelfId, snapshotId, api]);
  const { data: main, reload: reloadMain } = useApiData(token && shelfId ? mainFetcher : null);

  const replayFetcher = useCallback(
    () => api<ReplayStatus>(`/replay/status?camera_id=${replayCamera}`).then((r) => (r.ok ? r.data : null)),
    [replayCamera, api]
  );
  const { data: replay, reload: reloadReplay } = useApiData(token && replayCamera ? replayFetcher : null);

  const samplesFetcher = useCallback(
    () => api<Array<{ sample_id: string; name: string }>>("/shelves/samples/list").then((r) => (r.ok ? r.data : [])),
    [api]
  );
  const samples = useApiData(token ? samplesFetcher : null).data ?? [];

  const state = main?.state ?? null;
  const history = main?.history ?? [];

  const afterIngest = async (text: string) => {
    setStatus({ text });
    if (snapshotId) setSnapshotId(null); // the fetcher changes and reloads by itself
    else await reloadMain();
    await Promise.all([reloadReplay(), reloadShelves()]);
  };

  const describe = (d: { total_detected?: number; total_classified?: number; unknown_count?: number; inference_ms?: number }) =>
    `${d.total_detected ?? 0} products detected, ${d.total_classified ?? 0} classified, ${d.unknown_count ?? 0} UNKNOWN` +
    (d.inference_ms ? ` (${Math.round(d.inference_ms)} ms)` : "");

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(true);
    setStatus({ text: label });
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  const uploadFile = (file: File, video: boolean) =>
    run(`Analyzing ${file.name}…`, async () => {
      const fd = new FormData();
      fd.append("file", file);
      const path = video ? `/shelves/${shelfId}/upload-video?max_frames=5` : `/shelves/${shelfId}/upload`;
      const r = await api<Record<string, unknown>>(path, { method: "POST", body: fd });
      if (!r.ok) return setStatus({ text: errorText(r.data, "Upload failed"), error: true });
      if (video) {
        const d = r.data as { frames_processed?: number; frames?: unknown[]; errors?: unknown[] };
        await afterIngest(`Video: ${d.frames_processed ?? d.frames?.length ?? 0} sampled frames analyzed, ${d.errors?.length ?? 0} errors.`);
      } else {
        await afterIngest(`${file.name}: ${describe(r.data)}.`);
      }
    });

  const analyzeSample = (sampleId: string) =>
    run(`Analyzing ${sampleId}…`, async () => {
      const r = await api<Record<string, unknown>>(`/shelves/${shelfId}/samples/${encodeURIComponent(sampleId)}/analyze`, { method: "POST" });
      if (!r.ok) return setStatus({ text: errorText(r.data, "Analysis failed"), error: true });
      await afterIngest(`${sampleId}: ${describe(r.data)}.`);
    });

  const stepReplay = (frames: number) =>
    run(`Processing ${frames} replay frame(s)…`, async () => {
      if (!shelf) return;
      const r = await api<{ frames: Array<{ filename?: string; ok?: boolean; reason?: string; events?: unknown[] }>; errors: Array<{ filename?: string; error?: string }> }>(
        `/replay/step?camera_id=${shelf.camera_id}&frames=${frames}`,
        { method: "POST" }
      );
      if (!r.ok) return setStatus({ text: errorText(r.data, "Replay step failed"), error: true });
      const parts = r.data.frames.map((f) => (f.ok === false ? `${f.filename}: rejected (${f.reason})` : `${f.filename}: ${f.events?.length ?? 0} events`));
      const errs = r.data.errors.map((e) => `${e.filename ?? "frame"}: ${e.error}`);
      await afterIngest([...parts, ...errs].join(" · ") || "Replay finished (no more frames).");
    });

  const resetReplay = () =>
    run("Resetting replay…", async () => {
      if (!shelf) return;
      await api(`/replay/reset?camera_id=${shelf.camera_id}`, { method: "POST" });
      await afterIngest("Replay rewound to the first frame.");
    });

  const snap = state?.latest_snapshot ?? null;
  const detections = useMemo(() => state?.detections ?? [], [state]);
  const skuThreshold = snap?.inference?.thresholds?.sku_confidence;

  if (!token) {
    return (
      <div className="page">
        <PageHeader title="Visual monitoring" />
        <SignInNotice what="shelf frames and detections" />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Visual monitoring"
        subtitle={
          <>
            Stage A finds every product-like box (generic detector, SKU-110K). Stage B classifies each crop into one of 28
            supported SKUs (MIMEX); anything below the confidence threshold stays <strong>UNKNOWN</strong>.
          </>
        }
      />

      <Card>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div className="row">
            <ShelfSelect shelves={shelves} shelfId={shelfId} onChange={setShelfId} />
            <label className="row small muted">
              Snapshot
              <select className="input" value={snapshotId ?? ""} onChange={(e) => setSnapshotId(e.target.value ? Number(e.target.value) : null)}>
                <option value="">Latest</option>
                {[...history].reverse().map((h) => (
                  <option key={h.snapshot_id} value={h.snapshot_id}>
                    #{h.snapshot_id} · {formatTime(h.captured_at)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {can("ingest") ? (
            isReplay ? (
              <div className="row">
                <span className="small muted">
                  {replay ? `Frame ${Math.min(replay.next_index + 1, replay.total_frames)} of ${replay.total_frames}${replay.next_frame ? ` · next ${replay.next_frame}` : " · finished"}` : ""}
                </span>
                <button className="btn-sm" disabled={busy || !replay?.next_frame} onClick={() => stepReplay(1)}>
                  Next frame
                </button>
                <button className="btn-sm secondary" disabled={busy || !replay?.next_frame} onClick={() => stepReplay(5)}>
                  Next 5
                </button>
                <button className="btn-sm secondary" disabled={busy} onClick={resetReplay}>
                  Rewind
                </button>
              </div>
            ) : (
              <div className="row">
                <label className="btn-sm" style={{ opacity: busy ? 0.5 : 1 }}>
                  Upload image
                  <input type="file" accept="image/jpeg,image/png,image/bmp,image/webp" hidden disabled={busy}
                    onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) uploadFile(f, false); }} />
                </label>
                <label className="btn-sm secondary" style={{ opacity: busy ? 0.5 : 1 }}>
                  Upload video
                  <input type="file" accept="video/mp4,video/quicktime,video/x-msvideo,video/webm,video/x-matroska" hidden disabled={busy}
                    onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) uploadFile(f, true); }} />
                </label>
                {samples.length > 0 && (
                  <select className="input" disabled={busy} value="" onChange={(e) => e.target.value && analyzeSample(e.target.value)}>
                    <option value="">Analyze a sample…</option>
                    {samples.map((s) => (
                      <option key={s.sample_id} value={s.sample_id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )
          ) : (
            <span className="small muted">Your role can view results but not submit frames.</span>
          )}
        </div>
        {isReplay && replay && <div className="small muted" style={{ marginTop: "8px" }}>{replay.note}</div>}
        {status && <div className={`status-line${status.error ? " error" : ""}`} style={{ marginTop: "8px" }}>{status.text}</div>}
      </Card>

      {!snap ? (
        <Card>
          <div className="empty">No snapshot for this shelf yet. {isReplay ? "Process a replay frame" : "Upload an image or analyze a sample"} to start.</div>
        </Card>
      ) : (
        <>
          <div className="grid-2" style={{ gridTemplateColumns: "minmax(0, 1.35fr) minmax(0, 1fr)" }}>
            <Card
              title={`Snapshot #${snap.snapshot_id}`}
              actions={
                <>
                  <OriginBadge origin={snap.data_origin} />
                  <ComparisonTag snap={snap} />
                </>
              }
            >
              <AuthImage path={snap.annotated_url ?? snap.raw_frame_url} alt={`Annotated frame for snapshot ${snap.snapshot_id}`} style={{ width: "100%", borderRadius: "8px", display: "block" }} />
              <div className="small muted" style={{ marginTop: "8px", lineHeight: 1.6 }}>
                {formatTime(snap.captured_at)} · {snap.source_type} · {snap.detector_version} + {snap.classifier_version} · detector ≥{" "}
                {snap.inference?.thresholds?.detector_confidence ?? "?"}, SKU ≥ {skuThreshold ?? "?"}
                {snap.inference?.inference_ms ? ` · ${Math.round(snap.inference.inference_ms)} ms on ${snap.inference.device}` : ""}
                <br />
                Green boxes: classified SKU. Amber boxes: UNKNOWN (below threshold or not one of the 28 supported SKUs).
              </div>
            </Card>

            <div className="page" style={{ gap: "16px" }}>
              <div className="grid-stats" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
                <div className="stat"><div className="stat-label">Detected</div><div className="stat-value">{snap.total_detected}</div></div>
                <div className="stat"><div className="stat-label">Classified</div><div className="stat-value">{snap.total_classified}</div></div>
                <div className="stat"><div className="stat-label">UNKNOWN</div><div className="stat-value">{snap.unknown_count}</div></div>
              </div>
              <Card>
                <BarList title="Visible count by SKU" items={Object.entries(snap.visible_counts).map(([label, value]) => ({ label, value }))} />
              </Card>
              {snap.zone_occupancy && Object.keys(snap.zone_occupancy).length > 0 && (
                <Card title="Shelf zones">
                  {Object.entries(snap.zone_occupancy).map(([name, z]) => (
                    <div key={name} className="row" style={{ justifyContent: "space-between", padding: "6px 0", borderBottom: "1px solid #1e293b", fontSize: "13px" }}>
                      <span>
                        <strong>{name}</strong>{" "}
                        <span className="muted small">
                          {z.classified_count ?? 0} classified · {z.unknown_count ?? 0} UNKNOWN
                        </span>
                      </span>
                      {z.occupied ? <Tag tone="good">Products visible</Tag> : <Tag tone="warning">No products visible</Tag>}
                    </div>
                  ))}
                </Card>
              )}
            </div>
          </div>

          <div className="grid-2">
            <Card>
              <ConfidenceHistogram
                title="Classifier confidence per detection"
                values={detections.filter((d) => d.crop_valid).map((d) => d.classifier_confidence)}
                threshold={skuThreshold}
              />
              <p className="small muted" style={{ marginTop: "8px" }}>
                High confidence does not guarantee a correct label: products outside the 28 trained SKUs can still be
                assigned a supported class with high confidence. Check crops below before trusting a count.
              </p>
            </Card>
            <ReviewQueue detections={detections} />
          </div>
        </>
      )}
    </div>
  );
}

function ComparisonTag({ snap }: { snap: Snapshot }) {
  const c = snap.comparison ?? {};
  if (c.comparable) return <Tag tone="good" title={`Compared with snapshot #${c.previous_snapshot_id}`}>Comparable with previous</Tag>;
  const reasons = (c.reasons ?? []).join("; ");
  return (
    <Tag tone="warning" title={reasons}>
      Not compared{reasons ? `: ${reasons}` : ""}
    </Tag>
  );
}

function ReviewQueue({ detections }: { detections: Detection[] }) {
  const [filter, setFilter] = useState<"all" | "unknown" | "low">("low");
  const [sku, setSku] = useState("");
  const [selected, setSelected] = useState<Detection | null>(null);

  const rows = detections
    .filter((d) => (filter === "unknown" ? d.is_unknown : filter === "low" ? d.is_unknown || d.classifier_confidence < LOW_CONFIDENCE : true))
    .filter((d) => !sku || (d.raw_classifier_class ?? d.predicted_class).toLowerCase().includes(sku.toLowerCase()))
    .sort((a, b) => a.classifier_confidence - b.classifier_confidence);

  return (
    <Card
      title={`Review queue (${rows.length})`}
      actions={
        <>
          <select className="input" value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
            <option value="low">UNKNOWN or confidence &lt; {LOW_CONFIDENCE}</option>
            <option value="unknown">UNKNOWN only</option>
            <option value="all">All detections</option>
          </select>
          <input className="input" placeholder="Class…" value={sku} onChange={(e) => setSku(e.target.value)} style={{ width: "120px" }} />
        </>
      }
    >
      {selected && (
        <div className="row" style={{ alignItems: "flex-start", marginBottom: "12px", gap: "14px" }}>
          <AuthImage path={selected.crop_url} alt="Selected crop" style={{ width: "120px", maxHeight: "180px", objectFit: "contain", borderRadius: "8px", background: "#0f172a" }} />
          <div style={{ fontSize: "12.5px", lineHeight: 1.6 }}>
            <div>
              <strong>{selected.predicted_class}</strong> {selected.is_unknown && selected.unknown_reason ? <span className="muted">({selected.unknown_reason})</span> : null}
            </div>
            <div className="muted">Detector confidence {selected.detector_confidence.toFixed(2)}</div>
            <div className="muted">Top predictions:</div>
            {(selected.top_k ?? []).map((t, i) => (
              <div key={i} className="tnum">
                {t.class_name} — {(t.confidence ?? 0).toFixed(2)}
              </div>
            ))}
            {!selected.crop_valid && <div className="status-line error">Crop rejected: {selected.crop_reason}</div>}
            <button className="btn-link" onClick={() => setSelected(null)}>Close</button>
          </div>
        </div>
      )}
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Crop</th>
              <th>Result</th>
              <th>Top class</th>
              <th className="num">Cls conf</th>
              <th className="num">Det conf</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 80).map((d) => (
              <tr key={d.detection_id} className={selected?.detection_id === d.detection_id ? "is-selected" : undefined} onClick={() => setSelected(d)} style={{ cursor: "pointer" }}>
                <td>
                  <AuthImage path={d.crop_url} alt={`Crop ${d.detection_id}`} style={{ width: "40px", height: "40px", objectFit: "cover", borderRadius: "6px" }} />
                </td>
                <td>
                  {d.is_unknown ? <Tag tone="warning">UNKNOWN</Tag> : <Tag tone="good">{d.predicted_class}</Tag>}
                  {d.is_unknown && (d.unknown_reason || d.crop_reason) && (
                    <div className="small muted">{(d.crop_reason ?? d.unknown_reason ?? "").replace(/_/g, " ")}</div>
                  )}
                </td>
                <td className="small">{d.raw_classifier_class ?? "-"}</td>
                <td className="num tnum">{d.classifier_confidence.toFixed(2)}</td>
                <td className="num tnum">{d.detector_confidence.toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length > 80 && <div className="small muted">Showing the 80 least confident of {rows.length}.</div>}
        {rows.length === 0 && <div className="empty">Nothing needs review under this filter.</div>}
      </div>
    </Card>
  );
}
