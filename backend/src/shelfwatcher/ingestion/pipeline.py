"""
Shelf observation service: runs the two-stage YOLO pipeline for a shelf and persists a fully
traceable record (frame -> detections -> snapshot -> neutral events -> observational alerts).

Every stored measurement records its frame, timestamp, source, model versions, and the
thresholds that produced it (PROJECT_CONTEXT Sections 0.10, 10, and G6).
"""
import hashlib
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.config import BACKEND_DIR, settings
from src.shelfwatcher.db.models import (
    SKU,
    Alert,
    Camera,
    Setting,
    Shelf,
    ShelfEvent,
    ShelfSnapshot,
    ShelfZone,
)
from src.shelfwatcher.db.models import (
    Detection as DBDetection,
)
from src.shelfwatcher.db.models import (
    Frame as DBFrame,
)
from src.shelfwatcher.ingestion.base import FrameSource
from src.shelfwatcher.ingestion.quality import QualityResult, check_quality
from src.shelfwatcher.vision.comparison import (
    ComparisonEvent,
    SnapshotContext,
    check_comparability,
    detect_consistent_changes,
    frame_level_events,
)
from src.shelfwatcher.vision.pipeline import run_two_stage_pipeline
from src.shelfwatcher.vision.zones import ShelfZoneSpec

logger = logging.getLogger(__name__)
BACKEND_ROOT = BACKEND_DIR
VALID_DATA_ORIGINS = {"public_dataset", "local_test", "real_store"}


@dataclass
class RuntimeThresholds:
    detector_confidence: float
    sku_confidence: float
    unknown_rate_alert_threshold: float
    consistency_frames: int
    count_change_tolerance: int

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def _setting_value(rows: Dict[str, Any], key: str, default, cast, lo=None, hi=None):
    if key not in rows:
        return default
    try:
        value = cast(rows[key])
    except (TypeError, ValueError):
        logger.warning("Ignoring invalid setting %s=%r; using default %r", key, rows[key], default)
        return default
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        logger.warning("Ignoring out-of-range setting %s=%r; using default %r", key, value, default)
        return default
    return value


def get_runtime_thresholds(db: Session) -> RuntimeThresholds:
    """Read thresholds from the settings table (admin-editable), falling back to configuration."""
    rows = {r.key: r.value for r in db.query(Setting).all()}
    return RuntimeThresholds(
        detector_confidence=_setting_value(rows, "detector_confidence", settings.detector_confidence, float, 0.0, 1.0),
        sku_confidence=_setting_value(rows, "sku_confidence", settings.sku_confidence, float, 0.0, 1.0),
        unknown_rate_alert_threshold=_setting_value(
            rows, "unknown_rate_alert_threshold", settings.unknown_rate_alert_threshold, float, 0.0, 1.0
        ),
        consistency_frames=_setting_value(rows, "consistency_frames", settings.consistency_frames, int, 1, 20),
        count_change_tolerance=_setting_value(rows, "count_change_tolerance", settings.count_change_tolerance, int, 0, 1000),
    )


def compute_sha256(image: np.ndarray) -> str:
    return hashlib.sha256(image.tobytes()).hexdigest()


def _rel(path: str) -> str:
    """Store paths relative to backend/ when possible (portable), otherwise absolute."""
    try:
        rel = os.path.relpath(path, BACKEND_ROOT)
    except ValueError:  # different drive on Windows
        return os.path.abspath(path).replace("\\", "/")
    if rel.startswith(".."):
        return os.path.abspath(path).replace("\\", "/")
    return rel.replace("\\", "/")


def _load_sku_id_map(db: Session) -> Dict[str, int]:
    return {sku.class_name: sku.sku_id for sku in db.query(SKU).filter(SKU.is_active.is_(True)).all()}


def _load_shelf_zones(db: Session, shelf_id: int) -> List[ShelfZoneSpec]:
    zones = db.query(ShelfZone).filter(ShelfZone.shelf_id == shelf_id).order_by(ShelfZone.zone_id).all()
    return [
        ShelfZoneSpec(zone_id=z.zone_id, name=z.name, polygon=z.polygon_json, normalized=bool(z.normalized))
        for z in zones
        if z.polygon_json
    ]


def snapshot_context(snap: ShelfSnapshot, frame: Optional[DBFrame]) -> SnapshotContext:
    """Capture conditions of a stored snapshot, for comparability checks."""
    inf = snap.inference_json or {}
    thr = inf.get("thresholds") or {}
    return SnapshotContext(
        camera_id=frame.camera_id if frame else None,
        image_width=frame.width if frame else None,
        image_height=frame.height if frame else None,
        detector_version=snap.detector_version,
        classifier_version=snap.classifier_version,
        detector_confidence=thr.get("detector_confidence"),
        sku_confidence=thr.get("sku_confidence"),
        roi_bounds=inf.get("roi_bounds"),
    )


def _open_alert_exists(db: Session, shelf_id: int, alert_type: str, key: Optional[str]) -> bool:
    rows = (
        db.query(Alert)
        .filter(
            Alert.shelf_id == shelf_id,
            Alert.alert_type == alert_type,
            Alert.acknowledged.is_(False),
        )
        .order_by(desc(Alert.alert_id))
        .limit(50)
        .all()
    )
    return any((r.evidence_json or {}).get("dedup_key") == key for r in rows)


def _raise_alert(
    db: Session,
    shelf_id: int,
    alert_type: str,
    severity: str,
    message: str,
    evidence: Dict[str, Any],
    created_at: datetime,
    dedup_key: Optional[str] = None,
    snapshot_id: Optional[int] = None,
    frame_id: Optional[int] = None,
) -> Optional[Alert]:
    """Create an observational alert unless an identical one is still unacknowledged."""
    key = dedup_key or alert_type
    if _open_alert_exists(db, shelf_id, alert_type, key):
        return None
    alert = Alert(
        shelf_id=shelf_id,
        snapshot_id=snapshot_id,
        frame_id=frame_id,
        alert_type=alert_type,
        severity=severity,
        message=message,
        evidence_json={**evidence, "dedup_key": key},
        created_at=created_at,
    )
    db.add(alert)
    return alert


def _event_dict(ev: ComparisonEvent) -> Dict[str, Any]:
    return {
        "event_type": ev.event_type,
        "sku_class": ev.sku_class,
        "zone_name": ev.zone_name,
        "before_count": ev.before_count,
        "after_count": ev.after_count,
        "delta": ev.delta,
    }


def process_image_for_shelf(
    shelf: Shelf,
    image: np.ndarray,
    db: Session,
    source_type: str = "upload",
    filename: Optional[str] = None,
    captured_at: Optional[datetime] = None,
    data_origin: str = "local_test",
) -> Dict[str, Any]:
    """
    Quality-check one frame, run two-stage YOLO inference for a shelf, and persist the frame,
    detections, snapshot, neutral comparison events, and observational alerts.
    Returns a JSON-serializable result. Low-quality frames are recorded (never silently dropped)
    and returned with ok=False.
    """
    if data_origin not in VALID_DATA_ORIGINS:
        raise ValueError(f"data_origin must be one of {sorted(VALID_DATA_ORIGINS)}")

    ts = captured_at or clock.now()
    img_h, img_w = image.shape[:2]
    quality: QualityResult = check_quality(image)
    thresholds = get_runtime_thresholds(db)

    raw_dir = settings.resolve_path(settings.raw_output_dir)
    os.makedirs(raw_dir, exist_ok=True)
    img_sha = compute_sha256(image)
    ts_str = ts.strftime("%Y%m%d_%H%M%S")
    stem = os.path.splitext(os.path.basename(filename or ""))[0] or source_type
    safe_stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)[:60]
    raw_path = os.path.join(raw_dir, f"{source_type}_{shelf.shelf_id}_{ts_str}_{img_sha[:8]}_{safe_stem}.jpg")
    if not cv2.imwrite(raw_path, image):
        raise IOError("Failed to persist the raw frame to disk.")

    db_frame = DBFrame(
        camera_id=shelf.camera_id,
        captured_at=ts,
        path=_rel(raw_path),
        sha256=img_sha,
        width=img_w,
        height=img_h,
        valid_flag=quality.valid_flag,
        quality_score=quality.quality_score,
        quality_json={
            "brightness": round(quality.brightness, 2),
            "blur_variance": round(quality.blur_variance, 2),
            "identical_ratio": round(quality.identical_ratio, 4),
            "failure_reason": quality.failure_reason,
        },
        source=source_type,
        data_origin=data_origin,
    )
    db.add(db_frame)
    db.flush()

    camera = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first()
    if camera is not None:
        camera.last_seen = ts

    if not quality.valid_flag:
        db.add(ShelfEvent(
            shelf_id=shelf.shelf_id,
            event_type="low_quality_frame",
            before_count=0,
            after_count=0,
            evidence_json={"frame_id": db_frame.frame_id, "reason": quality.failure_reason},
            occurred_at=ts,
        ))
        _raise_alert(
            db, shelf.shelf_id, "low_quality_frame", "WARNING",
            f"Frame #{db_frame.frame_id} rejected by the quality gate: {quality.failure_reason}",
            {"frame_id": db_frame.frame_id, "quality_score": quality.quality_score},
            created_at=ts, frame_id=db_frame.frame_id,
        )
        db.commit()
        return {
            "ok": False,
            "valid_flag": False,
            "frame_id": db_frame.frame_id,
            "reason": quality.failure_reason,
            "quality": db_frame.quality_json,
            "raw_frame_url": f"/media/frames/{db_frame.frame_id}",
        }

    sku_id_map = _load_sku_id_map(db)
    zones = _load_shelf_zones(db, shelf.shelf_id)
    frame_res = run_two_stage_pipeline(
        image=image,
        source_id=f"shelf_{shelf.shelf_id}_{source_type}",
        frame_id=db_frame.frame_id,
        timestamp=ts,
        detector_conf=thresholds.detector_confidence,
        sku_conf=thresholds.sku_confidence,
        save_annotated=True,
        output_filename=f"ann_{shelf.shelf_id}_{ts_str}_{img_sha[:8]}_{db_frame.frame_id}.jpg",
        zones=zones,
        sku_id_map=sku_id_map,
        data_origin=data_origin,
        roi_polygon=shelf.roi_polygon,
    )

    for det in frame_res.detections:
        db.add(DBDetection(
            frame_id=db_frame.frame_id,
            shelf_id=shelf.shelf_id,
            zone_id=det.zone_id,
            bbox=[round(v, 2) for v in det.bbox],
            bbox_norm=list(det.bbox_norm),
            detector_confidence=det.detector_confidence,
            predicted_class=det.predicted_class,
            sku_id=det.sku_id,
            classifier_confidence=det.classifier_confidence,
            is_unknown=det.is_unknown,
            crop_valid=det.crop_valid,
            crop_reason=det.crop_reason,
            raw_classifier_class=det.raw_classifier_class,
            unknown_reason=det.unknown_reason,
            top_k_json=det.top_k,
            detector_version=det.detector_model_version,
            classifier_version=det.classifier_model_version,
        ))

    # Comparable history for the consistency rule (most recent first)
    k = thresholds.consistency_frames
    prior_snaps = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == shelf.shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .limit(k)
        .all()
    )
    curr_ctx = SnapshotContext(
        camera_id=shelf.camera_id,
        image_width=img_w,
        image_height=img_h,
        detector_version=frame_res.detector_model_version,
        classifier_version=frame_res.classifier_model_version,
        detector_confidence=thresholds.detector_confidence,
        sku_confidence=thresholds.sku_confidence,
        roi_bounds=frame_res.roi_bounds,
    )
    comparable_run: List[ShelfSnapshot] = []
    comparison_verdict: Dict[str, Any] = {"comparable": False, "reasons": ["no previous snapshot"]}
    for i, snap in enumerate(prior_snaps):
        frame = db.query(DBFrame).filter(DBFrame.frame_id == snap.frame_id).first() if snap.frame_id else None
        verdict = check_comparability(snapshot_context(snap, frame), curr_ctx)
        if i == 0:
            comparison_verdict = {**verdict.to_dict(), "previous_snapshot_id": snap.snapshot_id}
        if not verdict.comparable:
            break
        comparable_run.append(snap)

    db_snap = ShelfSnapshot(
        frame_id=db_frame.frame_id,
        shelf_id=shelf.shelf_id,
        captured_at=ts,
        total_detected=frame_res.total_detected,
        total_classified=frame_res.total_classified,
        unknown_count=frame_res.unknown_count,
        counts_json=frame_res.visible_counts,
        zone_occupancy_json=frame_res.zone_occupancy,
        annotated_path=_rel(frame_res.annotated_image_path) if frame_res.annotated_image_path else None,
        detector_version=frame_res.detector_model_version,
        classifier_version=frame_res.classifier_model_version,
        data_origin=data_origin,
        source_type=source_type,
        inference_json={
            "thresholds": frame_res.thresholds,
            "consistency_frames": k,
            "count_change_tolerance": thresholds.count_change_tolerance,
            "inference_ms": round(frame_res.inference_ms, 1),
            "device": settings.inference_device,
            "detector_image_size": settings.detector_image_size,
            "classifier_image_size": settings.classifier_image_size,
            "roi_bounds": frame_res.roi_bounds,
            "quality": frame_res.quality,
        },
        comparison_json={**comparison_verdict, "comparable_history": len(comparable_run)},
    )
    db.add(db_snap)
    db.flush()

    events: List[ComparisonEvent] = []
    if len(comparable_run) >= k:
        history = [s.counts_json or {} for s in reversed(comparable_run)] + [frame_res.visible_counts]
        events.extend(detect_consistent_changes(history, consistency_frames=k,
                                                tolerance=thresholds.count_change_tolerance))
    prev_unknown = comparable_run[0].unknown_count if comparable_run else 0
    events.extend(frame_level_events(curr_unknown=frame_res.unknown_count, prev_unknown=prev_unknown or 0,
                                     zone_occupancy=frame_res.zone_occupancy))

    zone_ids = {z.name: z.zone_id for z in zones}
    for ev in events:
        db.add(ShelfEvent(
            shelf_id=shelf.shelf_id,
            zone_id=zone_ids.get(ev.zone_name) if ev.zone_name else None,
            sku_id=sku_id_map.get(ev.sku_class) if ev.sku_class else None,
            sku_class=ev.sku_class,
            event_type=ev.event_type,
            before_count=ev.before_count,
            after_count=ev.after_count,
            evidence_json={
                **ev.evidence,
                "baseline_snapshot_id": comparable_run[-1].snapshot_id if comparable_run else None,
                "snapshot_id": db_snap.snapshot_id,
                "frame_id": db_frame.frame_id,
            },
            occurred_at=ts,
        ))

        if ev.event_type == "zone_empty":
            _raise_alert(
                db, shelf.shelf_id, "zone_empty", "WARNING",
                f"Zone '{ev.zone_name}' on {shelf.name} has no qualifying visible product detections.",
                {"snapshot_id": db_snap.snapshot_id, "frame_id": db_frame.frame_id, "zone": ev.zone_name},
                created_at=ts, dedup_key=f"zone_empty:{ev.zone_name}",
                snapshot_id=db_snap.snapshot_id, frame_id=db_frame.frame_id,
            )
        elif ev.event_type == "possible_removal" and ev.after_count == 0 and ev.sku_class:
            _raise_alert(
                db, shelf.shelf_id, "sku_not_visible", "INFO",
                f"{ev.sku_class} visible count fell from {ev.before_count} to 0 on {shelf.name} "
                "(possible removal, occlusion, or detection miss; not proof of sale).",
                {"snapshot_id": db_snap.snapshot_id, "frame_id": db_frame.frame_id, "sku_class": ev.sku_class,
                 "before_count": ev.before_count, "after_count": 0},
                created_at=ts, dedup_key=f"sku_not_visible:{ev.sku_class}",
                snapshot_id=db_snap.snapshot_id, frame_id=db_frame.frame_id,
            )

    if frame_res.total_detected > 0:
        unknown_rate = frame_res.unknown_count / frame_res.total_detected
        if unknown_rate >= thresholds.unknown_rate_alert_threshold:
            _raise_alert(
                db, shelf.shelf_id, "high_unknown_rate", "INFO",
                f"{frame_res.unknown_count} of {frame_res.total_detected} detected products were UNKNOWN "
                f"({unknown_rate:.0%}; below confidence threshold or unsupported SKU).",
                {"snapshot_id": db_snap.snapshot_id, "frame_id": db_frame.frame_id,
                 "unknown_count": frame_res.unknown_count, "total_detected": frame_res.total_detected,
                 "threshold": thresholds.unknown_rate_alert_threshold},
                created_at=ts, snapshot_id=db_snap.snapshot_id, frame_id=db_frame.frame_id,
            )

    db.commit()

    result = frame_res.to_dict()
    result.pop("annotated_image_path", None)  # never expose filesystem paths
    result.update({
        "ok": True,
        "shelf_id": shelf.shelf_id,
        "snapshot_id": db_snap.snapshot_id,
        "raw_frame_url": f"/media/frames/{db_frame.frame_id}",
        "annotated_frame_url": f"/media/snapshots/{db_snap.snapshot_id}/annotated" if db_snap.annotated_path else None,
        "comparison": db_snap.comparison_json,
        "events": [_event_dict(e) for e in events],
    })
    return result


def process_frame_source(
    camera_id: int,
    source: FrameSource,
    db: Session,
    max_frames: int = 1,
    data_origin: str = "local_test",
) -> Dict[str, Any]:
    """
    Read up to `max_frames` frames from any FrameSource and process every shelf attached to
    the camera. A frame that fails is reported in `errors` and the loop continues.
    """
    shelves = db.query(Shelf).filter(Shelf.camera_id == camera_id).order_by(Shelf.shelf_id).all()
    if not shelves:
        return {"ok": False, "error": f"No shelves configured for source {camera_id}", "frames": []}

    frames_out: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    read = 0
    try:
        while read < max_frames:
            frame = source.read()
            if frame is None:
                break
            read += 1
            for shelf in shelves:
                try:
                    res = process_image_for_shelf(
                        shelf=shelf, image=frame.image, db=db, source_type=frame.source,
                        filename=frame.filename, captured_at=frame.captured_at, data_origin=data_origin,
                    )
                    frames_out.append({"shelf_id": shelf.shelf_id, "filename": frame.filename, **res})
                except Exception as exc:  # recorded, not swallowed: returned to caller and logged
                    db.rollback()
                    logger.exception("Processing failed for frame %s on shelf %s", frame.filename, shelf.shelf_id)
                    errors.append({"shelf_id": shelf.shelf_id, "filename": frame.filename, "error": str(exc)})
    finally:
        source.close()

    for failure in source.failures:
        errors.append({"filename": failure.label, "error": failure.reason, "stage": "read"})

    return {
        "ok": bool(frames_out) and not any("stage" not in e for e in errors),
        "frames_read": read,
        "frames": frames_out,
        "errors": errors,
    }
