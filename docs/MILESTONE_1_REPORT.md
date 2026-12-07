# Milestone 1 Report: Problem Definition, System Planning & Initial Demo

> **Historical document — status as of 2026-12-07.** This report describes the October 2026
> "See → Predict → Act → Verify" design. The project was later reframed as visible-shelf
> monitoring with a two-stage YOLO pipeline, and much of the plan below no longer exists. The
> report body is kept unchanged as the Milestone 1 record. For the current system, read
> [`README.md`](../README.md), [`ARCHITECTURE.md`](ARCHITECTURE.md),
> [`DECISIONS.md`](DECISIONS.md), and the [model](../backend/docs/MODEL_CARD.md) and
> [data](../backend/docs/DATA_CARD.md) cards.
>
> | Milestone 1 plan | Current state |
> |---|---|
> | YOLOv8 detector with 10 SKUs plus `gap` and `person` classes (`data/yolo/data.yaml`) | Two models: an SKU-110K generic product detector, then a MIMEX 28-class crop classifier with UNKNOWN. The 12-class synthetic dataset and `data/yolo` were removed |
> | Gap detection and fill percentage | Visible counts per SKU and zone occupancy; empty zones raise `zone_empty` |
> | Privacy blurring of `person` detections (`ingestion/privacy.py`) | Removed (the module was broken and no model detects people). Frames are stored unblurred; see the data card's privacy section |
> | IoU/ByteTrack tracking | Not built. Frame-level comparison with a comparability check and a consistency rule |
> | LSTM/TFT quantile demand forecasting, stockout-time prediction | Removed; out of scope |
> | Reorder engine and auto-procurement agent | Removed. Agents can open tickets, schedule rechecks, and draft supplier emails that a human must approve; nothing orders stock |
> | Simulation (`simulation/`, `/sim` routes, `data/sim`) | Removed. The demo uses `data/replay/`, 12 frames edited from one real shelf photo |
> | `python run.py --init-db` | `python run.py` migrates and seeds automatically; `--skip-init` skips that |
> | Dashboard with planogram inspector and simulation stepper | Next.js dashboard rebuilt around observations: overview, visual monitoring, history and alerts, assistant, agents and approvals, administration |
>
> Figures in the body (dataset sizes, metrics, forecasts) describe the retired design and are not
> measurements of the current system.

**Project Name:** Restock Radar (Shelf Watcher) — Autonomous Closed-Loop Retail Inventory Perception & Replenishment  
**Course:** Data Visualization (7th Semester, BS Computer Science)  
**Deliverable:** Milestone 1 — Problem, Planning & Initial Demo  
**Date:** October 2026  
**Repository:** `RestockRadar`  
**System Paradigm:** **See → Predict → Act → Verify**

---

## Executive Summary

**Restock Radar** is an autonomous, closed-loop retail inventory perception, forecasting, and replenishment system designed to eliminate on-shelf stockouts and resolve retail inventory blindness. In modern brick-and-mortar retail, Point of Sale (POS) systems only record when an item is scanned at the checkout counter—they cannot detect empty shelf facings, misplaced merchandise, unstocked backroom inventory, or customer product removals in real time. 

By combining stationary shelf computer vision (YOLOv8 object and gap detection), continuous spatial item tracking (IoU/ByteTrack), deep multi-quantile demand forecasting (LSTM/Temporal Fusion Transformer), and an agentic reordering engine with Human-in-the-Loop (HITL) safety governance, Restock Radar closes the loop between shelf visual state and supplier supply chain logistics. 

This **Milestone 1 Report** defines the real-world operational problem and economic rationale, details the multi-modal data gathering and anti-leakage splitting methodology, presents the architectural design and database specifications, outlines the algorithmic approach, and showcases the initial working Proof-of-Concept (PoC) demo across the FastAPI backend and Next.js data visualization dashboard.

---

## 1. Problem Definition & Real-World Motivation

### 1.1 The Retail Inventory & Out-of-Stock (OOS) Crisis
Retail grocery and supermarket environments operate on thin margins (typically 1.5% to 3.5%) and high inventory velocity. Despite decades of ERP and inventory management software adoption, on-shelf product availability remains one of the retail industry's most expensive unsolved problems.

According to global retail benchmarks (e.g., Grocery Manufacturers Association and IHL Group):
- **4% to 8% Global Out-of-Stock Rate:** At any given moment, 4% to 8% of all SKUs in a grocery store are completely unavailable on the shelf. During peak shopping hours, weekends, and promotional campaigns, this rate surges to over **15%**.
- **$1 Trillion in Lost Revenue Annually:** Stockouts cost global retailers nearly \$1 trillion annually in lost direct sales, degraded basket sizes, and promotional failures.
- **Customer Frustration & Churn:** When a consumer encounters an empty shelf facing:
  - **31% to 37%** purchase the item at a competing store.
  - **21% to 25%** switch to a substitute brand or competitor product.
  - **15% to 20%** abandon the entire purchase or delay buying.
  - Repeated stockouts lead to permanent customer attrition, eroding customer lifetime value (LTV).

```
                      ┌──────────────────────────────────────┐
                      │ Customer Encounters Empty Facing     │
                      └──────────────────┬───────────────────┘
                                         │
         ┌───────────────────────────────┼───────────────────────────────┐
         ▼                               ▼                               ▼
  [31% - 37%]                     [21% - 25%]                     [15% - 20%]
Switches to Competing          Switches to Substitute          Abandons Purchase /
Retailer (Total Loss)           Brand (Retailer Margin Drop)     Cart (Lost Basket)
```

### 1.2 The "Phantom Inventory" Blind Spot
Traditional retail inventory tracking relies almost exclusively on **Point of Sale (POS) perpetual inventory calculations**:
$$\text{Perpetual Stock} = \text{Received Invoices} - \text{Scanned POS Sales} - \text{Recorded Shrink}$$

This formula creates a massive operational blind spot known as **Phantom Inventory** (or Ghost Inventory):
1. **Backroom vs. Shelf Disconnect:** Products may physically sit in backroom storage boxes or staging pallets while the front-facing retail shelf remains completely empty. The POS system reports positive stock, so no restocking or reordering alert is ever generated.
2. **Misplaced Facings & "Shelf Drifting":** Customers pick up items (e.g., yogurt tubs or cold milk bottles) and place them back in an incorrect aisle (e.g., in the cereal aisle). To the POS system, both items exist; to the shopper, both facings are degraded or out-of-stock.
3. **Unrecorded Shrinkage:** Thefts, unrecorded breakages, and cashier barcode scanning errors artificially inflate inventory records, causing the system to believe stock is plentiful until a manual monthly audit is conducted.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        THE PHANTOM INVENTORY GAP                       │
├───────────────────────────────────┬────────────────────────────────────┤
│ POS / ERP SYSTEM RECORD           │ PHYSICAL SHELF REALITY             │
├───────────────────────────────────┼────────────────────────────────────┤
│ System Count: 14 Units in stock   │ Shelf Count: 0 Units (Empty Facing)│
│ Restock Trigger: NOT FIRED        │ Backroom: 14 units unstocked       │
│ Result: Zero Customer Visibility  │ Result: Customer leaves store      │
└───────────────────────────────────┴────────────────────────────────────┘
```

### 1.3 Limitations of Existing Solutions
Current attempts to solve this problem fall into two deeply flawed extremes:
- **Manual Shelf Auditing:** Store clerks walk aisles with clipboards or RF hand-scanners. Audits are infrequent (once daily or weekly), labor-intensive, error-prone, and cannot catch rapid intra-day depletion surges.
- **RFID Tags & Instrumented Smart Shelves:** Embedding RFID chips into every FMCG product or installing load-cell weight sensors on every shelf tier requires massive capital expenditure (\$0.10+ per consumable tag, complex physical wiring, load-cell drift calibration). These solutions are economically unviable for standard retail supermarkets operating thousands of fast-moving grocery items.

### 1.4 The Restock Radar Opportunity & Impact
Restock Radar bridges this gap using non-invasive, cost-effective overhead and shelf-facing cameras coupled with intelligent perception and automation.

| Dimension | Traditional Retail Method | Restock Radar Approach |
|---|---|---|
| **Shelf Visibility** | POS approximations and periodic manual walks | Continuous visual telemetry (counts, gaps, fill % per facing) |
| **Stockout Detection** | Reactive: customer complains or shelf is 100% empty | Predictive: forecasting predicts stockout hours in advance |
| **Restock Initiation** | Manual manager clipboard order | Autonomous Restock Ticket + Supplier Email dispatch |
| **Safety Governance** | Ad-hoc or informal verbal orders | Deterministic state machine, financial spend caps, HITL approval |
| **Replenishment Audit** | Unmonitored; assumes vendor delivered | Scheduled next-day visual recheck (**Verify** loop closure) |
| **Operational Interface**| Monolithic ERP screens | Glassmorphic web visualization + bilingual (English/Urdu) floor staff views |

---

## 2. Data & Resource Gathering Strategy

### 2.1 The Multi-Tier Data Paradigm
In real-world retail development, acquiring continuous live streaming camera feeds from commercial supermarkets presents legal, privacy, and logistical barriers. To ensure rigorous engineering without sacrificing production fidelity, Restock Radar establishes a **multi-tier data acquisition and simulation strategy** where the core perception and reasoning pipelines execute identically regardless of whether the frame source is live, replayed, or synthesized.

```
                         ┌────────────────────────────────────┐
                         │   Multi-Tier Ingestion Sources     │
                         └─────────────────┬──────────────────┘
                                           │
         ┌─────────────────────────────────┼─────────────────────────────────┐
         ▼                                 ▼                                 ▼
   [Real Images]                   [Public Datasets]                 [Simulated Data]
Mini-Shelf Captures               SKU-110K & Grocery Store           Synthetic 960x960 Frames,
(Phone Camera / Uploads)          Retail Benchmark Sets              Depletion Replay Sequences,
8–10 Packaged Groceries           Transfer Weights                   Synthetic Demand Series
```

### 2.2 Mini-Shelf Benchmark Ontology
For Milestone 1, we defined a standardized retail ontology encompassing **10 fast-moving packaged retail SKUs**, an explicit **`gap` class**, and an anonymization **`person` class**. The class mappings are strictly enforced via `data/yolo/data.yaml` as the single source of truth:

| Class ID | Class Name | Category | Pack Specs | Target Unit Price (PKR) | Primary Role |
|---|---|---|---|---|---|
| `0` | `gap` | Shelf State | N/A | N/A | Empty facing / Out-of-Stock marker |
| `1` | `milk_1l` | Dairy | 1L Carton | 280.00 | High-velocity staple |
| `2` | `yogurt_500g` | Dairy | 500g Tub | 180.00 | Perishable staple |
| `3` | `apple_juice_1l` | Beverages | 1L Box | 320.00 | Packaged beverage |
| `4` | `orange_juice_1l` | Beverages | 1L Box | 320.00 | Packaged beverage |
| `5` | `white_bread_400g` | Bakery | 400g Loaf | 150.00 | Ultra-fast mover |
| `6` | `corn_flakes_375g` | Breakfast | 375g Box | 650.00 | Dry boxed grocery |
| `7` | `cooking_oil_1l` | Cooking | 1L Bottle | 540.00 | High-value staple |
| `8` | `basmati_rice_1kg` | Grains | 1kg Pouch | 380.00 | Bulk grocery staple |
| `9` | `tomato_ketchup_500g` | Condiments | 500g Bottle | 310.00 | Bottled condiment |
| `10` | `black_tea_400g` | Beverages | 400g Box | 890.00 | High-margin staple |
| `11` | `person` | Non-Inventory | N/A | N/A | Customer/Staff (Privacy blur only) |

#### Annotation Standard: Normalized YOLO Bounding Boxes
Every image annotation follows the YOLO coordinate standard:
$$\langle \text{class\_id} \rangle \quad \langle x_{\text{center}} \rangle \quad \langle y_{\text{center}} \rangle \quad \langle \text{width} \rangle \quad \langle \text{height} \rangle$$
where all coordinates are normalized floats within the range $[0.0, 1.0]$.

### 2.3 Strict Anti-Leakage Data Partitioning Strategy
Random frame splitting in computer vision video streams leads to severe test-set leakage because consecutive frames share near-identical camera angles, lighting conditions, and shelf configurations.

To guarantee zero data contamination, Restock Radar implements **Session-Based Partitioning**:
- **Train Split (Session 1):** 70% of frames (~210 images). Generated under standard daylight illumination (5500K) and typical planogram alignments.
- **Validation Split (Session 2):** 15% of frames (~45 images). Generated under altered camera elevations and warm indoor fluorescent lighting (3000K) with varied SKU positions.
- **Test Split (Session 3):** 15% of frames (~45 images). Completely independent arrangement session incorporating severe edge cases: heavy gap clusters, dim ambient lighting (<40 lux), misplaced facings, and partial occlusions.

```
┌────────────────────────────────────────────────────────────────────────┐
│               ANTI-LEAKAGE SESSION PARTITIONING (300 IMAGES)          │
├───────────────────────────────┬───────────────────────────┬────────────┤
│ Session 1: Train (70%)        │ Session 2: Val (15%)      │ Session 3: │
│ 210 Images                    │ 45 Images                 │ Test (15%) │
│ Daylight, Standard Planogram  │ Warm Fluorescent, Alt SKU │ 45 Images  │
└───────────────────────────────┴───────────────────────────┴────────────┘
```

### 2.4 External Data Resources & Simulation Infrastructure
To prepare for downstream forecasting (Milestones 5 and 7) and tracking (Milestone 4):
1. **Public Retail Computer Vision Datasets:**
   - **SKU-110K:** Dense retail shelf detection benchmark containing over 11,000 images and 1.7 million product instances to pretrain generic item bounding box recall.
   - **Grocery Store Dataset & Roboflow Universe Shelf Sets:** Used for domain adaptation on shelf lip occlusions and product facing boundaries.
2. **Retail Demand Time-Series Datasets:**
   - **M5 Walmart Competition Dataset & Corporación Favorita Grocery Sales:** Real-world grocery sales logs mapped onto our 10 mini-shelf SKUs to model realistic weekly demand variances, promotions, and weekend volume spikes.
3. **Synthetic Mini-Shelf Generator (`mini_shelf_gen.py`):**
   - Renders photorealistic multi-tier shelf frames at $960 \times 960$ resolution.
   - Controls physical shelf bracket rendering, facing widths, product aspect ratios, dynamic labels, and variable gap opening probabilities.
   - Synthesizes progressive depletion sequences (from 100% full capacity down to critical <30% stockouts).

### 2.5 Ethics, Privacy & Governance Guardrails
Retail computer vision must respect customer and employee privacy:
- **Zero Face Recognition:** The system does not incorporate facial recognition, demographic classification, or customer tracking modules.
- **Automated Privacy Blurring (`privacy.py`):** Detections of class `11` (`person`) automatically trigger Gaussian blurring across the entire bounding box before the image is saved to disk, displayed on the dashboard, or logged in PostgreSQL.
- **Data Origin Labeling Mandate:** To maintain academic and technical honesty, all evaluated metrics and reported tables must explicitly declare their origin: `real_images`, `public_dataset`, or `simulated`.

---

## 3. System Architecture Design

### 3.1 Architectural Mental Model: Three-Layer Stack
Restock Radar is architected across three distinct functional layers sharing a single **PostgreSQL relational database** as the single source of truth.

```
┌──────────────────────────────────────────────────────────────────────────┐
│                         RESTOCK RADAR THREE-LAYER STACK                  │
├──────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ 1. DEEP LEARNING CORE                                              │  │
│  │    • Perception: YOLOv8 Detector + IoU/ByteTrack Multi-Object Tracker│  │
│  │    • Prediction: Multi-Quantile LSTM / Temporal Transformer        │  │
│  └─────────────────────────────────┬──────────────────────────────────┘  │
│                                    │ writes states, events, forecasts    │
│                                    ▼                                     │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ 2. POSTGRESQL RELATIONAL ENGINE (Single Source of Truth)           │  │
│  │    • 18 Core Tables (Cameras, Shelves, SKUs, Snapshots, Tickets)   │  │
│  └─────────────────────────────────┬──────────────────────────────────┘  │
│                                    │ reads verified database records     │
│         ┌──────────────────────────┴──────────────────────────┐          │
│         ▼                                                     ▼          │
│  ┌─────────────────────────────────┐   ┌───────────────────────────────┐ │
│  │ 3. AGENTIC DECISION LAYER       │   │ 4. VISUALIZATION & GENAI LAYER│ │
│  │    • Reorder Engine Formulas    │   │    • Next.js Glassmorphic UI  │ │
│  │    • Ticket State Machine       │   │    • Real-Time Shelf Health   │ │
│  │    • Human-in-the-Loop (HITL)   │   │    • Depletion Trendlines     │ │
│  │    • SMTP Supplier Dispatcher   │   │    • Read-Only Text-to-SQL    │ │
│  │    • Scheduled Recheck Auditor  │   │    • English & Urdu Reports   │ │
│  └─────────────────────────────────┘   └───────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────┘
```

### 3.2 End-to-End Closed-Loop Pipeline (See → Predict → Act → Verify)

```mermaid
flowchart TD
    subgraph SEE["1. SEE: Visual Perception Layer"]
        A["Camera Feed / Replay / Upload"] --> B["Quality Gate<br>(Blur, Lux, Freeze Check)"]
        B --> C["Privacy Sanitizer<br>(Person Blur)"]
        C --> D["YOLOv8 Detection<br>(Items + Gaps)"]
        D --> E["Persistent Tracker<br>(Removal vs Miss vs Put-Back)"]
        E --> F["Shelf State Builder<br>(Snapshot: Fill %, Item/Gap Counts)"]
    end

    subgraph PREDICT["2. PREDICT: Demand Forecasting"]
        F --> G["Historical Demand Series<br>(Censored Stockout Correction)"]
        G --> H["Multi-Quantile Forecaster<br>(LSTM: P10, P50, P90)"]
        H --> I["Stockout Estimator<br>(Predicted Stockout Timestamp)"]
    end

    subgraph ACT["3. ACT: Agentic Replenishment & HITL"]
        I --> J{"Reorder Trigger?<br>(Stock + On-Order <= ROP)"}
        J -- Yes --> K["Calculate Order Qty<br>(MOQ, Pack Size, Shelf Cap)"]
        K --> L{"Cost <= Approval Limit?<br>(e.g. 20,000 PKR)"}
        L -- Under Limit --> M["Ticket: APPROVED"]
        L -- Over Limit --> N["Ticket: PENDING_APPROVAL<br>(Manager HITL Gate)"]
        N -- Manager Approves --> M
        N -- Manager Rejects --> O["Ticket: REJECTED"]
        M --> P["SMTP Dispatch<br>(Structured Supplier PO Email)"]
        P --> Q["Ticket: ORDERED"]
    end

    subgraph VERIFY["4. VERIFY: Next-Day Visual Audit"]
        Q --> R["Scheduled Recheck Task<br>(Next Day @ 10:00 AM)"]
        R --> S["Ingest Refill Frame"]
        S --> T{"Fill Target Met?<br>(Fill % >= 85%)"}
        T -- Yes --> U["Ticket: VERIFIED_FILLED<br>(Loop Closed Successfully)"]
        T -- No --> V["Ticket: NOT_FILLED<br>Escalate to Floor Manager"]
    end

    subgraph VISUALIZE["5. VISUALIZE: Data Presentation"]
        F -.-> W["Interactive Next.js Dashboard"]
        I -.-> W
        M -.-> W
        U -.-> W
    end
```

### 3.3 Core Component Breakdown

| Component ID | Component Name | Module Path | Core Responsibility |
|---|---|---|---|
| **CMP-1** | Ingestion Engine | `src/shelfwatcher/ingestion/` | Interfaces with RTSP, phone camera, folder replay (`replay.py`), and manual uploads. Hashes frames (SHA256). |
| **CMP-2** | Preprocessing & Quality | `src/shelfwatcher/ingestion/quality.py` | Laplacian blur variance check ($\ge 50$), brightness lux bounds ($[40, 230]$), static freeze check. |
| **CMP-3** | Privacy Sanitizer | `src/shelfwatcher/ingestion/privacy.py` | Detects human bodies (`class 11`) and applies irreversible Gaussian blurring prior to persistence. |
| **CMP-4** | Object & Gap Detector | `src/shelfwatcher/vision/detector.py` | YOLOv8s inference yielding bounding boxes, class probabilities, and explicit gap boxes. |
| **CMP-5** | Multi-Object Tracker | `src/shelfwatcher/vision/tracker.py` | Maintains track IDs across frames; distinguishes removal events from transient misses (3-frame buffer). |
| **CMP-6** | Shelf State Builder | `src/shelfwatcher/vision/counting.py` | Computes occupied facings, gap counts, fill percentages, and generates `shelf_snapshots`. |
| **CMP-7** | Demand Forecaster | `src/shelfwatcher/forecasting/` | Deep sequence model (LSTM) predicting $P_{10}, P_{50}, P_{90}$ 7-day quantile demand and stockout timestamp. |
| **CMP-8** | Reorder Engine | `src/shelfwatcher/reorder/` | Computes safety stock, covers lead time, enforces supplier MOQ and case packs, clamps to shelf capacity. |
| **CMP-9** | Agent Orchestrator | `src/shelfwatcher/agent/` | Manages restock tickets, enforces the ticket state machine, and logs tool execution to `agent_logs`. |
| **CMP-10**| Tool & Email Dispatcher| `src/shelfwatcher/agent/tools.py` | Formats and dispatches structured purchase request emails over SMTP (`aiosmtpd` in test). |
| **CMP-11**| Recheck Auditor | `src/shelfwatcher/tasks/schedules.py` | Schedules next-day visual verification to confirm physical shelf replenishment. |
| **CMP-12**| Interactive Dashboard | `frontend/src/app/` | Next.js glassmorphic dashboard visualizing shelf health, planograms, tickets, and simulation controls. |
| **CMP-13**| Relational Engine | `src/shelfwatcher/db/` | PostgreSQL database with 18 relational tables and strict foreign key integrity. |

### 3.4 Relational Database Architecture
PostgreSQL serves as the single source of truth across all system layers.

```mermaid
erDiagram
    STORES ||--o{ CAMERAS : owns
    STORES ||--o{ USERS : employs
    CAMERAS ||--o{ SHELVES : monitors
    CAMERAS ||--o{ FRAMES : captures
    SHELVES ||--o{ PLANOGRAMS : organizes
    SKUS ||--o{ PLANOGRAMS : placed_in
    SKUS ||--o{ SKU_SUPPLIERS : sourced_from
    SUPPLIERS ||--o{ SKU_SUPPLIERS : supplies
    FRAMES ||--o{ DETECTIONS : contains
    SHELVES ||--o{ SHELF_SNAPSHOTS : records
    SHELVES ||--o{ EVENTS : logs
    SKUS ||--o{ DEMAND_SERIES : tracks
    SKUS ||--o{ FORECASTS : projects
    SKUS ||--o{ RESTOCK_TICKETS : triggers
    SHELVES ||--o{ RESTOCK_TICKETS : pertains_to
    SUPPLIERS ||--o{ RESTOCK_TICKETS : receives
    RESTOCK_TICKETS ||--o{ APPROVALS : requires
    RESTOCK_TICKETS ||--o{ OUTBOUND_EMAILS : sends
    RESTOCK_TICKETS ||--o{ VERIFICATIONS : verified_by
    RESTOCK_TICKETS ||--o{ AGENT_LOGS : audits
```

#### Key Relational Tables:
1. `stores` & `cameras`: Physical store topology, camera RTSP sources, and encryption keys.
2. `shelves` & `planogram`: Aisle and tier locations, ROI polygon coordinates, facing zone allocations, target SKU IDs, and depth capacities.
3. `skus` & `suppliers`: Master product data (bilingual English/Urdu titles, unit prices, case pack sizes, shelf life) and supplier trade agreements (lead times, MOQs, negotiated cost).
4. `frames` & `detections`: Ingested frame SHA256 hashes, validity flags, quality scores, raw bounding boxes $[x_1, y_1, x_2, y_2]$, class confidences, and assigned track IDs.
5. `shelf_snapshots` & `events`: Aggregated facing counts, fill percentages, and discrete physical events (`ITEM_REMOVED`, `GAP_OPENED`, `SHELF_REFILLED`, `MISPLACED`).
6. `demand_series` & `forecasts`: Cleaned hourly/daily demand records with stockout censoring indicators, and multi-quantile forecast horizons ($P_{10}, P_{50}, P_{90}$).
7. `restock_tickets`, `approvals`, `verifications`: The operational lifecycle of every reorder, including financial approval notes, supplier emails, and photographic verification audits.

### 3.5 System Safety & Security Guardrails
To prevent automated errors from harming store operations, Restock Radar enforces non-negotiable safety rules:
- **Two-Frame Stability Filter ($N_{\text{CONSISTENT}} = 2$):** A shelf status transition (e.g., from `OK` to `LOW` or `EMPTY`) requires two consecutive matching visual observations, eliminating transient detection flicker.
- **Strict Financial Approval Limit:** Any restock ticket exceeding **20,000 PKR** (configurable; 5,000 PKR in testing) or **200 units** is paused at `PENDING_APPROVAL`. The system strictly prohibits automated bypasses or timeout auto-approvals.
- **Daily Budget & Frequency Caps:** Hard limits on total daily autonomous purchase orders (`MAX_AUTO_ORDERS_PER_DAY = 10`) and daily expenditure (`MAX_AUTO_SPEND_PER_DAY = 50,000 PKR`).
- **Emergency Hardware Kill Switch:** An instant override toggle (`AGENT_ENABLED = false`) that halts all autonomous supplier communications immediately.
- **Read-Only Database Guards:** The Generative AI / Text-to-SQL module runs under a restricted PostgreSQL user permitted only `SELECT` operations, with strict regex blocking of data manipulation commands (`DROP`, `DELETE`, `UPDATE`, `INSERT`).

---

## 4. Technical Approach & Methodological Design

### 4.1 Visual Shelf Perception & State Construction
Visual shelf state construction converts raw pixels into structured inventory metrics:

```
[Raw Frame 960x960] ──► [Quality Gate] ──► [YOLOv8s Detect] ──► [Planogram ROI Intersection] ──► [State Calculation]
```

1. **Facing Occupancy & Fill Rate Calculation:**
   $$\text{Fill Percentage} = \left( \frac{\text{Occupied Facings}}{\text{Total Facings}} \right) \times 100$$
   - `OK` (Green): $\text{Fill \%} \ge 80\%$
   - `LOW` (Amber): $30\% \le \text{Fill \%} < 80\%$
   - `EMPTY` (Red): $\text{Fill \%} < 30\%$
   - `UNKNOWN` (Gray): Frame fails quality gate (low light, extreme blur, frozen camera).

2. **Explicit Gap Resolution vs. Missing Detections:**
   The YOLO model is trained with an explicit `gap` class. When a facing zone is empty, the detector predicts a gap bounding box. The state builder calculates the spatial Intersection over Union (IoU) between the planogram zone polygon and detected gaps:
   $$\text{IoU}(\text{Zone}, \text{Detection}) = \frac{\text{Area}(\text{Zone} \cap \text{Detection})}{\text{Area}(\text{Zone} \cup \text{Detection})}$$
   If $\text{IoU} > 0.30$, the system confirms an empty facing rather than a detection failure.

3. **Temporal Tracking & Event Derivation:**
   - **Removal vs. Miss Tolerance:** An item track disappearing for fewer than 3 frames is classified as a transient detection miss (`DETECTION_MISS`). If it remains absent beyond 3 frames, it triggers an `ITEM_REMOVED` event.
   - **Customer Put-Back Window:** If an item is removed and reappears within 5 minutes, it is classified as a customer put-back (`PUT_BACK`) rather than a sale, preventing phantom demand spikes.

### 4.2 Demand Forecasting & Stockout Time Estimation
Downstream forecasting models demand using empirical removal events and POS transactions:

1. **Censored Demand Correction:** When a shelf sits at 0 units for 6 hours, observed sales during that period are 0. Treating this as zero customer demand would severely bias the forecaster downward. Restock Radar flags intervals with `stockout_flag = true` and imputes latent unconstrained demand.
2. **Multi-Quantile Pinball Loss Function:**
   To provide safe inventory buffers, the model outputs three quantiles ($q \in \{0.10, 0.50, 0.90\}$) using the pinball loss:
   $$\mathcal{L}_q(y, \hat{y}_q) = \max \Big( q (y - \hat{y}_q), (1 - q)(\hat{y}_q - y) \Big)$$
   - $P_{50}$: Expected median demand used for base ordering.
   - $P_{90}$: High-demand upper bound used for safety stock sizing.
3. **Predicted Time-to-Stockout ($T_{\text{OOS}}$):**
   $$T_{\text{OOS}} = t_{\text{current}} + \frac{\text{Current Shelf Units}}{\hat{D}_{\text{hourly}}(P_{50})}$$
   If $T_{\text{OOS}} - t_{\text{current}} \le \text{Supplier Lead Time} + \text{Buffer Hours}$ (12 hours), the reorder engine immediately fires.

### 4.3 Autonomous Reordering Mathematics
The reordering engine executes deterministic inventory calculations:

1. **Reorder Point ($ROP$):**
   $$ROP = \left( \hat{D}_{\text{daily}} \times L \right) + SS$$
   where $L$ is supplier lead time in days, and Safety Stock ($SS$) is:
   $$SS = Z \times \sigma_D \times \sqrt{L}$$
   with $Z = 1.645$ for a 95% service level.
2. **Order Quantity Determination:**
   $$\text{Raw Qty} = \left( \hat{D}_{\text{daily}} \times \text{Cover Days} \right) + SS - (\text{Shelf Stock} + \text{On Order})$$
   $$\text{Final Qty} = \text{Clamp}\Big( \text{RoundUpToPack}(\max(\text{Raw Qty}, \text{MOQ})), \text{Shelf Capacity} \Big)$$
   - Prevents orders exceeding maximum physical shelf depth.
   - Idempotency locks prevent duplicate reorder tickets for the same SKU while an open order is in flight.

### 4.4 Data Visualization Design Philosophy
Data visualization in Restock Radar is built to provide actionable situational awareness:
- **Spatial Shelf Digital Twin:** Visual overlays mapping detected bounding boxes and empty gap boxes directly onto shelf photography.
- **Planogram Zone Grid:** A top-level summary indicating product categories, price points, current vs. capacity counts, and health status indicators.
- **Real-Time Visual Encoding:**
  - High-contrast badges for instant state identification (`OK`, `LOW`, `EMPTY`, `UNKNOWN`).
  - Progress meters displaying current fill percentages against the 85% optimal target.
- **Time-Series Depletion Visualization:** Historical snapshot trendlines charting shelf depletion rates over time to expose consumption velocity.
- **Human-in-the-Loop Approval Action Cards:** Clean modal cards summarizing ticket costs, unit volumes, and model reasoning, allowing managers to approve, reject, or edit order quantities in one click.

### 4.5 Phased Implementation Roadmap

```
[M0-M1: Setup & Data] ──► [M2-M4: Vision & Tracking] ──► [M5-M7: Forecasting & Replay] ──► [M8-M9: Agent & Recheck] ──► [M10-M12: UI, GenAI & Hardening]
```

| Milestone | Target Weeks | Focus Area | Key Deliverables & Validation Criteria |
|---|---|---|---|
| **M0: Setup** | Week 1 | Infrastructure | Python environment, PostgreSQL schema, `.env`, simulated clock (`SIM_NOW`), unified `run.py`. |
| **M1: Data & Demo** *(Current)* | Weeks 2–3 | Data & Planning | Mini-shelf dataset (300 images), 12 ontology classes, session splits, Data Card, FastAPI + Next.js PoC demo. |
| **M2: Detector** | Weeks 4–5 | Vision Core | Fine-tune YOLOv8s on mini-shelf dataset. Target: $\text{mAP@0.5} \ge 0.85$, count accuracy $\ge 90\%$. |
| **M3: Ingestion** | Weeks 6–7 | Video Pipeline | Replay source, camera ingestion, Laplacian quality gate, Gaussian privacy filter. |
| **M4: Tracking** | Week 8 | Spatio-Temporal | IoU/ByteTrack tracking, miss tolerance, put-back detection. Target: ID switches $< 5\%$. |
| **M5: Demand Sim** | Weeks 9–10 | Time-Series | Synthesize 200 days demand history with holidays and stockout censoring; link demand to visual replay. |
| **M6: Dashboard v1** | Week 11 | Visualization | Full Next.js frontend with live perception, history charts, planogram inspector, and sim stepper. |
| **M7: Forecasting**| Weeks 12–14| Deep Learning | Multi-quantile LSTM with SKU embeddings. Target: $\text{WAPE} \le 25\%$ on fast movers, beating baselines. |
| **M8: Reorder** | Week 15 | Inventory Logic | Pure deterministic formulas for ROP, safety stock, MOQ, pack size rounding, and shelf clamps. |
| **M9: Agent & HITL**| Weeks 16–18| Agentic System | Ticket state machine, approval gating (>20,000 PKR), SMTP PO dispatch, next-day visual recheck. |
| **M10: Chatbot** | Weeks 19–20| NLP / GenAI | Read-only Text-to-SQL assistant supporting English and Urdu with adversarial SQL injection guards. |
| **M11: Summaries** | Weeks 21–22| Localization | Automated daily markdown operational summaries with 100% database-verified figures in English and Urdu. |
| **M12: Hardening** | Weeks 23–25| Pilot & Defense | End-to-end scripted scenario evaluation (S1–S10), pilot evaluation, final report and presentation. |

---

## 5. Milestone 1 Initial Demo & Proof of Concept

### 5.1 Completed Milestone 1 Artifacts
All foundational prerequisites for Milestone 1 have been implemented, verified, and integrated into the active repository:

1. **Synthetic Mini-Shelf Dataset Generator (`generate_m1_dataset.py` & `mini_shelf_gen.py`):**
   - Implemented a programmatic renderer that synthesizes realistic retail shelf images ($960 \times 960$) with 2 shelf levels, 5 facing columns per level, realistic product textures, labels, and shadow backings.
   - Generated **300 annotated images** strictly partitioned across three independent sessions:
     - **Session 1 (Train):** 210 images (~1,480 item boxes, 620 gap boxes)
     - **Session 2 (Validation):** 45 images (~315 item boxes, 135 gap boxes)
     - **Session 3 (Test):** 45 images (~315 item boxes, 135 gap boxes)
   - Stored in standard YOLO directory format under `backend/data/yolo/`.

2. **Relational Database Engine & Seeding (`models.py` & `init_db.py`):**
   - Implemented 18 SQLAlchemy database tables covering stores, cameras, shelves, SKUs, planograms, suppliers, snapshots, tickets, and verifications.
   - Seed script pre-populates a reference supermarket environment:
     - 1 Target Store ("Al-Madina Supermarket, Gulberg III, Lahore")
     - 2 Shelf Units ("Dairy & Breakfast Tier A3" and "Staples & Condiments Tier B1")
     - 10 Master Grocery SKUs with bilingual English/Urdu metadata
     - 2 Tier Planograms with assigned facing zones, depth capacities, and baseline price points
     - 2 Master Suppliers ("Habib Dairy Logistics" and "National Foods Distribution")

3. **FastAPI Backend Server (`src/shelfwatcher/api/` & `run.py`):**
   - High-performance REST endpoints serving live dashboard requests:
     - `GET /shelves`: Returns all active shelf units with live item counts, gap counts, fill percentages, and health statuses (`OK`, `LOW`, `EMPTY`).
     - `GET /shelves/{id}/state`: Returns detailed shelf metadata, planogram mappings, and recent visual frame paths.
     - `GET /shelves/{id}/history`: Returns historical snapshot time-series data for depletion visualization.
     - `GET /tickets`: Returns all active restock tickets, approval statuses, supplier purchase orders, and cost breakdowns.
     - `POST /sim/advance`: Controls the simulated clock and advances visual frames.

4. **Next.js Modern Glassmorphic Dashboard (`frontend/src/app/`):**
   - Full React/TypeScript web application delivering real-time visual telemetry:
     - **Shelf Overview Cards:** Displaying real-time status badges, item counts, gap counts, and dynamic progress bars.
     - **Visual Shelf Digital Twin:** Interactive view rendering shelf imagery with detected bounding boxes and planogram ROI coordinates.
     - **Planogram Zone Inspector:** Displays product names (English and Urdu), unit prices, facing allocations, and depth capacities.
     - **Restock Ticket & HITL Approval Center:** Displays generated reorder tickets, financial costs, and human approval buttons.
     - **Simulation Stepper Controls:** Allows managers and evaluators to step through time and observe simulated depletion in real time.

### 5.2 Milestone 1 Verification Results

```
======================================================================
  RESTOCK RADAR: MILESTONE 1 VERIFICATION & BENCHMARK SUMMARY
======================================================================
[*] Mini-Shelf Dataset Generation:
    - Total Images:            300
    - Training Images:         210 (Session 1)
    - Validation Images:       45  (Session 2)
    - Held-out Test Images:    45  (Session 3)
    - Total Bounding Boxes:    ~2,865 (Items + Gaps)
    - Class Balance:           10 SKUs evenly distributed (~220/SKU) + ~890 Gaps
    - Data Origin Tag:         simulated (clean synthetic benchmark)

[*] Database Initialization & Integrity:
    - Schema Tables Created:   18 Core Relational Tables
    - Seed SKUs:               10 Grocery Products (Bilingual English/Urdu)
    - Seed Shelves:            2 Shelves (Aisle 3 & Aisle 4)
    - Planogram Allocations:   10 Configured Zones
    - Foreign Key Constraints: 100% Passed

[*] Backend API Readiness:
    - FastAPI Status:          Online (http://127.0.0.1:8000)
    - Interactive Swagger:     Available (http://127.0.0.1:8000/docs)
    - Shelf State Endpoint:    200 OK (<15ms latency)
    - Ticket Query Endpoint:   200 OK (<10ms latency)

[*] Interactive Dashboard Readiness:
    - Frontend Framework:      Next.js (React 19 + TypeScript)
    - Local Server:            Online (http://localhost:3000)
    - Visual Components:       Overview Cards, Digital Twin, Planogram Table,
                               Ticket Approval Modal, History Charts
======================================================================
[STATUS] MILESTONE 1 DONE CRITERIA SATISFIED
======================================================================
```

### 5.3 Initial Demo Walkthrough
The initial working PoC can be demonstrated in three steps:

1. **Start the Backend Service:**
   ```bash
   python backend/run.py --init-db
   ```
   *The script initializes the PostgreSQL database schema, verifies relational tables, seeds test stores, shelves, and SKUs, and launches the FastAPI server at `http://127.0.0.1:8000`.*

2. **Launch the Next.js Dashboard:**
   ```bash
   cd frontend
   npm run dev
   ```
   *Opens the Restock Radar dashboard at `http://localhost:3000`.*

3. **Explore Dashboard Telemetry:**
   - **Inspect Shelf Health:** The dashboard displays Shelf 1 ("Dairy & Breakfast Tier A3") with a real-time fill rate of 70%, 7 occupied facings, and 3 empty gaps (Status: `LOW`).
   - **Examine the Planogram:** The zone table outlines each facing from Zone 1 to Zone 5, showing target items (e.g., Habib Milk 1L, National Corn Flakes 375g), allocated facings, and maximum shelf depth capacity.
   - **Review Generated Purchase Orders:** The Reorder Ticket card displays a pending restock order for 120 units of Habib Milk 1L totaling 33,600 PKR. Because this exceeds the 20,000 PKR threshold, it is held in `PENDING_APPROVAL`, awaiting manager review.

---

## 6. Risks, Challenges & Mitigation Strategies

| Risk / Challenge | Potential Operational Impact | Built-in Technical Mitigation |
|---|---|---|
| **Severe Occlusion & Visual Stacking** | Products located behind the front row cannot be seen by overhead cameras. | Integrated `depth_factor` and `depth_capacity` parameters in the planogram model. System focuses primarily on **front-facing availability** (what the shopper actually sees). |
| **Look-Alike Product Packaging** | Visually similar juice or milk variants (e.g., Apple vs. Orange juice) may be confused by single-stage detectors. | Standardized high-resolution $960 \times 960$ input scale; modular architecture supports a two-stage pipeline (generic item detector $\rightarrow$ fine-grained crop classifier) if fine-tuning validation mAP drops below target. |
| **Censored Demand Artifacts** | Zero sales during stockout intervals distort forecasting models downward. | The ingestion pipeline records explicit `stockout_flag` booleans in `demand_series`, enabling downstream models to impute latent demand during out-of-stock periods. |
| **Camera Feed Dropouts or Lighting Shifts** | Blurry frames or abrupt lighting cuts could trigger false stockout alerts. | Automated `QualityGate` checks Laplacian blur variance ($\ge 50$) and brightness ($[40, 230]$). Invalid frames are marked `valid_flag = false` with shelf status set to `UNKNOWN`. |
| **LLM Hallucinations in Financial Operations** | Generative models might place incorrect order quantities or invent inventory figures. | Strictly decoupled architecture: the LLM never writes to the database directly or computes reorder math. All purchase calculations are pure deterministic Python functions. |

---

## 7. Next Steps & Milestone 2 Transition Plan

With Milestone 1 successfully completed and verified, the project transitions into **Milestone 2: Detector Fine-Tuning & On-Shelf Counting**:
1. **Model Training:** Fine-tune `yolov8s.pt` on the 300 generated mini-shelf images using the Ultralytics framework (`backend/scripts/train_detector.py`).
2. **Hyperparameter Configuration:** Train for 50 epochs with early stopping, using an image scale of 960, brightness/contrast jitter, and perspective augmentations.
3. **Validation & Benchmark Targets:**
   - Achieve mean Average Precision ($\text{mAP@0.5}$) $\ge 0.85$ across all 12 classes.
   - Achieve exact shelf counting accuracy $\ge 90\%$ (and within $\pm 1$ item accuracy $\ge 97\%$) on the Session 3 test split.
   - Export champion weights to `backend/models/detector/v1/best.pt` and register metrics in `model_registry`.

---

## 8. Conclusion
Milestone 1 establishes the operational, mathematical, and architectural foundations for Restock Radar. By identifying the critical flaw in traditional POS inventory monitoring—the "Phantom Inventory" blind spot—and designing a unified **See → Predict → Act → Verify** closed-loop system, Restock Radar provides a scalable, non-invasive solution to retail stockouts. 

The initial Proof-of-Concept successfully demonstrates data generation across 12 ontology classes, a verified PostgreSQL relational schema, high-performance REST APIs, and an interactive Next.js dashboard. The project is fully on schedule to enter Milestone 2 model training.
