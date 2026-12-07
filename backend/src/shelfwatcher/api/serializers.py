"""JSON serializers for persisted observations. Media is referenced by API URL, never by disk path."""
from typing import Any, Dict, Optional

from src.shelfwatcher.db.models import (
    Alert,
    Detection,
    Frame,
    ShelfEvent,
    ShelfSnapshot,
)


def iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def snapshot_dict(s: ShelfSnapshot, include_occupancy: bool = True) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "snapshot_id": s.snapshot_id,
        "shelf_id": s.shelf_id,
        "frame_id": s.frame_id,
        "captured_at": iso(s.captured_at),
        "total_detected": s.total_detected or 0,
        "total_classified": s.total_classified or 0,
        "unknown_count": s.unknown_count or 0,
        "visible_counts": s.counts_json or {},
        "annotated_url": f"/media/snapshots/{s.snapshot_id}/annotated" if s.annotated_path else None,
        "raw_frame_url": f"/media/frames/{s.frame_id}" if s.frame_id else None,
        "detector_version": s.detector_version,
        "classifier_version": s.classifier_version,
        "data_origin": s.data_origin,
        "source_type": s.source_type,
        "inference": s.inference_json or {},
        "comparison": s.comparison_json or {},
    }
    if include_occupancy:
        out["zone_occupancy"] = s.zone_occupancy_json or {}
    return out


def detection_dict(d: Detection) -> Dict[str, Any]:
    return {
        "detection_id": d.detection_id,
        "frame_id": d.frame_id,
        "shelf_id": d.shelf_id,
        "zone_id": d.zone_id,
        "bbox": d.bbox,
        "bbox_norm": d.bbox_norm,
        "detector_confidence": round(d.detector_confidence or 0.0, 4),
        "predicted_class": d.predicted_class,
        "sku_id": d.sku_id,
        "classifier_confidence": round(d.classifier_confidence or 0.0, 4),
        "is_unknown": bool(d.is_unknown),
        "crop_valid": bool(d.crop_valid),
        "crop_reason": d.crop_reason,
        "raw_classifier_class": d.raw_classifier_class,
        "unknown_reason": d.unknown_reason,
        "top_k": d.top_k_json or [],
        "detector_version": d.detector_version,
        "classifier_version": d.classifier_version,
        "crop_url": f"/media/detections/{d.detection_id}/crop",
    }


def event_dict(e: ShelfEvent) -> Dict[str, Any]:
    ev = e.evidence_json or {}
    return {
        "event_id": e.event_id,
        "shelf_id": e.shelf_id,
        "zone_id": e.zone_id,
        "sku_id": e.sku_id,
        "sku_class": e.sku_class,
        "event_type": e.event_type,
        "before_count": e.before_count or 0,
        "after_count": e.after_count or 0,
        "delta": (e.after_count or 0) - (e.before_count or 0),
        "evidence": ev,
        "snapshot_id": ev.get("snapshot_id") or ev.get("curr_snapshot_id"),
        "occurred_at": iso(e.occurred_at),
    }


def alert_dict(a: Alert) -> Dict[str, Any]:
    status = "dismissed" if a.dismissed else ("acknowledged" if a.acknowledged else "open")
    return {
        "alert_id": a.alert_id,
        "shelf_id": a.shelf_id,
        "snapshot_id": a.snapshot_id,
        "frame_id": a.frame_id,
        "alert_type": a.alert_type,
        "severity": a.severity,
        "message": a.message,
        "evidence": a.evidence_json or {},
        "status": status,
        "acknowledged": bool(a.acknowledged),
        "dismissed": bool(a.dismissed),
        "acknowledged_by": a.acknowledged_by,
        "acknowledged_at": iso(a.acknowledged_at),
        "created_at": iso(a.created_at),
        "evidence_url": f"/media/snapshots/{a.snapshot_id}/annotated" if a.snapshot_id else (
            f"/media/frames/{a.frame_id}" if a.frame_id else None
        ),
    }


def frame_dict(f: Frame) -> Dict[str, Any]:
    return {
        "frame_id": f.frame_id,
        "camera_id": f.camera_id,
        "captured_at": iso(f.captured_at),
        "width": f.width,
        "height": f.height,
        "valid_flag": bool(f.valid_flag),
        "quality_score": f.quality_score,
        "quality": f.quality_json or {},
        "source": f.source,
        "data_origin": f.data_origin,
        "raw_frame_url": f"/media/frames/{f.frame_id}",
    }
