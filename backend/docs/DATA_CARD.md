# Data card: Restock Radar

Last updated 2026-12-07. This page covers the data the models were trained on, the data bundled
with the repository, and the data the running system stores.

## Data-origin labels

Every frame and snapshot is stored with one of three labels. The API and dashboard show the label
next to the measurement.

| Label | Meaning |
|---|---|
| `public_dataset` | Public benchmark data (the training sets below) |
| `local_test` | Images processed in development or demos, including uploads and the bundled replay |
| `real_store` | Footage from an actual deployment. None exists in this repository |

## Training data (not bundled)

| Dataset | Used for | Notes |
|---|---|---|
| SKU-110K | Stage A detector | Dense retail shelf photos with one generic `object` class. It teaches where products are, not which product. |
| Anilot/MIMEX | Stage B classifier | Packaged-product images in 28 classes, listed in `models/class_names.json`. The SKU catalogue seeded into the database is exactly these 28 classes. |

The models were trained on Kaggle. The training notebooks and dataset splits are not part of this
repository, and no training metrics are stored in `models/registry.json`.

## Bundled data

| Path | What it is | Origin |
|---|---|---|
| `trained/shelf_demo_annotated.jpg` | One 2448×3264 photo of a coffee and creamer aisle. **It already contains drawn detection boxes and labels**, and its products are mostly outside the 28 MIMEX classes. | `local_test` |
| `data/replay/*.jpg` + `manifest.json` | 12 frames (960×1280) derived from the demo photo by `scripts/build_replay_sequence.py`: removals and a restock by inpainting detected product boxes, one dark frame, and mild sensor noise. The manifest lists every edit and the detector count measured on each frame. | `local_test` |
| `data/raw/` (a few files) | Frames saved by earlier development runs | `local_test` |

Earlier versions bundled a 12-class synthetic mini-shelf dataset (`data/yolo`), a simulated
demand history (`data/sim`) and flat synthetic replay renderings. Those belonged to the retired
forecasting design and have been removed.

## Runtime data

- **Frames:** each processed frame is written to `RAW_OUTPUT_DIR` with its SHA-256, size, quality
  metrics, source and data origin. Annotated frames go to `ANNOTATED_OUTPUT_DIR`.
- **Detections:** box, both confidences, predicted class, raw classifier class, top-3, UNKNOWN or
  crop reason, and model versions.
- **Snapshots:** visible counts, zone occupancy, thresholds, ROI bounds, latency, and the
  comparability verdict against the previous snapshot.
- **Events and alerts:** both link back to their snapshot and frame.
- **Media access:** images are served only by record ID, to authenticated users of the same store,
  and only from the configured data folders. No API response contains a filesystem path.
- **Assistant SQL:** the text-to-SQL validator cannot select path or checksum columns.

## Privacy

Shelf cameras can capture shoppers and staff. The system does not detect or blur people, and it
stores full frames. Before using real store footage:

- point cameras at shelves, not aisles,
- restrict who holds accounts,
- set a retention period for `data/raw` and `data/annotated`.

No automatic retention job exists yet.
