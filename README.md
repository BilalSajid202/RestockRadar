# Restock Radar

Restock Radar watches retail shelves through a camera (or uploaded images, videos, or a folder
replay) and reports **what products are visible**. It has three layers:

1. **Vision core.** Two-stage YOLO. A generic product detector (trained on SKU-110K) finds every
   product-like box. A crop classifier (trained on MIMEX, 28 packaged SKUs) labels each box or leaves
   it **UNKNOWN** when it is not confident.
2. **Generative AI assistant.** Answers questions about the stored observations (English and Urdu)
   through validated, read-only, store-scoped SQL, and writes daily and weekly summaries.
3. **Agent workflows.** Inspection tickets, scheduled camera rechecks, and supplier email drafts
   that are only sent after a human approves them.

What the numbers mean:

- A count is the number of products **visible in the camera view**. It is not store or back-room
  inventory.
- A count that drops is a `possible_removal`, never a sale. Occlusion, lighting, camera movement
  and detection misses also make counts drop.
- Every stored number is labelled with where its data came from: `public_dataset`, `local_test`
  or `real_store`. All results in this repository are `local_test` or `public_dataset`. Nothing
  here has been measured on a real store's shelves.
- The models were trained on public datasets. Read
  [backend/docs/MODEL_CARD.md](backend/docs/MODEL_CARD.md) before trusting a per-SKU count.

## Repository layout

```text
RestockRadar/
├── backend/
│   ├── alembic/              # schema migrations (applied automatically on start)
│   ├── data/
│   │   ├── replay/           # replay sequence + manifest.json (edited demo frames)
│   │   ├── raw/ annotated/   # frames and annotated outputs written at runtime
│   ├── docs/                 # MODEL_CARD.md, DATA_CARD.md
│   ├── models/               # detector/ + classifier/ weights, class_names.json, registry.json
│   ├── scripts/              # evaluation, replay builder, standalone pipeline test
│   ├── src/shelfwatcher/
│   │   ├── vision/           # detector, classifier, crops, zones, counting, comparison
│   │   ├── ingestion/        # upload / video / replay / camera sources, quality gate, persistence
│   │   ├── models/           # model registry + checksum verification
│   │   ├── api/              # FastAPI app, routes, auth dependencies, serializers
│   │   ├── ai/               # LLM provider, text-to-SQL + validator, chat, summaries
│   │   ├── agents/           # LangGraph orchestrator and tools (tickets, rechecks, email)
│   │   ├── services/         # analytics, audit
│   │   ├── tasks/            # Celery app and periodic tasks
│   │   └── db/               # SQLAlchemy models, views, init + seed
│   ├── tests/                # unit, integration, security, chatbot, agent
│   └── run.py
├── frontend/                 # Next.js 16 / React 19 dashboard
├── docs/                     # ARCHITECTURE.md, DECISIONS.md, MILESTONE_1_REPORT.md (historical)
└── PROJECT_CONTEXT_YOLO_UPDATED.md
```

## Requirements

- Python 3.10+ (developed on 3.12), CPU only; no GPU needed.
- Node.js 20+.
- PostgreSQL 14+ is recommended. SQLite also works for a quick local demo
  (`DATABASE_URL=sqlite:///./shelfwatcher.db`).
- No Docker and no Redis. Celery uses the database as its broker.
- Model weights in `backend/models/detector/v1/best.pt` and `backend/models/classifier/v1/best.pt`.
  They are not committed. Their SHA-256 checksums are in `backend/models/registry.json`, and the
  API reports a missing or mismatched file at startup and in `/health`.

## Setup (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env      # then set DATABASE_URL and, for production, JWT_SECRET_KEY
```

The assistant uses Google Gemini. Put your Gemini API key (from Google AI Studio) in
`backend/.env` as `LLM_API_KEY=...`; `LLM_MODEL` defaults to `gemini-2.5-flash`. With no key the
assistant still works through a deterministic offline fallback that only restates query results.

```powershell
cd ..\frontend
npm install
```

## Run

```powershell
# Terminal 1: API on http://127.0.0.1:8000 (docs at /docs)
cd backend
python run.py            # creates/migrates the schema and seeds demo data (idempotent)

# Terminal 2: dashboard on http://localhost:3000
cd frontend
npm run dev
```

The frontend calls `http://127.0.0.1:8000` by default. Set `NEXT_PUBLIC_API_BASE` to change this,
and keep the browser origin in the backend's `CORS_ORIGINS`.

Demo accounts (seeded; change them outside a demo):

| Email | Password | Role |
|---|---|---|
| admin@shelfwatcher.local | admin123 | Admin |
| manager@shelfwatcher.local | manager123 | Manager |
| staff@shelfwatcher.local | staff123 | Floor Staff |
| ml@shelfwatcher.local | mlengineer123 | ML Engineer |
| viewer@shelfwatcher.local | viewer123 | Read-only |

### Five-minute demo

1. Sign in as the manager and open **Visual monitoring**.
2. Choose **Replay Demo Shelf R1** and press **Next frame** a few times. It takes about 2 s per frame
   on a laptop CPU.
3. The 12 bundled frames are edited copies of one shelf photo
   ([manifest](backend/data/replay/manifest.json)):
   - frames 3 and 5 remove products,
   - frame 6 is a one-frame dropout that the consistency rule should ignore,
   - frame 9 restocks,
   - frame 11 is dark and is rejected by the quality gate.
4. Open **History & alerts**:
   - the visible-count chart; click two points to compare those snapshots,
   - the neutral events,
   - the alerts, each with its evidence image.
5. **Main Monitored Shelf A1** accepts your own image or video uploads, plus one bundled sample photo.

The replay cursor is kept in memory, so it starts again at frame 1 after the API restarts.

### Background jobs (optional)

Celery runs the due camera rechecks every minute, the daily monitoring workflow, and the daily
summary. On Windows use the solo pool:

```powershell
cd backend
celery -A src.shelfwatcher.tasks.celery_app:celery_app worker --pool=solo -l info
celery -A src.shelfwatcher.tasks.celery_app:celery_app beat -l info
```

## Tests and checks

```powershell
cd backend
python -m pytest -q          # 60 tests; uses a throw-away SQLite DB, never your .env database
cd ..\frontend
npx tsc --noEmit; npx eslint src; npm run build
```

- Set `TEST_DATABASE_URL` to run the suite against a dedicated PostgreSQL test database.
- `tests/integration/test_yolo_e2e.py` and `tests/unit/test_vision_edge_cases.py` load the real
  model weights.
- The other observation tests use a scripted pipeline so that their assertions don't depend on
  model output.

## Evaluation scripts

```powershell
cd backend
# Latency, detection and UNKNOWN rates on a folder (default: data/replay); optional count MAE
python scripts\evaluate_pipeline.py --runs 3 --out reports\eval.json
python scripts\evaluate_pipeline.py --images my_frames --ground-truth my_counts.json

# Rebuild the replay sequence from any shelf photo (writes manifest.json)
python scripts\build_replay_sequence.py --source my_shelf.jpg --out data\replay --clean

# One-image smoke test of the two-stage pipeline
python scripts\test_yolo_pipeline.py
```

## Main API endpoints

Every endpoint except `/`, `/health` and `/auth/login` needs a bearer token. Results are limited to
the user's store. The full list is at `/docs`.

| Area | Endpoints |
|---|---|
| Shelves | `GET /shelves`, `GET /shelves/{id}/state?snapshot_id=`, `GET /shelves/{id}/history`, `POST /shelves/{id}/upload`, `POST /shelves/{id}/upload-video`, `POST /shelves/{id}/samples/{sample}/analyze` |
| Ingestion | `POST /frames`, `POST /videos`, `POST /sources/{id}/capture`, `GET/POST /replay/status|step|reset` |
| Observations | `GET /snapshots`, `GET /detections?unknown_only=&max_confidence=`, `GET /events`, `GET /alerts`, `POST /alerts/{id}/acknowledge|dismiss` |
| Media | `GET /media/frames/{id}`, `/media/snapshots/{id}/annotated`, `/media/detections/{id}/crop` (served by ID, never by path) |
| Models | `GET /models` (provenance, checksum check, active thresholds), `GET /skus` |
| Analytics | `GET /analytics/overview`, `/analytics/history`, `/analytics/events`, `/analytics/compare` |
| Assistant | `POST /ai/chat`, `POST /ai/summary`, `GET /ai/sessions` |
| Agents | `POST /agents/run`, `/tickets`, `/approvals/{id}/approve|reject`, `/rechecks`, `/emails` |
| Admin | `GET/PUT /admin/settings/{key}`, `POST /admin/shelves`, `PUT /admin/shelves/{id}/roi`, zones, sources, suppliers, `GET /admin/audit-logs` |

## Further reading

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data flow, and the safety rules.
- [docs/DECISIONS.md](docs/DECISIONS.md): decision log.
- [backend/docs/MODEL_CARD.md](backend/docs/MODEL_CARD.md) and
  [backend/docs/DATA_CARD.md](backend/docs/DATA_CARD.md): models, data, measured behaviour and limits.
