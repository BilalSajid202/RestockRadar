import os

import cv2
from fastapi.testclient import TestClient

from src.shelfwatcher.api.main import app
from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.pipeline import run_two_stage_pipeline


def test_two_stage_pipeline_on_shelf_demo():
    demo_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "trained", "shelf_demo_annotated.jpg"
    )
    assert os.path.exists(demo_path)
    img = cv2.imread(demo_path)
    assert img is not None

    res = run_two_stage_pipeline(
        image=img,
        source_id="pytest_demo",
        save_annotated=True,
        output_filename="pytest_demo_annotated.jpg",
    )
    assert res.total_detected > 0
    assert res.total_classified + res.unknown_count == res.total_detected
    assert res.detector_model_version == settings.detector_model_version
    assert res.classifier_model_version == settings.classifier_model_version
    assert res.annotated_image_path is not None and os.path.exists(res.annotated_image_path)


def test_fastapi_endpoints(manager_headers):
    client = TestClient(app)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] in ("healthy", "degraded")

    r_models = client.get("/models", headers=manager_headers)
    assert r_models.status_code == 200
    assert r_models.json()["active"]["supported_sku_count"] == 28

    r_skus = client.get("/skus", headers=manager_headers)
    assert r_skus.status_code == 200
    assert len(r_skus.json()) == 28

    r_shelves = client.get("/shelves", headers=manager_headers)
    assert r_shelves.status_code == 200
    assert len(r_shelves.json()) >= 1
    assert {"shelf_id", "name"} <= set(r_shelves.json()[0])
