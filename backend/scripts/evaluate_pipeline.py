"""
Measure the two-stage pipeline on a folder of images: latency on this machine, detection and
UNKNOWN rates, and (optionally) visible-count error against hand-labelled ground truth.

    python scripts/evaluate_pipeline.py                         # data/replay, latency + rates only
    python scripts/evaluate_pipeline.py --images path/to/frames --ground-truth gt.json
    python scripts/evaluate_pipeline.py --runs 3 --out reports/eval.json

Ground truth JSON (only the frames you labelled need to be present):
    {"frame_001.jpg": {"total": 42, "counts": {"lays_classic": 6, "milka_chocolate": 4}}}

`total` is compared with total_detected (detector stage); `counts` with the classifier's
visible counts. Every number this script prints is labelled `local_test`: it describes these
images on this machine and is not a claim about real-store accuracy.
"""
import argparse
import glob
import json
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import cv2

from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.classifier import get_classifier
from src.shelfwatcher.vision.detector import get_detector
from src.shelfwatcher.vision.pipeline import run_two_stage_pipeline

IMAGE_EXTS = ("*.jpg", "*.jpeg", "*.png", "*.bmp")


def _percentile(values, pct):
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(pct / 100 * (len(ordered) - 1)))))
    return ordered[idx]


def _list_images(folder):
    files = []
    for pat in IMAGE_EXTS:
        files.extend(glob.glob(os.path.join(folder, pat)))
    return sorted(set(files))


def evaluate(images, ground_truth, runs, warmup):
    get_detector()
    get_classifier()
    per_image = []
    latencies = []

    if images and warmup:
        warm = cv2.imread(images[0])
        if warm is not None:
            for _ in range(warmup):
                run_two_stage_pipeline(warm, source_id="warmup", save_annotated=False, data_origin="local_test")

    for path in images:
        name = os.path.basename(path)
        img = cv2.imread(path)
        if img is None:
            per_image.append({"image": name, "error": "unreadable"})
            continue
        times, res = [], None
        for _ in range(runs):
            t0 = time.perf_counter()
            res = run_two_stage_pipeline(img, source_id="evaluate", save_annotated=False, data_origin="local_test")
            times.append((time.perf_counter() - t0) * 1000.0)
        latencies.extend(times)
        row = {
            "image": name,
            "size": [res.image_width, res.image_height],
            "latency_ms_median": round(statistics.median(times), 1),
            "total_detected": res.total_detected,
            "total_classified": res.total_classified,
            "unknown_count": res.unknown_count,
            "unknown_rate": round(res.unknown_count / res.total_detected, 3) if res.total_detected else None,
            "visible_counts": res.visible_counts,
        }
        gt = ground_truth.get(name)
        if gt:
            if "total" in gt:
                row["gt_total"] = gt["total"]
                row["total_abs_error"] = abs(res.total_detected - int(gt["total"]))
            if "counts" in gt:
                skus = set(gt["counts"]) | set(res.visible_counts)
                row["sku_abs_errors"] = {
                    s: abs(int(res.visible_counts.get(s, 0)) - int(gt["counts"].get(s, 0))) for s in sorted(skus)
                }
        per_image.append(row)

    ok = [r for r in per_image if "error" not in r]
    detected = sum(r["total_detected"] for r in ok)
    unknown = sum(r["unknown_count"] for r in ok)
    total_err = [r["total_abs_error"] for r in ok if "total_abs_error" in r]
    sku_err = [e for r in ok for e in r.get("sku_abs_errors", {}).values()]

    return {
        "data_origin": "local_test",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "machine": {"platform": platform.platform(), "processor": platform.processor() or None,
                    "python": platform.python_version(), "device": settings.inference_device},
        "models": {"detector": settings.detector_model_version, "classifier": settings.classifier_model_version,
                   "detector_image_size": settings.detector_image_size,
                   "classifier_image_size": settings.classifier_image_size},
        "thresholds": {"detector_confidence": settings.detector_confidence, "sku_confidence": settings.sku_confidence},
        "images_evaluated": len(ok),
        "images_unreadable": len(per_image) - len(ok),
        "runs_per_image": runs,
        "latency_ms": {
            "median": round(statistics.median(latencies), 1) if latencies else None,
            "p90": round(_percentile(latencies, 90), 1) if latencies else None,
            "max": round(max(latencies), 1) if latencies else None,
        },
        "total_detected": detected,
        "unknown_rate": round(unknown / detected, 3) if detected else None,
        "count_mae_total": round(statistics.mean(total_err), 2) if total_err else None,
        "count_mae_per_sku": round(statistics.mean(sku_err), 2) if sku_err else None,
        "ground_truth_images": len(total_err),
        "per_image": per_image,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", default=settings.resolve_path(settings.replay_dir))
    parser.add_argument("--ground-truth", default=None, help="JSON file of hand-labelled visible counts")
    parser.add_argument("--runs", type=int, default=1, help="Timed runs per image (median is reported)")
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--limit", type=int, default=None, help="Evaluate at most N images")
    parser.add_argument("--out", default=None, help="Write the full JSON report here")
    args = parser.parse_args()

    images = _list_images(args.images)[: args.limit]
    if not images:
        sys.exit(f"No images found in {args.images}")
    gt = {}
    if args.ground_truth:
        with open(args.ground_truth, "r", encoding="utf-8") as f:
            gt = json.load(f)

    report = evaluate(images, gt, max(1, args.runs), max(0, args.warmup))

    print(f"Images: {report['images_evaluated']} (unreadable: {report['images_unreadable']})  "
          f"device={report['machine']['device']}  data_origin=local_test")
    lat = report["latency_ms"]
    print(f"Latency per frame (ms): median {lat['median']}  p90 {lat['p90']}  max {lat['max']}")
    print(f"Products detected: {report['total_detected']}  UNKNOWN rate: {report['unknown_rate']}")
    if report["ground_truth_images"]:
        print(f"Count MAE (total, {report['ground_truth_images']} labelled images): {report['count_mae_total']}  "
              f"per-SKU MAE: {report['count_mae_per_sku']}")
    else:
        print("No ground truth supplied: count accuracy not measured.")

    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"Report written to {args.out}")


if __name__ == "__main__":
    main()
