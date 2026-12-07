import json
import logging
import os
from typing import Dict, List, Optional

import numpy as np

from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.schemas import (
    ClassificationCandidate,
    ClassificationResult,
)

logger = logging.getLogger(__name__)


def load_class_mapping(mapping_path: Optional[str] = None) -> Dict:
    """Load class_names.json and return the parsed metadata dictionary."""
    resolved = settings.resolve_path(mapping_path or settings.class_mapping_path)
    if not os.path.exists(resolved):
        raise FileNotFoundError(
            f"Class mapping file not found at '{resolved}'. "
            "Verify CLASS_MAPPING_PATH in configuration."
        )
    with open(resolved, "r", encoding="utf-8") as f:
        return json.load(f)


class SKUClassifier:
    """
    Stage B: YOLO SKU crop classifier (`sku_classifier.pt`).
    Validates model class indices against `class_names.json`, loads once,
    and returns UNKNOWN when confidence is below threshold or class is unsupported.
    """

    def __init__(
        self,
        weights_path: Optional[str] = None,
        class_mapping_path: Optional[str] = None,
        device: Optional[str] = None,
        imgsz: Optional[int] = None,
        model_version: Optional[str] = None,
    ):
        resolved_weights = settings.resolve_path(weights_path or settings.classifier_weights)
        if not os.path.exists(resolved_weights):
            raise FileNotFoundError(
                f"Classifier weights not found at '{resolved_weights}'. "
                "Verify CLASSIFIER_WEIGHTS in configuration."
            )

        self.mapping_meta = load_class_mapping(class_mapping_path)
        self.expected_classes: List[str] = list(self.mapping_meta.get("classifier_classes", []))
        self.supported_class_set = set(self.expected_classes)

        from ultralytics import YOLO

        self.weights_path = resolved_weights
        self.device = device or settings.inference_device
        self.imgsz = imgsz or settings.classifier_image_size
        self.model_version = model_version or settings.classifier_model_version

        logger.info("Loading YOLO SKU classifier from %s (device=%s)", self.weights_path, self.device)
        self.model = YOLO(self.weights_path)
        self.model_names: Dict[int, str] = {
            int(k): str(v) for k, v in getattr(self.model, "names", {}).items()
        }

        self._verify_class_alignment()

    def _verify_class_alignment(self) -> None:
        """Confirm that classifier class indices match class_names.json exactly."""
        if not self.expected_classes:
            raise ValueError("class_names.json does not define 'classifier_classes'.")

        ordered_model_classes = [self.model_names[i] for i in sorted(self.model_names.keys())]
        if ordered_model_classes != self.expected_classes:
            raise ValueError(
                "Classifier model class indices do not match class_names.json! "
                f"Model={ordered_model_classes[:5]}... ({len(ordered_model_classes)}), "
                f"JSON={self.expected_classes[:5]}... ({len(self.expected_classes)})"
            )

    def _unknown(self, reason: str, raw_class=None, raw_idx=None, conf: float = 0.0, top_k=None) -> ClassificationResult:
        return ClassificationResult(
            predicted_class="UNKNOWN",
            raw_class=raw_class,
            raw_class_index=raw_idx,
            sku_id=None,
            confidence=conf,
            is_unknown=True,
            top_k=top_k or [],
            model_version=self.model_version,
            unknown_reason=reason,
        )

    def _result_from_probs(
        self,
        probs,
        threshold: float,
        sku_id_map: Optional[Dict[str, int]],
        top_k: int,
    ) -> ClassificationResult:
        """Apply the UNKNOWN rules to one Ultralytics `Probs` object."""
        if probs is None:
            return self._unknown("Classifier produced no probability output")

        top1_idx = int(probs.top1)
        top1_conf = float(probs.top1conf.item())
        raw_class = self.model_names.get(top1_idx)

        candidates: List[ClassificationCandidate] = []
        for idx, c_val in zip(list(probs.top5)[:top_k], list(probs.top5conf)[:top_k]):
            c_idx = int(idx)
            candidates.append(
                ClassificationCandidate(
                    class_index=c_idx,
                    class_name=self.model_names.get(c_idx, f"class_{c_idx}"),
                    confidence=round(float(c_val.item()), 4),
                )
            )

        if raw_class is None or raw_class not in self.supported_class_set:
            return self._unknown(f"Unsupported class '{raw_class}'", raw_class, top1_idx, top1_conf, candidates)

        if top1_conf < threshold:
            return self._unknown(
                f"Confidence {top1_conf:.3f} < threshold {threshold:.3f}", raw_class, top1_idx, top1_conf, candidates
            )

        return ClassificationResult(
            predicted_class=raw_class,
            raw_class=raw_class,
            raw_class_index=top1_idx,
            sku_id=sku_id_map.get(raw_class) if sku_id_map else None,
            confidence=top1_conf,
            is_unknown=False,
            top_k=candidates,
            model_version=self.model_version,
            unknown_reason=None,
        )

    def classify(
        self,
        crop_image: Optional[np.ndarray],
        conf_threshold: Optional[float] = None,
        sku_id_map: Optional[Dict[str, int]] = None,
        top_k: int = 3,
    ) -> ClassificationResult:
        """
        Classify a single cropped product image.
        Returns UNKNOWN if the crop is invalid, the class is unsupported, or confidence < threshold.
        """
        return self.classify_batch([crop_image], conf_threshold, sku_id_map, top_k)[0]

    def classify_batch(
        self,
        crops: List[Optional[np.ndarray]],
        conf_threshold: Optional[float] = None,
        sku_id_map: Optional[Dict[str, int]] = None,
        top_k: int = 3,
        batch_size: int = 32,
    ) -> List[ClassificationResult]:
        """
        Classify many crops with batched inference (much faster on CPU than one call per crop).
        Output order matches input order; invalid crops become UNKNOWN without running the model.
        """
        threshold = settings.sku_confidence if conf_threshold is None else float(conf_threshold)
        results: List[Optional[ClassificationResult]] = [None] * len(crops)
        valid_idx = [i for i, c in enumerate(crops) if c is not None and getattr(c, "size", 0) > 0]
        valid_set = set(valid_idx)
        for i in range(len(crops)):
            if i not in valid_set:
                results[i] = self._unknown("Empty or invalid crop")

        for start in range(0, len(valid_idx), batch_size):
            chunk = valid_idx[start:start + batch_size]
            preds = self.model.predict(
                source=[crops[i] for i in chunk],
                imgsz=self.imgsz,
                device=self.device,
                verbose=False,
            )
            if len(preds) != len(chunk):
                raise RuntimeError(
                    f"Classifier returned {len(preds)} results for a batch of {len(chunk)} crops."
                )
            for i, pred in zip(chunk, preds):
                results[i] = self._result_from_probs(getattr(pred, "probs", None), threshold, sku_id_map, top_k)

        return [r for r in results if r is not None]


_classifier_instance: Optional[SKUClassifier] = None


def get_classifier(
    weights_path: Optional[str] = None,
    class_mapping_path: Optional[str] = None,
    device: Optional[str] = None,
    force_reload: bool = False,
) -> SKUClassifier:
    """Return cached singleton SKUClassifier instance."""
    global _classifier_instance
    if force_reload or _classifier_instance is None:
        _classifier_instance = SKUClassifier(
            weights_path=weights_path,
            class_mapping_path=class_mapping_path,
            device=device,
        )
    elif weights_path is not None:
        resolved = settings.resolve_path(weights_path)
        if resolved != _classifier_instance.weights_path:
            _classifier_instance = SKUClassifier(
                weights_path=resolved,
                class_mapping_path=class_mapping_path,
                device=device,
            )
    return _classifier_instance


def classify_product_crop(
    crop: np.ndarray,
    conf_threshold: Optional[float] = None,
    sku_id_map: Optional[Dict[str, int]] = None,
) -> ClassificationResult:
    """Top-level interface returning SKU prediction and confidence for one crop."""
    return get_classifier().classify(
        crop_image=crop,
        conf_threshold=conf_threshold,
        sku_id_map=sku_id_map,
    )
