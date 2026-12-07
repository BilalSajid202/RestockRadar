# Model card: Restock Radar two-stage shelf models

Last updated 2026-12-07. Every measurement on this page is `local_test`: these images, on one
laptop CPU. No accuracy has been measured on a real store's shelves.

## Models

| | Stage A: product detector | Stage B: SKU crop classifier |
|---|---|---|
| Registry id | `detector-v1` | `classifier-v1` |
| Weights | `models/detector/v1/best.pt` | `models/classifier/v1/best.pt` |
| SHA-256 | `16B587DC…79955` | `64CA9F37…FCA54` |
| Task | YOLO detect, one class (`object`) | YOLO classify (from `yolov8n-cls.pt`), 28 classes |
| Training data | SKU-110K (`public_dataset`) | Anilot/MIMEX (`public_dataset`) |
| Input size | 640 | 224 |
| Default threshold | `detector_confidence` 0.25 | `sku_confidence` 0.60 |

The full checksums are in `models/registry.json`. The API recomputes them at startup and reports
the result in `GET /models` and `GET /health`. The classifier's class order must match
`models/class_names.json` (tested in `tests/unit/test_classifier_mapping.py`).
`trained/product_detector.pt` and `trained/sku_classifier.pt` are byte-identical copies of the
registered weights; the application does not load them.

## How a detection becomes a count

1. The quality gate rejects dark, over-exposed, blurred or uniform frames. A rejected frame is
   stored with its reason and raises an alert; it is never silently dropped.
2. The detector runs on the shelf ROI, or on the whole frame when no ROI is set.
3. Each box is cropped with 2% padding. A crop smaller than 16 px on either side becomes
   UNKNOWN (`crop too small`) without being classified.
4. Crops are classified in batches. A top-1 confidence below `sku_confidence` becomes
   UNKNOWN. The raw top class and the top-3 predictions are still stored for review.
5. A per-SKU visible count includes only classified crops. UNKNOWN crops are counted separately.

Thresholds are runtime settings that an Admin can change. Every snapshot records the thresholds
and model versions that produced it, and snapshots taken under different settings are never
compared.

## Measured behaviour (local_test)

The machine is an Intel 8-thread laptop CPU (Family 6 Model 142) running PyTorch CPU under
Python 3.12. Commands:

- `scripts/evaluate_pipeline.py --runs 2` on `data/replay` (12 frames, 960×1280, about 140 boxes each).
- `scripts/build_replay_sequence.py` for the edited sequence.

| Measurement | Value |
|---|---|
| End-to-end latency per frame, median / p90 | 1.92 s / 2.13 s |
| Products detected per frame | 137–144 |
| UNKNOWN rate | 41% |
| Detector response to edits | 144 → 141 after removing 2 products, 139 after 4, 144 after restocking |

The detector responds to edits as expected, within about one detection of frame-to-frame jitter.
That jitter is why `consistency_frames` (default 2) and `count_change_tolerance` exist.

### The classifier is not reliable on products outside its 28 classes

The bundled demo photo is a coffee and creamer aisle. Almost none of its products are MIMEX classes.
On that photo the classifier assigns supported labels **with high confidence** to unsupported
products:

- about 55 creamer and coffee packs come out as `colgate_toothpaste`,
- Starbucks bags come out as `milka_chocolate` (0.9 or higher in the earlier `MODEL_CARD`
  run, which reported "72 confidently classified").

A confidence threshold alone therefore does **not** detect out-of-catalogue products. On shelves
that hold anything other than the 28 MIMEX products, treat per-SKU counts as unreliable. On this
demo, the per-SKU `possible_addition` and `possible_removal` events largely reflect label flicker
between frames, not real changes. The total detected count (Stage A) behaves much better.

The dashboard says this next to the confidence histogram and offers a review queue of crops.
A proper fix needs real training or calibration data from the target shelves. Candidates:

- an out-of-distribution score (top-1/top-2 margin or entropy) calibrated on store crops,
- an explicit "other product" class,
- retraining on store crops.

None of these has been done.

### The demo source image is contaminated

`trained/shelf_demo_annotated.jpg` already has green boxes and labels from an earlier run burned
into its pixels. The detector sees those drawings, and every replay frame inherits them. Use it
only to demonstrate the mechanics, never as a benchmark.

## Known limitations

- Public-dataset training does not establish accuracy on a particular store, camera angle,
  lighting or product range.
- No count ground truth exists for any image here, so count MAE has not been measured.
  `evaluate_pipeline.py --ground-truth` computes it once hand-labelled counts exist.
- Running on CPU limits the practical frame rate to roughly one frame every 2 s at 960×1280 with
  about 140 products.
- Visible counts never include hidden rows, back stock or products behind other products.
