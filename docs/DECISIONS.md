# Decision log

The single log for the project. It merges the former `docs/DECISIONS.md` and
`backend/docs/DECISIONS.md`. Entries dated 2026-10 describe the retired forecasting and
procurement design and are kept for history.

| Date | Decision | Reason |
|---|---|---|
| 2026-10-07 | Default the Celery broker to the SQLAlchemy/DB broker | Async tasks on Windows with no Docker and no Redis |
| 2026-10-08 | Quality gate: brightness [40, 230], Laplacian variance ≥ 50, ≤ 60% identical pixels | Reject unusable frames instead of reporting them as empty shelves |
| 2026-10-08 | Two-frame stability filter on state changes | Ignore single-frame jitter and detection dropouts (kept today as `consistency_frames`) |
| 2026-10-08 | Separate `frontend/` (Next.js) and `backend/` (FastAPI) | Decouple the UI from inference and ingestion |
| 2026-10-08 | *(retired)* 12-class synthetic mini-shelf dataset, LSTM demand forecasting, reorder engine, auto-procurement agent | Original "see → predict → act" design |
| 2026-11-25 | Reframe to two-stage YOLO visible-shelf monitoring (`PROJECT_CONTEXT_YOLO_UPDATED.md`); remove forecasting and procurement | Visible counts can't support demand forecasts or orders |
| 2026-11-25 | Reuse the Kaggle-trained `product_detector.pt` (SKU-110K) and `sku_classifier.pt` (MIMEX, 28 SKUs); verify the class map 1:1 | No retraining needed to deliver the pipeline |
| 2026-11-25 | Re-introduce a GenAI assistant and human-approved agent workflows on top of the vision core | Product scope chosen by the team; supersedes the YOLO-only rule. Forecasting and automatic orders stay out |
| 2026-11-25 | Backend-owned authorization: JWT/RBAC, read-only SQL validation, persisted human approval before any email | The LLM orchestrates but never authorizes |
| 2026-11-25 | Alembic for schema changes | Replace destructive table drops |
| 2026-12-07 | Comparability check (camera, image size, ROI, model versions, thresholds) before any change event | Deltas across different conditions are meaningless |
| 2026-12-07 | Consistency rule fires once per stable change after `consistency_frames` comparable snapshots | One-frame dropouts must not create events, and a lasting change must not repeat every frame |
| 2026-12-07 | Runtime thresholds come from the settings table, validated against an allowlist, and are recorded on every snapshot | Admins can tune them, and every number stays traceable |
| 2026-12-07 | Serve media only by record ID through authenticated `/media` routes; remove `/static` mounts | Frames can show people; disk paths must not leak |
| 2026-12-07 | Observational alerts are deduplicated against open alerts and can be acknowledged or dismissed with an audit record | Avoid alert floods; keep accountability |
| 2026-12-07 | Support SQLite alongside PostgreSQL (`UTCDateTime` type, dialect-aware SQL validation) | Tests and demos run without a database server; production keeps PostgreSQL |
| 2026-12-07 | Test suite runs on a throw-away SQLite DB by default | Tests must never write to the developer's database |
| 2026-12-07 | Replace the flat synthetic replay frames with a sequence edited from a real shelf photo, plus a manifest | The SKU-110K detector finds nothing in flat renderings (0 detections measured), so the demo showed nothing |
| 2026-12-07 | Document that classifier confidence does not reject out-of-catalogue products | Measured: unsupported creamers classified as `colgate_toothpaste`; see MODEL_CARD |
| 2026-12-07 | Remove dead modules (`vision/tracker.py`, `vision/events.py`, `ingestion/phone.py`, broken `ingestion/privacy.py`, `simulation/`, `/sim` routes, forecasting scripts, `data/yolo`, `data/sim`) | They belonged to the retired design or no longer imported |
| 2026-12-07 | Hand-written SVG charts, no chart library | Few charts, full control over accessibility and styling, no new dependency |
| 2026-12-07 | Use Google Gemini as the assistant's LLM (`gemini-2.5-flash`); remove the OpenAI provider and `langchain-openai` | Team choice of API key; the mock provider remains the offline fallback and the test default |
