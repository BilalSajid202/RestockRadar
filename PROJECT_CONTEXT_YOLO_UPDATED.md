# PROJECT_CONTEXT.md — Restock Radar / Shelf Watcher
## YOLO Visible-Shelf Monitoring with a Human-Approved Assistant Layer

> **Audience:** AI coding, data-science, and analysis agents working on this project.
>
> **How to use:** Read this document before changing code. Follow the operating rules and milestones. Do not silently invent business rules, dataset labels, model capabilities, or performance claims. Record unresolved decisions under **Open Questions**.
>
> **Status (2026-12-07):** Milestones M0–M8 and M10 are implemented; M9 (tracking) was deliberately not built. The team kept a GenAI assistant and a human-approved agent layer on top of the vision core, which supersedes the original YOLO-only rule (see rules 3–4 and `docs/DECISIONS.md`). For how the running system works, read `README.md` and `docs/ARCHITECTURE.md`; for model and data facts, `backend/docs/MODEL_CARD.md` and `backend/docs/DATA_CARD.md`.

---

## 0. Agent Operating Rules

1. **Understand before building.** Read this document, inspect the current repository and notebook outputs, then summarize the architecture and assumptions before making structural changes.
2. **Work milestone by milestone.** Complete the acceptance checks for a milestone before starting the next one.
3. **Vision core first, no forecasting.** The product is a computer-vision shelf-monitoring system. The GenAI assistant and agent layer sit on top of it and only read or act on what the vision core measured. Do not reintroduce LSTM, TFT, time-series forecasting, demand prediction, stockout-time prediction, or forecasting baselines.
4. **No automatic purchasing.** Do not create purchase orders, reorder quantities, or anything that orders stock. Agents may create tickets, schedule rechecks, and draft supplier emails, but an email is sent only after a human approves a persisted approval request. The backend authorizes every action; the LLM never does.
5. **No Docker.** Use a Python virtual environment and native installs.
6. **No live store camera is assumed.** Support uploaded images/videos, folder replay, and a locally available camera. Public datasets are for development, not proof of real-store performance.
7. **Visible shelf state is not total inventory.** The system estimates what is visible in the configured camera view. It cannot see back-room stock or guarantee the store's total on-hand inventory.
8. **Disappearance is not proof of a sale.** A product that vanishes between frames may have been sold, moved, occluded, or missed by the detector. Use neutral event names such as `possible_removal`.
9. **Unknown is a valid result.** If the classifier is uncertain or the crop is unsupported, return `UNKNOWN`; do not force a SKU prediction.
10. **Every displayed measurement must be traceable** to a frame, model version, inference result, and database record. Do not invent values.
11. **Model and dataset provenance are mandatory.** Record source, license, version, class mapping, split strategy, and evaluation data origin.
12. **Evaluation honesty.** Label results as `public_dataset`, `local_test`, or `real_store`. Never present public-dataset metrics as real-store performance.
13. **Prefer simple, testable code.** Keep model loading, image processing, inference, persistence, and UI concerns separate.
14. **Ask when ambiguous.** Add unresolved business rules to Section 23 instead of silently choosing.
15. **Keep a decision log** in `docs/DECISIONS.md` with date, decision, and reason.

---

## 1. One-Paragraph Summary

**Restock Radar**, working name **Shelf Watcher**, is a YOLO-based visual shelf-monitoring application. It accepts a live camera frame, video, uploaded image, or replayed image sequence; detects generic product instances with a YOLO object detector; crops each detected product; classifies each crop into a known SKU with a separate YOLO classification model; aggregates visible SKU counts and shelf occupancy; compares successive observations; and displays the measured shelf state in a Next.js dashboard with observational alerts. A GenAI assistant answers questions about the stored observations through validated, read-only, store-scoped SQL, and an agent layer can open tickets, schedule rechecks, and draft supplier emails that a human must approve before they are sent. The system reports what it can see in the camera view, with confidence and model provenance. It does not forecast demand, predict when a stockout will occur, infer total store inventory, decide that a disappearance was definitely a sale, or place orders.

## 2. Problem, Goals, and Non-Goals

### Problem

Manual shelf checks are slow and inconsistent. A manager may not know that a product facing is empty or that the visible shelf quantity has changed. POS data alone cannot show whether products are physically present on the shelf, misplaced, or obscured.

### Goals

| ID | Goal | Measurement |
|---|---|---|
| G1 | Detect visible product instances | Detector precision, recall, mAP50 and mAP50-95 on a documented test set |
| G2 | Recognize supported SKUs | Top-1 / top-5 accuracy, per-class precision and recall, confusion matrix |
| G3 | Estimate visible SKU counts | Exact-count accuracy, MAE, and per-SKU count error on annotated shelf scenes |
| G4 | Estimate shelf occupancy | Agreement with manually annotated occupied/empty zones, where zones are configured |
| G5 | Detect meaningful visual changes | Precision/recall of possible additions and possible removals against reviewed frame pairs |
| G6 | Keep results auditable | Every result records frame, timestamp, camera/source, detector version, classifier version, and thresholds |
| G7 | Provide useful monitoring | Dashboard shows latest state, confidence, unknowns, history, and configurable alerts |
| G8 | Run on available hardware | Train in Kaggle GPU; support local CPU inference with documented throughput |

**Targets are not assumed to be achieved.** Set numeric acceptance thresholds only after establishing a reproducible baseline on a representative validation set.

### Non-goals

- LSTM, TFT, time-series forecasting, demand prediction, sales prediction, or stockout-time prediction.
- Automated reorder points, safety-stock calculations, purchasing, or purchase orders.
- Supplier communication without human approval. Drafted emails are sent only after an approval request is approved, and SMTP is off by default.
- LLM-generated SQL that writes to the database, or LLM output that authorizes an action. Agent tools write only through backend services that check the user's role and store.
- POS replacement, payment processing, invoicing, or customer identification.
- Face recognition or biometric identification.
- Back-room inventory estimation or guaranteed total on-hand stock.
- Claiming that a disappearance is a sale.
- Sub-second, enterprise-scale multi-camera video analytics in the initial prototype.

---

## 3. System Mental Model

| Layer | Responsibility | Main components |
|---|---|---|
| Input | Obtain images or frames | Upload, video reader, folder replay, optional local camera |
| Vision | Detect generic products and classify each crop | YOLO detector, crop/preprocessing, YOLO classifier |
| Shelf state | Aggregate visible counts and occupancy | SKU aggregation, shelf zones, frame comparison |
| Application | Store and expose results | PostgreSQL (or SQLite), SQLAlchemy, Alembic, FastAPI with JWT/RBAC |
| Assistant and agents | Answer questions about observations; open tickets, rechecks, and approval-gated email drafts | Text-to-SQL with sqlglot validation, Google Gemini (mock fallback without a key), LangGraph, Celery beat |
| Presentation | Let users inspect the current and previous shelf state | Next.js dashboard, alerts, image overlays, SVG charts |

**Core flow**

```text
Image / Video / Camera / Folder Replay
                 |
                 v
          Frame validation
                 |
                 v
       Model A: YOLO detector
       generic `product` boxes
                 |
                 v
       Crop each detected box
                 |
                 v
       Model B: YOLO classifier
       SKU label + confidence
                 |
                 v
     UNKNOWN / confidence filtering
                 |
                 v
       SKU counts + shelf zones
                 |
                 v
   Snapshot + frame-to-frame comparison
                 |
                 v
       Database / API / Dashboard
```

The detector and classifier are separate model artifacts. Do not assume the detector knows individual SKU identities.

---

## 4. Glossary

| Term | Definition |
|---|---|
| SKU | A distinct sellable product identity, such as a specific brand, variant, and pack size. |
| Product instance | One visible physical package in a frame. |
| Detector | YOLO object-detection model that returns bounding boxes for generic products. |
| Classifier | YOLO image-classification model that assigns a SKU class to a cropped product image. |
| Two-stage pipeline | Detect generic product boxes first, then classify each crop as a SKU. |
| Bounding box | Coordinates around a detected object, typically `x1, y1, x2, y2`. |
| Confidence | Model score associated with a detection or classification. It is not automatically a calibrated probability. |
| Crop | Image region extracted from a detected bounding box. |
| ROI | Region of interest: a configured image area containing a shelf or shelf section. |
| Shelf zone | A named polygon or region within an ROI used to group observations. |
| Planogram | Optional intended shelf arrangement. It may support occupancy checks but is not required for basic SKU counting. |
| Visible count | Number of classified product instances visible in the camera view. |
| Occupancy | Whether a configured zone appears occupied; do not equate this automatically with exact facing count. |
| Snapshot | A persisted observation of a frame or time window, including counts and metadata. |
| Frame | One decoded image from a video or camera stream. |
| Track ID | Optional identity assigned across frames by a tracker. Not required for the initial MVP. |
| Detection miss | A product is not detected in a frame; this may be caused by occlusion, blur, lighting, or model error. |
| Possible removal | A product count appears to decrease between observations; this is not proof of a sale. |
| Possible addition | A product count appears to increase between observations. |
| UNKNOWN | A crop cannot be assigned confidently to a supported SKU. |
| Model version | Immutable identifier for detector or classifier weights and their configuration. |
| Dataset split | Train, validation, or test partition. Related images must not leak across splits. |
| Domain gap | Difference between training images and real camera shelf images. |
| Replay source | A timestamped sequence of stored frames used to simulate a camera input. |

---

## 5. Users and Roles

| Role | Capabilities |
|---|---|
| Admin | Configure users, cameras/sources, shelves, zones, SKU catalog, thresholds, and model versions |
| Manager | View dashboard, shelf snapshots, count changes, and alerts |
| Floor Staff | View the shelf areas and SKUs flagged for inspection |
| ML Engineer | Inspect datasets, train models, register versions, and review metrics |
| Read-only | View permitted dashboards and history |

No supplier or procurement role exists. Approving a drafted supplier email is a Manager or Admin action. In the implementation, users belong to a store and every query is scoped to it. Permissions are grouped:
- all roles can read;
- ingest: Admin, Manager, ML Engineer;
- alerts: Admin, Manager, Floor Staff;
- configure: Admin, Manager;
- runtime settings: Admin only.

---

## 6. Technology Stack

| Concern | Choice |
|---|---|
| Language | Python 3.10+ |
| Detection | Ultralytics YOLOv8 object detection |
| SKU recognition | Ultralytics YOLO classification |
| Deep learning | PyTorch |
| Image/video processing | OpenCV, Pillow, NumPy |
| Dataset preparation | Done in Kaggle notebooks (not in this repository) |
| Training environment | Kaggle Notebook with GPU enabled |
| Local inference | CPU first; CUDA only when available |
| Optional export | ONNX after PyTorch inference is validated (not done) |
| Database | PostgreSQL 15+ recommended; SQLite for tests and demos. SQLAlchemy 2.0 and Alembic |
| API | FastAPI, JWT auth, role groups, store scoping |
| Dashboard | Next.js 16 and React 19 (`frontend/`), hand-written SVG charts |
| Assistant | sqlglot SQL validation; Google Gemini via `langchain-google-genai` (`gemini-2.5-flash`), deterministic mock when no key is set |
| Agents | LangGraph orchestrator; Celery beat with the SQLAlchemy DB broker (no Redis) |
| Configuration | `.env` and `pydantic-settings` |
| Tests | pytest (throw-away SQLite database by default) |
| Code quality | Ruff; ESLint and `tsc` for the frontend |
| Packaging | `venv`, `requirements.txt`, `npm`; native installs, no Docker |

Celery, LangGraph, and the LLM layer were added when the team chose to keep the assistant and agent layer (2026-11-25, `docs/DECISIONS.md`). Do not add Redis or other services without recording a decision.

---

## 7. Dataset and Model Strategy

### 7.1 Model A — Generic Product Detector

**Purpose:** Locate product packages in dense shelf images.

- Architecture: YOLOv8 detection model, initially `yolov8n.pt` or another small model appropriate to available compute.
- Initial dataset candidate: **SKU-110K**.
- Target label: generic product instances, not individual SKU names.
- Output: bounding boxes, generic class, confidence.
- Evaluate on a held-out test set that has not been used for training or threshold tuning.

References:
- Ultralytics dataset documentation: https://docs.ultralytics.com/datasets/detect/sku-110k
- Original project: https://github.com/eg4000/SKU110K_CVPR19

### 7.2 Model B — SKU Classifier

**Purpose:** Identify the SKU represented by a cropped product image.

- Architecture: YOLOv8 classification model, initially `yolov8n-cls.pt`.
- Initial dataset candidate: MIMEX (`Anilot/MIMEX`) or another verified product classification dataset.
- Output: SKU/class label and confidence.
- The classifier must support an `UNKNOWN` outcome when confidence is below the configured threshold or the crop is unsuitable.
- Verify the current dataset card, class names, split structure, image quality, and license before training. Do not assume a dataset's classes map directly to the store's SKU catalog.

Dataset reference: https://huggingface.co/datasets/Anilot/MIMEX

### 7.3 Other Candidate Datasets

These are candidates for inspection, not guaranteed compatible training inputs:

| Dataset | Potential use | Important limitation |
|---|---|---|
| Products-6K | Product/SKU recognition research | Verify annotations, image grouping, license, and usable class coverage |
| GroZi-120 / GroZi-3.2K | Grocery product recognition | Check whether images and labels match the intended crop-classification task |
| Supermarket Shelves Dataset (Humans in the Loop) | Shelf imagery and possible detection experiments | Inspect label format, class semantics, and license |
| Roboflow Universe product-detection datasets | Additional generic detector data | Each project has its own annotations and license; inspect individually |

References:
- Products-6K: https://zenodo.org/records/4428917
- GroZi: https://github.com/lannguyen0910/GroZi-120
- Humans in the Loop: https://humansintheloop.org/resources/datasets/supermarket-shelves-dataset/
- Roboflow Universe: https://universe.roboflow.com/use-cases/product-detection

### 7.4 Dataset Rules

1. Inspect the dataset card and files before writing conversion code.
2. Record the exact dataset revision/date, source URL, license, and any usage restrictions.
3. Inspect class labels programmatically. Never hardcode class names based on an old description.
4. Keep a mapping file from dataset class names to internal SKU IDs. Only create mappings that are supported by evidence.
5. Split by product identity, capture session, or source image group where possible. Avoid near-duplicate leakage between train and test.
6. Keep the test set untouched until final evaluation.
7. Do not merge incompatible label taxonomies without an explicit mapping.
8. Keep `UNKNOWN` for unsupported products and uncertain crops.
9. Public product catalog images may look very different from shelf-camera crops. Measure this domain gap.
10. Do not claim real-store performance from public datasets.

### 7.5 Training and Inference Flow

```python
# Conceptual pipeline; implementation belongs in src/shelfwatcher/vision/

detections = detector.predict(frame)

for detection in detections:
    crop = crop_product(frame, detection.xyxy)
    prediction = classifier.predict(crop)

    if prediction.confidence < SKU_CONFIDENCE_THRESHOLD:
        sku_id = "UNKNOWN"
    else:
        sku_id = map_class_to_sku(prediction.class_name)

    save_observation(
        bbox=detection.xyxy,
        detector_confidence=detection.confidence,
        sku_id=sku_id,
        classifier_confidence=prediction.confidence,
    )
```

This is illustrative pseudocode. Use typed data structures and explicit error handling in production code.

### 7.6 Evaluation

**Detector**
- Precision, recall, mAP50, mAP50-95.
- Inspect false positives and false negatives on dense shelf scenes.
- Evaluate at the intended inference image size.

**Classifier**
- Top-1 and top-5 accuracy.
- Per-class precision/recall and confusion matrix.
- Report class imbalance and unsupported-class behavior.
- Evaluate both clean product images and detector-generated crops where available.

**End-to-end shelf pipeline**
- Exact visible SKU count accuracy.
- Count MAE per SKU and per frame.
- SKU-level precision/recall on shelf scenes.
- UNKNOWN rate and false confident classification rate.
- Performance by lighting, distance, occlusion, packaging variant, and camera angle.
- Inference latency and throughput on the target CPU.

A strong classifier score on clean catalog images does not prove that the complete shelf pipeline counts products accurately. End-to-end evaluation is required.

---

## 8. Repository Structure

This is the structure as implemented (2026-12-07). The original target layout put everything in one Python package with a Streamlit UI; the repository instead splits a FastAPI backend from a Next.js frontend.

```text
RestockRadar/
├── PROJECT_CONTEXT_YOLO_UPDATED.md
├── README.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DECISIONS.md               # the single decision log
│   └── MILESTONE_1_REPORT.md      # historical (retired forecasting design)
├── backend/
│   ├── run.py                     # migrate + seed, then serve on :8000
│   ├── requirements.txt
│   ├── .env.example
│   ├── alembic.ini, alembic/
│   ├── docs/
│   │   ├── DATA_CARD.md
│   │   └── MODEL_CARD.md
│   ├── models/
│   │   ├── detector/v1/best.pt    # SKU-110K generic product detector
│   │   ├── classifier/v1/best.pt  # MIMEX 28-class SKU classifier
│   │   ├── class_names.json
│   │   └── registry.json
│   ├── data/
│   │   ├── replay/                # 12 edited demo frames + manifest.json
│   │   ├── raw/, annotated/, crops/   # runtime outputs
│   ├── trained/                   # demo shelf photo
│   ├── scripts/
│   │   ├── build_replay_sequence.py
│   │   ├── evaluate_pipeline.py
│   │   └── test_yolo_pipeline.py
│   ├── src/shelfwatcher/
│   │   ├── config.py, clock.py
│   │   ├── auth/security.py
│   │   ├── db/                    # models.py, session.py, init_db.py
│   │   ├── ingestion/             # base, upload, video, replay, camera, quality, pipeline
│   │   ├── vision/                # detector, classifier, crops, pipeline, counting, zones, comparison, schemas
│   │   ├── models/registry.py
│   │   ├── services/              # analytics_service, audit_service
│   │   ├── ai/                    # text_to_sql, sql_validator, llm_provider, chat/summary services
│   │   ├── agents/                # LangGraph orchestrator, tools/, workflows/
│   │   ├── tasks/                 # Celery app and beat tasks
│   │   └── api/                   # main.py, deps.py, serializers.py, routes/
│   └── tests/                     # unit, integration, security, chatbot, agent
└── frontend/                      # Next.js dashboard
    └── src/
        ├── app/                   # overview, monitoring, analytics, assistant, agents, admin
        ├── components/            # AppShell, AuthImage, charts, ui
        ├── context/AuthContext.tsx
        └── lib/                   # api, types, store, useApiData
```

There is no `vision/tracker.py` and no `shelf/` package: tracking was not built (Section 9.11), and shelf state and alerts live in `ingestion/pipeline.py`.

---

## 9. Module Responsibilities and Interfaces

### 9.1 Configuration — `config.py`

Responsibilities:
- Read environment variables.
- Validate model paths and thresholds.
- Select `cpu` by default unless a supported accelerator is explicitly configured.
- Keep secrets out of source control.

Suggested settings:

```python
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    detector_weights: str = "models/detector/v1/best.pt"
    classifier_weights: str = "models/classifier/v1/best.pt"
    detector_confidence: float = 0.25
    sku_confidence: float = 0.60
    detector_image_size: int = 640
    classifier_image_size: int = 224
    inference_device: str = "cpu"
    frame_sample_interval_seconds: float = 1.0
    database_url: str = "sqlite:///./shelfwatcher.db"

    class Config:
        env_file = ".env"
```

Thresholds above are initial configuration defaults, not validated production values. Tune them using validation data. In the implementation, `DETECTOR_CONFIDENCE` and `SKU_CONFIDENCE` can be overridden at runtime by an Admin through the `settings` table; the values used are recorded on every snapshot.

### 9.2 Ingestion — `ingestion/`

Responsibilities:
- Accept uploaded images and videos.
- Read a directory of images in stable filename/time order.
- Optionally read from a local camera.
- Normalize frames to a documented color space and shape.
- Attach source ID, timestamp, and frame ID.
- Reject unsupported formats and report unreadable frames.

Suggested interface:

```python
class FrameSource:
    def open(self) -> None: ...
    def read(self): ...
    def close(self) -> None: ...
```

Provide implementations for upload, video, folder replay, and optional local camera. A failed frame read must not crash the full replay loop.

### 9.3 Image Quality — `ingestion/quality.py`

Check:
- Empty or corrupt image.
- Very small dimensions.
- Excessive blur where measurable.
- Over/under-exposure where measurable.
- Unsupported color channels.

Return warnings and quality metadata. Do not silently discard frames without recording why.

### 9.4 Detector — `vision/detector.py`

Responsibilities:
- Load the detector once and reuse it.
- Run inference on a frame.
- Return generic product boxes and detector confidence.
- Clip coordinates to image boundaries.
- Handle empty detections.

Suggested interface:

```python
def detect_products(frame) -> list["Detection"]:
    """Return generic product detections for one frame."""
```

Do not add SKU classes to the detector unless the project explicitly changes to a SKU-annotated detection dataset and records that architectural decision.

### 9.5 Crop Extraction — `vision/crops.py`

Responsibilities:
- Convert detector coordinates into valid image slices.
- Add configurable padding if useful.
- Reject zero-area and excessively small crops.
- Preserve the original bounding box and crop metadata.
- Optionally save crops for human review and future dataset curation.

### 9.6 Classifier — `vision/classifier.py`

Responsibilities:
- Load the classifier once and reuse it.
- Predict SKU class for each crop.
- Return top-k predictions and confidence.
- Map known class names to internal SKU IDs.
- Return `UNKNOWN` for unsupported or low-confidence predictions.

Suggested interface:

```python
def classify_product_crop(crop) -> "ClassificationResult":
    """Return SKU prediction, confidence, and optional top-k candidates."""
```

Do not treat the model confidence as a calibrated probability unless calibration has been measured.

### 9.7 Two-Stage Pipeline — `vision/pipeline.py`

Responsibilities:
1. Validate a frame.
2. Run generic product detection.
3. Extract crops.
4. Classify each crop.
5. Apply confidence and crop-quality rules.
6. Return a structured frame result.
7. Optionally render annotated output for inspection.

Suggested result fields:

```text
FrameResult
  frame_id
  source_id
  captured_at
  image_width
  image_height
  detector_model_version
  classifier_model_version
  detections[]
    bbox
    detector_confidence
    crop_quality
    predicted_class
    sku_id_or_UNKNOWN
    classifier_confidence
```

### 9.8 Counting — `vision/counting.py`

Responsibilities:
- Count classified detections per SKU for a frame.
- Keep UNKNOWN count separate.
- Support optional filtering by shelf zone.
- Avoid counting a detection twice within one frame.
- Return visible counts, not total store inventory.

Suggested interface:

```python
def aggregate_visible_counts(frame_result, zones=None) -> dict[str, int]:
    ...
```

### 9.9 Shelf Zones — `vision/zones.py`

Responsibilities:
- Store polygon or rectangular ROIs.
- Assign detections to zones using a documented rule, such as box-center inclusion or intersection-over-area.
- Support multiple shelf sections in one frame.
- Provide a visual configuration/preview workflow later.

Do not infer shelf zones automatically in the MVP.

### 9.10 Frame Comparison — `vision/comparison.py`

Responsibilities:
- Compare snapshots from successive frames.
- Report possible count increases/decreases.
- Apply configurable consistency rules to reduce noise.
- Preserve the before/after values and supporting frame references.
- Use neutral labels such as `possible_addition`, `possible_removal`, and `count_changed`.

A count decrease is not proof of a sale. It can be caused by occlusion, camera movement, lighting, detection misses, or products being moved.

### 9.11 Optional Tracking — not implemented

Tracking was **not built**. Frame-level comparison with the comparability check and consistency rule covers the replay and upload use cases, and the old `vision/tracker.py` stub was removed. `ENABLE_TRACKING` is kept only as a documented `false` setting. If tracking is added later:
- Use ByteTrack or BoT-SORT only after testing on representative shelf videos.
- Track IDs are temporary visual associations, not permanent product identities.
- Measure ID switches, fragmentation, and track continuity.
- Do not use a disappearing track alone to declare a sale or removal.
- Keep tracking behind a configuration flag and record the decision.

### 9.12 Shelf State and Alerts — `ingestion/pipeline.py`

Implemented in `process_image_for_shelf`, not in a separate `shelf/` package. It:
- Stores the latest visible count per SKU and zone on each snapshot.
- Compares the snapshot with the previous comparable one. Camera, image size, ROI bounds, model versions, and both thresholds must match; otherwise the reason is recorded and no change events are produced.
- Turns a per-SKU change into an event only after it has held for `CONSISTENCY_FRAMES` comparable snapshots, once per stable change.
- Raises observational alerts (`zone_empty`, `sku_not_visible`, `high_unknown_rate`, `low_quality_frame`), deduplicated against open alerts, each linked to its snapshot and frame.
- Lets alert-role users acknowledge or dismiss an alert, with an audit record.

Alerts are observational notifications only. They never create purchase orders or contact suppliers. A human may separately ask the agent layer to draft a supplier email, which still needs approval.

### 9.13 Model Registry — `models/`

Responsibilities:
- Load immutable detector and classifier artifacts.
- Record version, path, checksum, training dataset, class map, metrics, and creation date.
- Validate that model class names match the class mapping file.
- Allow a selected champion version to be configured.
- Never overwrite a model artifact that is already referenced by saved inference records.

### 9.14 API — `api/`

Every route except `/`, `/health`, and `/auth/login` requires a JWT, and every shelf, frame, snapshot, detection, and media lookup is scoped to the user's store. Main groups as implemented:

| Group | Endpoints | Purpose |
|---|---|---|
| Health and auth | `GET /health`, `POST /auth/login`, `GET /auth/me`, `GET/POST /auth/users` | Liveness (no paths leaked), sign-in, user management |
| Monitoring | `POST /frames`, `POST /videos`, `GET /frames`, `GET /snapshots/latest`, `GET /snapshots`, `GET /snapshots/{id}`, `GET /detections`, `GET /events`, `GET /alerts`, `POST /alerts/{id}/acknowledge`, `POST /alerts/{id}/dismiss` | Ingest and inspect observations |
| Catalogue and sources | `GET /models`, `GET /skus`, `GET /sources`, `POST /sources/{camera_id}/capture`, `GET /zones` | Model provenance, SKU catalogue, cameras, zones |
| Shelves | `GET /shelves`, `GET /shelves/{id}/state`, `GET /shelves/{id}/history`, `POST /shelves/{id}/upload`, `POST /shelves/{id}/upload-video`, sample images | Per-shelf views and uploads |
| Replay | `GET /replay/status`, `POST /replay/step`, `POST /replay/reset` | Step through `data/replay/` |
| Media | `GET /media/frames/{id}`, `GET /media/snapshots/{id}/annotated`, `GET /media/detections/{id}/crop` | Images by record ID only |
| Analytics | `/analytics/overview`, `/analytics/history`, `/analytics/compare` | Dashboard aggregates |
| Administration | `/admin/sources`, `/admin/settings`, `/admin/shelves` (ROI, zones), `/admin/zones/{id}`, `/admin/suppliers`, `/admin/audit-logs` | Configuration (Admin, Manager; settings Admin only) |
| Assistant | `/ai/chat`, `/ai/summary`, `/ai/sessions` | Text-to-SQL chat and summaries |
| Agents | `/agents/run`, `/agents/tasks`, `/tickets`, `/approvals`, `/emails`, `/rechecks` | Tickets, rechecks, approval-gated email drafts |

File type, size, and magic bytes are validated on upload. Responses never contain filesystem paths; images are fetched by record ID through `/media`.

### 9.15 Dashboard — `frontend/`

Implemented in Next.js (the original plan was Streamlit). Pages:
- **Overview:** latest snapshot per shelf, visible counts, open alerts, model versions, data origin.
- **Visual monitoring:** annotated frame with overlays, detection table with crops, confidence histogram with the threshold marked, upload and replay controls.
- **History & alerts:** visible-count line chart with click-to-compare between two snapshots, neutral events, alert acknowledgement.
- **AI assistant:** chat over validated SQL, with the query and rows shown.
- **Agents & approvals:** tickets, rechecks, drafted emails, approve/reject.
- **Administration:** users, thresholds, shelves, ROI and zones, audit log.

Every chart has a table view. Avoid charts or labels that imply predicted demand or future stockout dates.

---

## 10. Database Design

PostgreSQL is the recommended database; SQLite is supported for tests and demos through a `UTCDateTime` column type and dialect-aware SQL validation. Schema changes go through Alembic; `init_db` applies migrations and seeds demo data idempotently.

### Vision tables

| Table | Purpose |
|---|---|
| `stores` | Store; every user and shelf belongs to one |
| `users` | Application users with role and store |
| `cameras` | Upload, video, replay, or camera sources |
| `shelves` | Logical shelf with optional ROI |
| `shelf_zones` | Configured shelf regions |
| `skus` | Internal SKU catalogue (the 28 MIMEX classes) |
| `frames` | Frame metadata: path (never returned by the API), SHA-256, size, quality, source, data origin |
| `detections` | Box, both confidences, predicted and raw class, top-3, UNKNOWN or crop reason, model versions |
| `shelf_snapshots` | Visible counts, zone occupancy, thresholds, ROI bounds, latency, comparability verdict |
| `shelf_events` | Neutral change events with before/after counts and evidence |
| `alerts` | Observational alerts with status and acknowledgement |
| `model_registry` | Model provenance |
| `settings` | Runtime-tunable thresholds (allowlisted) |

### Assistant, agent, and audit tables

| Table | Purpose |
|---|---|
| `chat_sessions`, `chat_messages` | Assistant conversations, including the validated SQL |
| `suppliers` | Supplier contacts for drafted emails |
| `tickets` | Follow-up tasks for staff |
| `agent_tasks` | Agent runs and their steps |
| `approval_requests` | Human approval required before an email is sent |
| `email_logs` | Drafted and sent emails |
| `scheduled_rechecks` | Shelf rechecks run by Celery beat |
| `audit_logs` | Every configuration change, approval, and alert action |

Do not create forecasting, demand, purchase-order, or reorder tables. Legacy forecasting tables are dropped by `init_db` if present.

### Persistence rules

- Store model version IDs with every inference result.
- Store source and frame timestamps.
- Keep original images and crops according to a documented retention policy.
- Store confidence values as numeric fields.
- Keep UNKNOWN detections; do not discard them.
- Avoid storing duplicate full image blobs in relational tables; use managed file paths or object storage references.
- Index timestamps, source IDs, frame IDs, SKU IDs, and zone IDs used in common queries.

---

## 11. Configuration

The full, current list is `backend/.env.example`. The vision settings are:

```dotenv
APP_ENV=development
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/shelfwatcher
# DATABASE_URL=sqlite:///./shelfwatcher.db

DETECTOR_WEIGHTS=models/detector/v1/best.pt
CLASSIFIER_WEIGHTS=models/classifier/v1/best.pt
CLASS_MAPPING_PATH=models/class_names.json
REGISTRY_PATH=models/registry.json
DETECTOR_CONFIDENCE=0.25
SKU_CONFIDENCE=0.60
DETECTOR_IMAGE_SIZE=640
CLASSIFIER_IMAGE_SIZE=224
INFERENCE_DEVICE=cpu

FRAME_SAMPLE_INTERVAL_SECONDS=1.0
MAX_UPLOAD_MB=100
SAVE_CROPS=false
SAVE_ANNOTATED_FRAMES=true
ENABLE_TRACKING=false
COUNT_CHANGE_TOLERANCE=0
CONSISTENCY_FRAMES=2
UNKNOWN_RATE_ALERT_THRESHOLD=0.50
```

The file also covers CORS origins, JWT settings (production refuses the default secret), the Gemini settings (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`; mock fallback without a key), the optional read-only database URL for the assistant, SMTP (off by default), approval expiry, and Celery. Values are starter defaults only. Tune confidence thresholds and sampling interval on validation data and the target machine. Never commit `.env` or secrets.

---

## 12. Model Artifacts and Reproducibility

Keep detector and classifier artifacts separate:

```text
models/
├── detector/
│   └── v1/
│       ├── best.pt
│       ├── results.csv
│       └── training_args.yaml
├── classifier/
│   └── v1/
│       ├── best.pt
│       ├── results.csv
│       └── training_args.yaml
├── class_names.json
└── registry.json
```

`registry.json` should record, at minimum:

```json
{
  "detector": {
    "version": "v1",
    "weights": "models/detector/v1/best.pt",
    "dataset": "SKU-110K",
    "task": "generic_product_detection"
  },
  "classifier": {
    "version": "v1",
    "weights": "models/classifier/v1/best.pt",
    "dataset": "MIMEX",
    "task": "sku_crop_classification"
  }
}
```

This is a schema example. The repository's actual `models/registry.json` records both models with version, weights path, SHA-256 checksum, dataset, task, classes or class map, image size, data origin, and registration date. Only `best.pt` was exported for each model: `results.csv`, training arguments, and training metrics are not in the repository, so the model card states that training metrics are unavailable rather than inventing them.

Training should be reproducible from a notebook or script with:
- Fixed random seeds where supported.
- Recorded package versions.
- Dataset revision and split manifest.
- Training arguments and image size.
- Validation results and test results.
- Saved class-name mapping.
- Clear artifact export path.

---

## 13. Kaggle Training and Local CPU Inference

### Kaggle workflow

1. Open the provided training notebook in Kaggle.
2. Enable a GPU accelerator in notebook settings.
3. Confirm internet access if the notebook downloads MIMEX or Ultralytics assets.
4. Add datasets through Kaggle **Add Input** if using uploaded or manually prepared datasets.
5. Inspect mounted files under `/kaggle/input/`; do not assume a path or directory name.
6. Inspect the dataset card, class names, splits, and license before training.
7. Train and evaluate the classifier and detector independently.
8. Run the two-stage inference demo on a shelf-like image.
9. Export model weights, class mapping, metadata, and metrics.
10. Save the output ZIP from `/kaggle/working/` and download it.

Useful Kaggle inspection:

```python
import os

for root, dirs, files in os.walk("/kaggle/input"):
    print(root, files[:5])
```

Find dataset YAML files:

```bash
!find /kaggle/input -name "*.yaml"
```

### Dataset-specific notes

- The notebook may load MIMEX from Hugging Face when internet access is enabled; manual upload is not required in that case.
- SKU-110K may be downloaded or prepared through the Ultralytics dataset configuration. If the automatic download path is unavailable, attach the prepared dataset and point the configuration to its actual YAML file.
- Verify the notebook's dataset conversion output and class mapping before training.
- Do not assume the notebook's example paths match the current Kaggle session.

### Local inference

1. Create and activate a Python virtual environment.
2. Install dependencies from `requirements.txt`.
3. Extract the model ZIP into the repository's `models/` directory.
4. Update `.env` paths to the actual `.pt` files.
5. Set `INFERENCE_DEVICE=cpu`.
6. Run inference on a few local images before enabling video replay.
7. Measure latency and memory use on the actual target machine.

CPU inference will be slower than Kaggle GPU training. Start with a small YOLO model, modest frame sampling, and image resizing. Do not promise real-time performance until measured.

Measured on the development laptop (`local_test`, `scripts/evaluate_pipeline.py` over the 12 replay frames at 960×1280 with about 140 boxes each): median 1.92 s and p90 2.13 s per frame end to end, with an UNKNOWN rate of 41%. This is not real-time and is not a real-store figure.

---

## 14. Frame Comparison and Event Semantics

The initial system compares per-frame or per-snapshot counts. Use conservative event names:

| Event | Meaning |
|---|---|
| `possible_addition` | Current visible count is higher than the prior comparable snapshot |
| `possible_removal` | Current visible count is lower than the prior comparable snapshot |
| `count_changed` | A count changed beyond configured tolerance |
| `zone_empty` | A configured zone has no qualifying visible product detections |
| `unknown_detected` | One or more crops could not be classified confidently |
| `low_quality_frame` | Image quality checks indicate unreliable input |

Before comparing frames, ensure the source, camera position, ROI, zone mapping, and capture conditions are sufficiently comparable. If the camera moves, the comparison may be invalid.

As implemented, two snapshots are compared only when camera, image size, ROI bounds, detector and classifier versions, and both thresholds match. Otherwise the snapshot records why it was not compared. A change becomes an event only after it holds for `CONSISTENCY_FRAMES` comparable snapshots, and it fires once per stable change.

A `possible_removal` must never be renamed to `sale` unless an independent trusted sales source is integrated and the business explicitly defines the reconciliation logic. That integration is outside the current scope.

---

## 15. Safety, Privacy, and Operational Rules

1. Do not implement face recognition, person identification, or biometric analysis.
2. Prefer shelf-only camera framing and avoid collecting people unnecessarily.
3. Restrict access to uploaded images, videos, crops, and annotated frames.
4. Define retention and deletion behavior before deploying with real store footage.
5. Validate uploads and reject malformed or oversized files.
6. Do not expose secrets, local filesystem paths, or unrestricted model-loading endpoints.
7. Keep an audit trail for model changes, threshold changes, and user acknowledgements.
8. Clearly label public dataset, local test, and real-store data.
9. Show uncertainty and UNKNOWN results rather than inventing SKU labels.
10. Do not infer sales, customer behavior, total inventory, or future stockout timing from visual disappearance.
11. Alerts are informational. No purchasing action exists, and a supplier email is sent only after a human approves it.
12. Follow dataset licenses and terms before redistribution or commercial use.
13. LLM-generated SQL is validated (single `SELECT`, store filter required, no path or checksum columns, row limit) and run read-only. The LLM never authorizes an action.

---

## 16. Testing Strategy

### Unit tests

- Bounding-box clipping and validation.
- Crop extraction for edge and invalid boxes.
- Class-name to SKU mapping.
- Confidence threshold and UNKNOWN behavior.
- Count aggregation.
- Zone assignment.
- Snapshot comparison and event naming.
- Configuration validation.
- Model registry metadata validation.

### Integration tests

- Load detector and classifier from configured paths.
- Run one image through the complete two-stage pipeline.
- Persist a frame, detections, and snapshot.
- Retrieve the latest snapshot through the API.
- Render a dashboard view from persisted data.
- Replay a short video or image sequence without crashing on a bad frame.

### Vision tests

Maintain a small, manually reviewed benchmark containing:
- Dense shelves.
- Similar-looking product variants.
- Partially occluded packages.
- Different lighting conditions.
- Blurry and low-resolution frames.
- Empty shelf zones.
- Unsupported products.
- Multiple examples of each supported SKU.

Keep benchmark images and annotations separate from training data.

No hand-labelled benchmark exists yet. `scripts/evaluate_pipeline.py` accepts a ground-truth JSON and reports count MAE when one is supplied.

### Required test cases

| Scenario | Expected behavior |
|---|---|
| No products in frame | Empty detection list and zero visible counts |
| One clear known product | One box and expected SKU classification |
| Unknown product | Product box may be detected; classifier output becomes UNKNOWN |
| Low-confidence crop | UNKNOWN, not a forced SKU |
| Invalid crop | Crop rejected with reason; pipeline continues |
| Corrupt frame | Frame marked failed; replay continues |
| Product partially occluded | Result reflects model output and uncertainty; no fabricated count |
| Product disappears for one frame | Do not claim sale; report possible count change only if consistency rule is met |
| Camera/ROI changes | Comparison is flagged invalid or requires recalibration |
| Missing model file | Clear startup error with the expected path |
| CPU-only machine | Pipeline loads on CPU and reports measured latency |

The suite in `backend/tests/` (unit, integration, security, chatbot, agent) covers these cases and runs on a throw-away SQLite database: 60 tests passing on 2026-12-07.

---

## 17. Metrics and Reporting

### Operational dashboard metrics

- Latest visible count by SKU and zone.
- UNKNOWN count and rate.
- Detection count per frame.
- Latest snapshot timestamp.
- Count changes between comparable snapshots.
- Zone occupancy where configured.
- Processing latency and frames processed.
- Active detector and classifier versions.
- Source type and data origin.

### Model evaluation report

Each report must include:
- Dataset name, revision, license, and data origin.
- Split method and sample counts.
- Model architecture and artifact version.
- Training settings and image dimensions.
- Detector metrics.
- Classifier metrics and per-class results.
- End-to-end count metrics.
- UNKNOWN rate and false confident classifications.
- CPU inference latency.
- Known limitations and examples of failure cases.

Never combine detector mAP, clean-crop classification accuracy, and shelf count accuracy into one ambiguous score.

---

## 18. User Experience Requirements

- The first screen should show the latest analyzed shelf frame and its timestamp.
- Overlay boxes should distinguish known SKU predictions from UNKNOWN predictions.
- A user should be able to inspect a detection's crop, SKU prediction, and confidence.
- Counts should be labelled **visible count**.
- Zone occupancy should be shown only when a zone has been configured.
- Count changes should show before/after values and timestamps.
- Alerts should link to the supporting frame or snapshot.
- Users should be able to filter by source, shelf, zone, SKU, and time range.
- The UI must show which model versions produced the result.
- Do not display forecast charts, predicted stockout dates, reorder quantities, or purchase-order controls. The only approval controls are for agent-drafted emails and tickets.

---

## 19. Development Milestones

Status on 2026-12-07:

| Milestone | Status |
|---|---|
| M0 Repository and environment | Done |
| M1 Dataset inspection and documentation | Done for what is in the repository (`backend/docs/DATA_CARD.md`); training splits live in Kaggle |
| M2 SKU classifier | Done (MIMEX, 28 classes); training metrics not exported |
| M3 Generic product detector | Done (SKU-110K) |
| M4 Two-stage pipeline | Done |
| M5 Visible counting and zones | Done; count accuracy not yet measured against labelled shelf scenes |
| M6 Input sources | Done: upload, video, folder replay, local camera |
| M7 Persistence and API | Done, with Alembic, store scoping, and authenticated media |
| M8 Dashboard and alerts | Done in Next.js |
| M9 Tracking | Not built, by decision |
| M10 Hardening | Done: security tests, measured CPU latency, model and data cards |

### M0 — Repository and environment

- Inspect the existing repository and current notebook.
- Create/verify virtual environment and dependencies.
- Establish the package structure and configuration.
- Add health check and basic tests.

**Done when:** application imports, configuration validates, and tests pass.

### M1 — Dataset inspection and documentation

- Inspect MIMEX and SKU-110K actual schemas and class labels.
- Verify license and revision.
- Produce `docs/DATA_CARD.md`.
- Create split manifests and class mapping.

**Done when:** datasets can be loaded reproducibly and all labels/splits are documented.

### M2 — Train and validate SKU classifier

- Convert supported classification data to the required folder format.
- Train a small YOLO classification model in Kaggle.
- Evaluate on a held-out test set.
- Save weights, class names, metrics, and training arguments.

**Done when:** classifier inference works locally and its limitations are documented.

### M3 — Train and validate generic product detector

- Prepare SKU-110K or a verified compatible shelf detection dataset.
- Train a small YOLO detector in Kaggle.
- Evaluate on a held-out test set.
- Save weights, dataset metadata, and metrics.

**Done when:** detector returns valid product boxes on test shelf images.

### M4 — Two-stage inference pipeline

- Implement model loaders, detector, crop extraction, classifier, and UNKNOWN logic.
- Run end-to-end on sample shelf images.
- Save annotated visual outputs.

**Done when:** one command processes an image and returns structured detections and SKU predictions.

### M5 — Visible counting and zones

- Aggregate SKU counts per frame.
- Add configurable shelf ROIs/zones.
- Persist frame-level snapshots.
- Validate count metrics on manually annotated examples.

**Done when:** counts and zone assignment are reproducible and labelled as visible counts.

### M6 — Input sources

- Add image upload and video processing.
- Add folder replay.
- Add optional local camera support.
- Add image quality checks and failure handling.

**Done when:** supported sources feed frames into the same pipeline.

### M7 — Persistence and API

- Add database models and migrations.
- Persist frames, detections, snapshots, events, and model versions.
- Add API endpoints.

**Done when:** results survive restart and can be retrieved through the API.

### M8 — Dashboard and observational alerts

- Build the dashboard (implemented in Next.js instead of Streamlit).
- Show annotated frames, counts, UNKNOWN results, history, and model versions.
- Add configurable observational alerts and acknowledgement.

**Done when:** a manager can inspect current visible shelf state and supporting evidence.

### M9 — Optional tracking experiment

- Only proceed if frame-level detection/counting is validated and video use requires it.
- Compare ByteTrack/BoT-SORT behavior on representative shelf clips.
- Document ID switches and failure cases.

**Done when:** tracking demonstrably improves the chosen use case; otherwise keep it disabled.

### M10 — Hardening

- Security and privacy review.
- CPU performance measurement.
- Model/data cards.
- End-to-end regression tests.
- Setup and operator documentation.

**Done when:** a fresh environment can run the documented demo and reproduce the reported evaluation.

---

## 20. End-to-End Acceptance Criteria

The MVP is acceptable when all of the following are true:

1. A user can submit a shelf image and receive generic product detections.
2. Each valid detection is cropped and passed to the SKU classifier.
3. Low-confidence and unsupported products are reported as UNKNOWN.
4. Visible SKU counts are aggregated without double-counting within a frame.
5. A frame result records source, timestamp, detector version, classifier version, and confidence values.
6. The system can compare two comparable snapshots and report possible count changes using neutral event names.
7. The dashboard displays the annotated frame, visible counts, UNKNOWN results, and model provenance.
8. A CPU-only local run is documented and measured.
9. The test report distinguishes public-dataset metrics from local and real-store results.
10. No forecasting, demand prediction, procurement, or purchasing automation exists in the implementation, and no supplier email is sent without a recorded human approval.

---

## 21. Known Limitations and Risks

- **Domain gap:** public product images may differ substantially from shelf-camera crops.
- **SKU coverage:** a classifier can only recognize classes represented adequately in its training data.
- **Similar packaging:** visually similar variants may be confused.
- **Small crops:** distant products may not contain enough pixels for reliable classification.
- **Occlusion:** products behind or in front of other products may not be detected.
- **Lighting and reflections:** glare, shadows, and exposure changes can reduce accuracy.
- **Packaging changes:** a product redesign may require new training examples and class mapping updates.
- **Detector errors propagate:** a missed box cannot be classified; a bad crop can lead to a bad SKU prediction.
- **Count ambiguity:** overlapping products and partial visibility can make exact counts impossible.
- **Camera movement:** invalidates fixed ROIs and makes frame comparison unreliable until recalibrated.
- **Temporal ambiguity:** a disappearance does not establish a sale or removal.
- **Occupancy semantics:** occupied image area is not automatically the same as number of facings or units.
- **CPU throughput:** local CPU inference may not be real-time; measure before making performance claims.
- **Public benchmark limits:** benchmark scores do not guarantee store performance.
- **Classifier UNKNOWN threshold:** too low creates false SKU labels; too high creates many UNKNOWN predictions. Tune on validation data.
- **Out-of-catalogue products:** confidence alone does not reject products outside the 28 MIMEX classes. On the demo photo, unsupported creamers were confidently classified as `colgate_toothpaste` (see `backend/docs/MODEL_CARD.md`).
- **No real-store data:** every measurement in the repository is `public_dataset` or `local_test`; the replay frames are edited copies of one photo.
- **Privacy:** people are neither detected nor blurred, and no automatic retention job exists.

---

## 22. Coding Conventions

- Use type hints for public functions and data structures.
- Keep functions small and single-purpose.
- Use `pathlib.Path` for filesystem paths.
- Use structured logging; avoid `print()` in application code.
- Do not load model weights repeatedly inside per-frame loops.
- Keep model inference deterministic where practical and record relevant settings.
- Use explicit exceptions and actionable error messages.
- Keep dataset preparation separate from application inference.
- Keep model artifacts out of Git unless repository policy explicitly allows them; document download/export steps.
- Add tests for every bug fix and new behavior.
- Never silently swallow inference or persistence errors.
- Keep class names and SKU mappings in versioned metadata files.
- Record architecture changes in `docs/DECISIONS.md` (the only decision log).

---

## 23. Open Questions

Resolve these with the project owner; do not guess. The status column records what the implementation currently does; it is not a final answer unless marked resolved.

| ID | Question | Why it matters | Status |
|---|---|---|---|
| Q1 | What is the final internal SKU catalog and its stable SKU IDs? | Required for classifier-to-database mapping | Open. The catalogue is the 28 MIMEX classes for now |
| Q2 | Which MIMEX classes, if any, map to the intended SKU catalog? | Public dataset labels may not match store SKUs | Open. Mapped 1:1 to themselves |
| Q3 | Is the first demo image-only, video replay, or local webcam? | Determines ingestion priority | Resolved: folder replay plus image upload; video and camera also supported |
| Q4 | What are the target camera resolution and approximate shelf distance? | Affects crop quality and model size | Open |
| Q5 | Are shelf zones manually configured rectangles or polygons? | Affects zone assignment and occupancy | Implemented: a rectangular shelf ROI plus manually configured polygon zones |
| Q6 | Should the MVP persist original frames and crops, and for how long? | Privacy, storage, and audit requirements | Partly: full frames are stored, crops off by default, no retention period set |
| Q7 | What CPU hardware is the deployment target? | Needed for meaningful latency targets | Open. Measured only on the development laptop |
| Q8 | What confidence thresholds should be used after validation? | Controls UNKNOWN rate and false SKU assignments | Open. Starter values, tunable at runtime by an Admin |
| Q9 | Is ByteTrack/BoT-SORT necessary for the first video demo? | Tracking adds complexity and can mislead event semantics | Resolved: no |
| Q10 | Which database should be used for the first local version: SQLite or PostgreSQL? | Affects setup and migrations | Resolved: PostgreSQL for development, SQLite for tests and demos |
| Q11 | Who may approve supplier emails, and should SMTP be enabled anywhere? | Outbound communication | Implemented: Admin or Manager approves; SMTP off by default |

---|---|---|
| Q1 | What is the final internal SKU catalog and its stable SKU IDs? | Required for classifier-to-database mapping |
| Q2 | Which MIMEX classes, if any, map to the intended SKU catalog? | Public dataset labels may not match store SKUs |
| Q3 | Is the first demo image-only, video replay, or local webcam? | Determines ingestion priority |
| Q4 | What are the target camera resolution and approximate shelf distance? | Affects crop quality and model size |
| Q5 | Are shelf zones manually configured rectangles or polygons? | Affects zone assignment and occupancy |
| Q6 | Should the MVP persist original frames and crops, and for how long? | Privacy, storage, and audit requirements |
| Q7 | What CPU hardware is the deployment target? | Needed for meaningful latency targets |
| Q8 | What confidence thresholds should be used after validation? | Controls UNKNOWN rate and false SKU assignments |
| Q9 | Is ByteTrack/BoT-SORT necessary for the first video demo? | Tracking adds complexity and can mislead event semantics |
| Q10 | Which database should be used for the first local version: SQLite or PostgreSQL? | Affects setup and migrations |

---

## 24. First Actions for an AI Coding Agent

When starting work in this repository:

1. Inspect the existing files, notebook, model artifacts, and outputs before changing anything.
2. Confirm whether the Kaggle notebook produced both detector and classifier weights. Do not assume training completed successfully merely because cells ran.
3. Inspect the exported class names and verify the classifier output index-to-class mapping.
4. Inspect detector and classifier metrics separately. Identify whether metrics came from public data, local tests, or real-store footage.
5. Run one known shelf image through the current notebook inference code and inspect the annotated result.
6. Create or update `backend/docs/DATA_CARD.md` and `backend/docs/MODEL_CARD.md` with actual values, not assumed values.
7. Implement the smallest working two-stage inference path before adding database, dashboard, or tracking complexity.
8. Add unit tests for crop bounds, class mapping, UNKNOWN handling, and visible count aggregation.
9. Keep tracking disabled until frame-level inference and count stability have been evaluated.
10. Do not reintroduce any removed forecasting or purchasing feature, and keep human approval in front of every outbound email.

The items above describe how the project started. The two-stage path, database, dashboard, and assistant layer now exist; read `README.md` and `docs/ARCHITECTURE.md` first, then run `pytest` in `backend/` before changing anything.

---

## 25. Changelog

| Date | Change |
|---|---|
| 2026-11-07 | Reframed project as YOLO-only live shelf monitoring. Replaced the forecasting and agentic procurement architecture with a two-stage generic-product detector plus SKU crop classifier. Added visible-count semantics, UNKNOWN handling, frame comparison, dataset provenance, Kaggle GPU training, local CPU inference, and updated repository, database, API, dashboard, test, and milestone guidance. Removed LSTM/TFT, demand forecasting, stockout-time prediction, supplier agents, purchase orders, approval workflows, and automated purchasing from scope. |
| 2026-12-07 | Completed and hardened the implementation. The team kept the GenAI assistant and the human-approved agent layer on top of the two-stage YOLO core, which supersedes this document's YOLO-only rule; forecasting and automatic ordering stay out of scope. Added comparability checks (including ROI), a once-per-stable-change consistency rule, runtime-tunable thresholds, authenticated media, store scoping on every route, alert acknowledge/dismiss, a replay sequence derived from a real shelf photo, an evaluation script, and a rebuilt dashboard. Removed dead modules and the obsolete 12-class synthetic data. See `docs/DECISIONS.md` and `backend/docs/MODEL_CARD.md`. Updated this document to match: operating rules 3–4, summary, non-goals, stack, repository layout, API, dashboard, database, configuration, milestone status, and open-question status. |
