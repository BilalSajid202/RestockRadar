from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

import cv2
import numpy as np

from src.shelfwatcher.vision.schemas import ClassifiedDetection


@dataclass
class ShelfZoneSpec:
    """Configured rectangular or polygon shelf zone in pixel or normalized coordinates."""

    zone_id: int
    name: str
    polygon: List[List[float]]  # [[x1, y1], [x2, y2], ...]
    normalized: bool = False


def point_in_polygon(x: float, y: float, polygon: Sequence[Sequence[float]]) -> bool:
    """Check whether point (x, y) lies inside or on the boundary of a polygon."""
    if len(polygon) < 3:
        return False
    contour = np.array(polygon, dtype=np.float32).reshape((-1, 1, 2))
    return cv2.pointPolygonTest(contour, (float(x), float(y)), False) >= 0


def assign_detection_to_zone(
    det: ClassifiedDetection,
    zones: List[ShelfZoneSpec],
    image_width: int,
    image_height: int,
) -> Optional[ShelfZoneSpec]:
    """Assign a detection to the first configured zone containing its bounding-box center."""
    if not zones:
        return None

    cx_px = (det.bbox[0] + det.bbox[2]) / 2.0
    cy_px = (det.bbox[1] + det.bbox[3]) / 2.0
    cx_norm = (det.bbox_norm[0] + det.bbox_norm[2]) / 2.0
    cy_norm = (det.bbox_norm[1] + det.bbox_norm[3]) / 2.0

    for z in zones:
        if z.normalized:
            if point_in_polygon(cx_norm, cy_norm, z.polygon):
                return z
        else:
            if point_in_polygon(cx_px, cy_px, z.polygon):
                return z
    return None


def assign_zones(
    detections: List[ClassifiedDetection],
    zones: Optional[List[ShelfZoneSpec]],
    image_width: int,
    image_height: int,
) -> Dict[str, Any]:
    """
    Assign detections to configured shelf zones and compute per-zone occupancy.
    Returns occupancy metadata only when zones are configured.
    """
    if not zones:
        return {}

    occupancy: Dict[str, Any] = {
        z.name: {
            "zone_id": z.zone_id,
            "name": z.name,
            "occupied": False,
            "total_detections": 0,
            "classified_count": 0,
            "unknown_count": 0,
        }
        for z in zones
    }

    for det in detections:
        matched = assign_detection_to_zone(det, zones, image_width, image_height)
        if matched is not None:
            det.zone_id = matched.zone_id
            det.zone_name = matched.name
            entry = occupancy[matched.name]
            entry["occupied"] = True
            entry["total_detections"] += 1
            if det.is_unknown:
                entry["unknown_count"] += 1
            else:
                entry["classified_count"] += 1

    return occupancy
