# Restock Radar architecture

Last updated 2026-12-07.

## Components

```text
 sources                       vision core                           persistence
 ───────                       ───────────                           ───────────
 upload image ─┐
 upload video ─┤  FrameSource  ┌──────────────┐   ┌───────────────┐   frames ─ detections
 replay folder ┼─────────────▶ │ quality gate │──▶│ Stage A detect │   shelf_snapshots
 local camera ─┘  (BGR frame)  └──────────────┘   │  (ROI only)    │   shelf_events
                                    │ reject      └───────┬───────┘   alerts
                                    ▼                     ▼
                          frame + event + alert   crops ─▶ Stage B classify (batched)
                                                          ▼
                                       UNKNOWN gating ─▶ counts ─▶ zones
                                                          ▼
                          comparability check + consistency rule ─▶ neutral events ─▶ alerts

 FastAPI (JWT + RBAC + store scoping) ─── Next.js dashboard
   │
   ├── /ai     text-to-SQL (sqlglot-validated, read-only, store-scoped), chat, summaries
   ├── /agents LangGraph orchestrator: tickets, rechecks, email drafts → human approval → SMTP
   └── Celery beat (DB broker): due rechecks every 60 s, daily monitoring, daily summary
```

## Vision and ingestion (`vision/`, `ingestion/`)

- **Sources.** All sources implement `FrameSource.read() -> Frame`:
  - `UploadSource` checks size, extension and magic bytes, and enforces a minimum side of 32 px.
  - `VideoSource` samples one frame every `FRAME_SAMPLE_INTERVAL_SECONDS` and skips frames that
    fail to decode.
  - `ReplaySource` reads files in name order, takes timestamps from the filenames, skips and
    records corrupt files, and keeps a per-camera cursor in memory.
  - `CameraSource` reads OpenCV device indexes or stream URLs.

  Every frame is normalized to BGR uint8.
- **`process_image_for_shelf`** is the single persistence path:
  1. Save the raw frame and its frame row.
  2. Apply the quality gate.
  3. Run the two-stage pipeline with the runtime thresholds and the shelf ROI.
  4. Store detections, the snapshot (thresholds, ROI bounds, latency, comparability verdict),
     events and alerts in one transaction.
- **Comparability.** Two snapshots are compared only when camera, image size, ROI bounds, model
  versions and both thresholds all match. Otherwise the snapshot records why it was not compared,
  and no change events are produced.
- **Consistency rule.** A per-SKU change becomes an event only after it has held for
  `consistency_frames` consecutive comparable snapshots. It fires once per stable change, so a
  one-frame dropout produces nothing.
- **Events.** The allowed event types are `possible_addition`, `possible_removal`,
  `count_changed`, `zone_empty`, `unknown_detected` and `low_quality_frame`. None of them asserts
  a sale.
- **Alerts.** Alerts are observational: `zone_empty`, `sku_not_visible`, `high_unknown_rate` and
  `low_quality_frame`. They are deduplicated against open alerts and can be acknowledged or
  dismissed with an audit record. An alert never contacts a supplier.

## API (`api/`)

- **Roles.** Every route except `/`, `/health` and `/auth/login` requires a JWT. Role groups:
  - all roles can read,
  - ingest: Admin, Manager, ML Engineer,
  - alerts: Admin, Manager, Floor Staff,
  - configure: Admin, Manager,
  - settings: Admin only.

  Shelves, frames, snapshots, detections and media are all scoped to the user's store, and
  another store's IDs return 404.
- **Media.** Images are served by record ID from `/media/...` and confined to the data folders.
  The old public `/static` mounts were removed. Responses carry URLs, never disk paths.
- **Runtime settings** go through an allowlist with type and range validation. Every change records
  its previous value in the audit log.

## Generative AI and agents (`ai/`, `agents/`)

- **Text-to-SQL.** Read-only and store-scoped. The sqlglot validator rejects:
  - anything other than a single `SELECT`,
  - `SELECT *` (except `COUNT(*)`),
  - queries over store tables without a `:store_id` filter,
  - path and checksum columns.

  It also enforces a row limit. On SQLite the query also runs under `PRAGMA query_only`.
- **LLM.** Google Gemini (`LLM_PROVIDER=gemini`, default model `gemini-2.5-flash`) through
  `langchain-google-genai`. Without an API key, or with `LLM_PROVIDER=mock`, a deterministic
  provider grounded in the query results is used and nothing leaves the machine. Tests always use
  the mock.
- **Agents.** Agent tools can create tickets, schedule rechecks and draft supplier emails.
  Sending an email needs an approval request that a human approves. SMTP is off by default.

## Storage (`db/`)

- **Database.** PostgreSQL is recommended; SQLite works for demos and tests. The `UTCDateTime`
  column type keeps timestamps timezone-aware on both.
- **Schema.** `init_db` runs `create_all`, applies the Alembic migrations and the views, and
  seeds demo data idempotently. Legacy forecasting tables are dropped if present.

## Frontend (`frontend/`)

Next.js 16 with Cache Components; every page is a client component.

- **Data loading:** the `api()` helper from `AuthContext` attaches the token and signs the user
  out on a 401. `useApiData` loads data inside effects without cascading renders.
- **Shared state:** the shelf and snapshot selections are shared between pages through a small
  `localStorage` store read with `useSyncExternalStore`.
- **Images:** `AuthImage` fetches protected images as blobs.
- **Charts:** hand-written SVG in `components/charts.tsx`:
  - a line chart with crosshair tooltip and click-to-compare,
  - a per-SKU bar list,
  - a confidence histogram with the threshold marked.

  Each chart has a table view. The palette was validated for colour-vision deficiency against
  the card surface.
