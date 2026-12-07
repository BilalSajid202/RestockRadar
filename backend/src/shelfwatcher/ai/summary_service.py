from datetime import datetime, timedelta
from typing import Any, Dict, List, Literal, Optional

from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.db.models import (
    Alert,
    ApprovalRequest,
    Camera,
    Frame,
    ScheduledRecheck,
    Shelf,
    ShelfEvent,
    ShelfSnapshot,
    Ticket,
)


def generate_operational_summary(
    db: Session,
    store_id: int = 1,
    period: Literal["daily", "weekly", "custom"] = "daily",
    language: Literal["en", "ur"] = "en",
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Generate a grounded daily, weekly, or custom-range operational summary
    covering all 10 required metrics without claiming sales or total inventory.
    """
    now = end_date or clock.now()
    if start_date is not None:
        window_start = start_date
    elif period == "weekly":
        window_start = now - timedelta(days=7)
    else:
        window_start = now - timedelta(days=1)

    frames_q = (
        db.query(Frame)
        .join(Camera, Frame.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Frame.captured_at >= window_start, Frame.captured_at <= now)
    )
    frames = frames_q.all()
    total_frames = len(frames)
    failed_frames = sum(1 for f in frames if not f.valid_flag)

    snaps = (
        db.query(ShelfSnapshot)
        .join(Shelf, ShelfSnapshot.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(
            Camera.store_id == store_id,
            ShelfSnapshot.captured_at >= window_start,
            ShelfSnapshot.captured_at <= now,
        )
        .all()
    )
    total_detected = sum(s.total_detected or 0 for s in snaps)
    total_classified = sum(s.total_classified or 0 for s in snaps)
    unknown_detections = sum(s.unknown_count or 0 for s in snaps)

    empty_zones: List[Dict[str, Any]] = []
    for s in snaps:
        occ = s.zone_occupancy_json or {}
        for z_name, z_info in occ.items():
            if isinstance(z_info, dict) and not z_info.get("occupied", True):
                empty_zones.append(
                    {
                        "shelf_id": s.shelf_id,
                        "snapshot_id": s.snapshot_id,
                        "zone_name": z_name,
                        "captured_at": s.captured_at.isoformat() if s.captured_at else None,
                    }
                )

    events = (
        db.query(ShelfEvent)
        .join(Shelf, ShelfEvent.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(
            Camera.store_id == store_id,
            ShelfEvent.occurred_at >= window_start,
            ShelfEvent.occurred_at <= now,
        )
        .all()
    )
    possible_additions = sum(1 for e in events if e.event_type == "possible_addition")
    possible_removals = sum(1 for e in events if e.event_type == "possible_removal")

    decreases = sorted(
        [
            {
                "event_id": e.event_id,
                "shelf_id": e.shelf_id,
                "sku_class": e.sku_class,
                "before_count": e.before_count,
                "after_count": e.after_count,
                "drop": (e.before_count or 0) - (e.after_count or 0),
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
            }
            for e in events
            if e.event_type == "possible_removal"
        ],
        key=lambda x: x["drop"],
        reverse=True,
    )[:5]

    open_tickets = (
        db.query(Ticket)
        .filter(Ticket.store_id == store_id, Ticket.status.in_(["open", "in_progress"]))
        .count()
    )
    pending_approvals = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.store_id == store_id, ApprovalRequest.status == "pending")
        .count()
    )
    camera_recheck_failures = (
        db.query(ScheduledRecheck)
        .filter(
            ScheduledRecheck.store_id == store_id,
            ScheduledRecheck.status == "failed",
            ScheduledRecheck.created_at >= window_start,
        )
        .count()
    )
    unack_alerts = (
        db.query(Alert)
        .join(Shelf, Alert.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Alert.acknowledged == False)
        .count()
    )

    metrics = {
        "period": period,
        "window_start": window_start.isoformat(),
        "window_end": now.isoformat(),
        "total_frames_processed": total_frames,
        "total_product_detections": total_detected,
        "total_classified_products": total_classified,
        "unknown_detections": unknown_detections,
        "zones_with_zero_visible_products": empty_zones,
        "largest_visible_count_decreases": decreases,
        "possible_additions": possible_additions,
        "possible_removals": possible_removals,
        "open_inspection_tickets": open_tickets,
        "outstanding_approvals": pending_approvals,
        "camera_or_inference_failures": failed_frames + camera_recheck_failures,
        "unacknowledged_alerts": unack_alerts,
    }

    if language == "ur":
        narrative = (
            f"آپریشنل خلاصہ ({period} | {window_start.date().isoformat()} تا {now.date().isoformat()}):\n"
            f"- کل پروسیس شدہ فریمز: {total_frames}\n"
            f"- نظر آنے والی مصنوعات کی شناخت: {total_detected} (درست درجہ بندی: {total_classified}, UNKNOWN: {unknown_detections})\n"
            f"- خالی شیلف زونز: {len(empty_zones)}\n"
            f"- ممکنہ اضافے (possible_addition): {possible_additions} | ممکنہ کمی (possible_removal): {possible_removals}\n"
            f"- کھلے معائنہ ٹکٹس: {open_tickets} | زیرِ التواء منظوریاں: {pending_approvals}\n"
            f"- کیمرہ یا کوالٹی ناکامیاں: {failed_frames + camera_recheck_failures}\n"
            "نوٹ: یہ اعداد و شمار صرف کیمرے کے مشاہدات پر مبنی ہیں اور تصدیق شدہ فروخت یا مکمل اسٹور انوینٹری کو ظاہر نہیں کرتے۔"
        )
    else:
        narrative = (
            f"Operational Summary ({period} | {window_start.date().isoformat()} to {now.date().isoformat()}):\n"
            f"- Total frames processed: {total_frames}\n"
            f"- Total product detections: {total_detected} (classified: {total_classified}, UNKNOWN: {unknown_detections})\n"
            f"- Shelf zones with zero visible products: {len(empty_zones)}\n"
            f"- Possible additions: {possible_additions} | Possible removals: {possible_removals}\n"
            f"- Open inspection tickets: {open_tickets} | Outstanding approvals: {pending_approvals}\n"
            f"- Camera or frame-quality failures: {failed_frames + camera_recheck_failures}\n"
            "Note: Counts reflect visible camera observations only and do not prove confirmed sales or total store inventory."
        )

    return {
        "language": language,
        "metrics": metrics,
        "summary_text": narrative,
    }
