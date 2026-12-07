"""
Model registry (PROJECT_CONTEXT Section 9.13): provenance for the detector and classifier
artifacts, with checksum and class-map verification. Never exposes absolute filesystem paths.
"""
import hashlib
import json
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from src.shelfwatcher.config import settings


def sha256_file(path: str, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


@lru_cache(maxsize=8)
def _cached_checksum(path: str, mtime: float, size: int) -> str:
    return sha256_file(path)


def file_checksum(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    st = os.stat(path)
    return _cached_checksum(path, st.st_mtime, st.st_size)


def load_registry() -> Dict[str, Any]:
    path = settings.resolve_path(settings.registry_path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Model registry not found at '{path}' (REGISTRY_PATH).")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_class_names() -> List[str]:
    path = settings.resolve_path(settings.class_mapping_path)
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return list(json.load(f).get("classifier_classes", []))


def verify_artifact(kind: str, entry: Dict[str, Any], configured_weights: str) -> Dict[str, Any]:
    """Check that the configured weights exist and match the registered checksum."""
    resolved = settings.resolve_path(configured_weights)
    exists = os.path.exists(resolved)
    actual = file_checksum(resolved) if exists else None
    expected = (entry.get("checksum_sha256") or "").upper() or None
    issues: List[str] = []
    if not exists:
        issues.append(f"{kind} weights missing at configured path '{configured_weights}'")
    elif expected and actual != expected:
        issues.append(f"{kind} weights checksum does not match registry.json")
    return {
        "weights_present": exists,
        "checksum_expected": expected,
        "checksum_actual": actual,
        "checksum_verified": bool(exists and expected and actual == expected),
        "issues": issues,
    }


def registry_report() -> Dict[str, Any]:
    """Return registered provenance plus live verification of the configured artifacts."""
    reg = load_registry()
    det = reg.get("detector", {})
    cls = reg.get("classifier", {})
    class_names = load_class_names()

    det_check = verify_artifact("detector", det, settings.detector_weights)
    cls_check = verify_artifact("classifier", cls, settings.classifier_weights)
    issues = det_check["issues"] + cls_check["issues"]
    if cls.get("num_classes") is not None and cls.get("num_classes") != len(class_names):
        issues.append(
            f"class_names.json lists {len(class_names)} classes but registry.json records {cls.get('num_classes')}"
        )

    def public(entry: Dict[str, Any]) -> Dict[str, Any]:
        keep = ("model_id", "version", "dataset", "dataset_revision", "license", "task", "classes",
                "num_classes", "image_size", "data_origin", "registered_at", "base_checkpoint",
                "metrics", "split", "notes")
        return {k: entry[k] for k in keep if k in entry}

    return {
        "detector": {**public(det), **{k: v for k, v in det_check.items() if k != "issues"}},
        "classifier": {**public(cls), **{k: v for k, v in cls_check.items() if k != "issues"},
                       "supported_sku_count": len(class_names)},
        "issues": issues,
        "ok": not issues,
    }
