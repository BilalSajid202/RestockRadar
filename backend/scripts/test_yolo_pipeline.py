"""
Standalone integration test for the two-stage YOLO shelf-monitoring pipeline.
Loads product_detector.pt and sku_classifier.pt once, runs detection -> cropping ->
classification -> UNKNOWN filtering -> visible SKU counting -> image annotation.
"""

import argparse
import os
import sys

import cv2

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.classifier import get_classifier
from src.shelfwatcher.vision.detector import get_detector
from src.shelfwatcher.vision.pipeline import run_two_stage_pipeline


def run_on_image(image_path: str, source_id: str) -> None:
    if not os.path.exists(image_path):
        print(f"[SKIP] Image not found: {image_path}")
        return

    image = cv2.imread(image_path)
    if image is None:
        print(f"[ERROR] Failed to decode image: {image_path}")
        return

    result = run_two_stage_pipeline(
        image=image,
        source_id=source_id,
        save_annotated=True,
        output_filename=f"test_{source_id}.jpg",
        data_origin="local_test",
    )

    print("\n" + "=" * 70)
    print(f" Inference Summary — {os.path.basename(image_path)}")
    print("=" * 70)
    print(f"  Source ID:              {result.source_id}")
    print(f"  Image Dimensions:       {result.image_width} x {result.image_height}")
    print(f"  Detector Version:       {result.detector_model_version}")
    print(f"  Classifier Version:     {result.classifier_model_version}")
    print(f"  Device / Latency:       {settings.inference_device} / {result.inference_ms:.1f} ms")
    print(f"  Total Detected Boxes:   {result.total_detected}")
    print(f"  Confidently Classified: {result.total_classified}")
    print(f"  UNKNOWN Count:          {result.unknown_count}")
    print(f"  Annotated Output:       {result.annotated_image_path}")
    print("\n  Visible SKU Counts (camera view only):")
    if result.visible_counts:
        for sku_name, cnt in result.visible_counts.items():
            print(f"    - {sku_name:<25} {cnt}")
    else:
        print("    (none above confidence threshold)")

    print("\n  Sample Detections (first 10):")
    for det in result.detections[:10]:
        status = "UNKNOWN" if det.is_unknown else det.predicted_class
        print(
            f"    [{det.index:02d}] box={[round(v, 1) for v in det.bbox]} "
            f"det_conf={det.detector_confidence:.3f} -> {status} "
            f"(cls_conf={det.classifier_confidence:.3f})"
        )
    print("=" * 70)


def main() -> None:
    parser = argparse.ArgumentParser(description="Test Two-Stage YOLO Shelf Pipeline")
    parser.add_argument("--image", type=str, default=None, help="Optional single image path to test")
    args = parser.parse_args()

    print("[*] Loading trained YOLO detector and classifier...")
    detector = get_detector()
    classifier = get_classifier()
    print(f"[OK] Detector loaded:   {detector.weights_path} (classes={detector.class_names})")
    print(f"[OK] Classifier loaded: {classifier.weights_path} ({len(classifier.model_names)} SKUs verified)")

    if args.image:
        run_on_image(args.image, "custom_image")
        return

    demo_img = os.path.join(BACKEND_DIR, "trained", "shelf_demo_annotated.jpg")
    run_on_image(demo_img, "shelf_demo")

    # Find an additional shelf image in data/replay or data/yolo/images/test
    extra_candidates = [
        os.path.join(BACKEND_DIR, "data", "replay", "20261008_080000.jpg"),
        os.path.join(BACKEND_DIR, "data", "raw", "cam1_20261008_052201_75cdffac.jpg"),
    ]
    for cand in extra_candidates:
        if os.path.exists(cand):
            run_on_image(cand, "additional_shelf")
            break


if __name__ == "__main__":
    main()
