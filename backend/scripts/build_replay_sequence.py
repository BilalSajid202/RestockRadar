"""
Build a timestamped replay sequence from one real shelf photo by removing detected products
with documented, programmatic edits (OpenCV inpainting). The sequence exercises the
monitoring logic end to end with the real detector: persistent removals, a one-frame
dropout that the consistency rule must ignore, a restock, and a frame the quality gate rejects.

    python scripts/build_replay_sequence.py                       # trained/shelf_demo_annotated.jpg -> data/replay
    python scripts/build_replay_sequence.py --source my_shelf.jpg --out data/replay_custom

The frames are edited derivatives of a single photo (data_origin = local_test). They are not
real store footage and must not be used to report accuracy. manifest.json lists every edit
and the detector count measured on each generated frame.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import cv2
import numpy as np

from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.detector import get_detector

DEFAULT_SOURCE = os.path.join(BACKEND_DIR, "trained", "shelf_demo_annotated.jpg")
START = datetime(2026, 10, 8, 8, 0, tzinfo=timezone.utc)

# (label, removal group(s) applied, special effect)
PLAN = [
    ("baseline", [], None),
    ("baseline", [], None),
    ("two products removed", ["A"], None),
    ("removal persists", ["A"], None),
    ("two more removed", ["A", "B"], None),
    ("one-frame dropout (occlusion-like); consistency rule should ignore it", ["A", "B", "C"], None),
    ("state persists", ["A", "B"], None),
    ("state persists", ["A", "B"], None),
    ("restocked", [], None),
    ("restocked", [], None),
    ("lights off: quality gate should reject", [], "dark"),
    ("baseline", [], None),
]


def _resize(img: np.ndarray, long_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    scale = long_side / max(h, w)
    if scale >= 1:
        return img
    return cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def _pick_groups(boxes, width: int, height: int):
    """Choose six well-separated, mid-sized boxes from the most populated shelf row."""
    cands = []
    for b in boxes:
        x1, y1, x2, y2 = b.bbox.as_xyxy()
        area = (x2 - x1) * (y2 - y1) / (width * height)
        if 0.004 < area < 0.05 and y1 > 0.1 * height and y2 < 0.95 * height:
            cands.append((x1, y1, x2, y2))
    if len(cands) < 6:
        raise SystemExit(f"Only {len(cands)} usable product boxes detected; need at least 6.")
    # group by row: cluster on vertical centre
    cands.sort(key=lambda r: (r[1] + r[3]) / 2)
    rows, current = [], [cands[0]]
    for r in cands[1:]:
        if abs((r[1] + r[3]) / 2 - (current[-1][1] + current[-1][3]) / 2) < 0.04 * height:
            current.append(r)
        else:
            rows.append(current)
            current = [r]
    rows.append(current)
    row = max(rows, key=len)
    if len(row) < 6:
        row = sorted(cands, key=lambda r: r[0])
    row.sort(key=lambda r: r[0])
    step = max(1, len(row) // 6)
    chosen = [row[i * step] for i in range(6)]
    return {"A": chosen[0:2], "B": chosen[2:4], "C": chosen[4:5]}


def _remove(img: np.ndarray, rects) -> np.ndarray:
    out = img.copy()
    mask = np.zeros(img.shape[:2], np.uint8)
    for x1, y1, x2, y2 in rects:
        pad = 3
        mask[max(0, int(y1) - pad):int(y2) + pad, max(0, int(x1) - pad):int(x2) + pad] = 255
    # Fill with a neutral dark shelf-back tone (with a vertical shading gradient), then smooth the seam.
    for x1, y1, x2, y2 in rects:
        xa, ya, xb, yb = int(x1), int(y1), int(x2), int(y2)
        if yb <= ya or xb <= xa:
            continue
        shade = np.linspace(28, 44, yb - ya, dtype=np.float32)[:, None, None]
        out[ya:yb, xa:xb] = np.clip(shade + np.array([0, 1, 3], np.float32), 0, 255).astype(np.uint8)
    return cv2.inpaint(out, cv2.dilate(mask, np.ones((5, 5), np.uint8)) - mask, 5, cv2.INPAINT_TELEA)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--out", default=settings.resolve_path(settings.replay_dir))
    parser.add_argument("--long-side", type=int, default=1280)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--clean", action="store_true", help="Delete existing images in --out first")
    args = parser.parse_args()

    src = cv2.imread(args.source)
    if src is None:
        raise SystemExit(f"Cannot read source image {args.source}")
    base = _resize(src, args.long_side)
    h, w = base.shape[:2]
    det = get_detector()
    boxes = det.detect(base, conf=settings.detector_confidence)
    groups = _pick_groups(boxes, w, h)

    os.makedirs(args.out, exist_ok=True)
    if args.clean:
        for name in os.listdir(args.out):
            if name.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")) or name == "manifest.json":
                os.remove(os.path.join(args.out, name))

    rng = np.random.default_rng(args.seed)
    frames = []
    for i, (label, applied, effect) in enumerate(PLAN):
        ts = START + timedelta(minutes=30 * i)
        img = _remove(base, [r for g in applied for r in groups[g]]) if applied else base.copy()
        if effect == "dark":
            img = (img * 0.03).astype(np.uint8)
        else:  # mild sensor noise so consecutive frames are not byte-identical
            noise = rng.normal(0, 2.0, img.shape)
            img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        name = ts.strftime("%Y%m%d_%H%M%S") + ".jpg"
        cv2.imwrite(os.path.join(args.out, name), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        measured = len(det.detect(img, conf=settings.detector_confidence)) if effect != "dark" else None
        frames.append({
            "file": name, "captured_at": ts.isoformat(), "step": label,
            "removed_groups": applied, "removed_boxes": sum(len(groups[g]) for g in applied),
            "effect": effect, "detector_count_measured": measured,
        })
        print(f"{name}  removed={frames[-1]['removed_boxes']}  detected={measured}  {label}")

    manifest = {
        "data_origin": "local_test",
        "description": "Edited derivatives of one shelf photo for pipeline demonstration; not real store footage.",
        "source_image": os.path.relpath(args.source, BACKEND_DIR).replace("\\", "/"),
        "source_caveat": "The bundled source photo already contains drawn boxes and labels from an earlier run.",
        "image_size": [w, h],
        "detector_version": settings.detector_model_version,
        "detector_confidence": settings.detector_confidence,
        "removal_groups": {g: [[round(v, 1) for v in r] for r in rects] for g, rects in groups.items()},
        "edit_method": "box filled with a neutral dark shelf-back gradient, seam inpainted (OpenCV TELEA)",
        "frames": frames,
    }
    with open(os.path.join(args.out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Wrote {len(frames)} frames and manifest.json to {args.out}")


if __name__ == "__main__":
    main()
