"""
End-to-end persistence, event, and alert flow through the API with a scripted two-stage pipeline,
so the assertions are deterministic and independent of what the real YOLO models predict.
"""
from datetime import datetime, timezone

import cv2
import numpy as np
import pytest

import src.shelfwatcher.ingestion.pipeline as ingest_pipeline
from src.shelfwatcher.db.models import Setting
from src.shelfwatcher.db.session import SessionLocal
from src.shelfwatcher.vision.schemas import ClassifiedDetection, FrameResult


def _noise_jpeg(seed: int, w: int = 320, h: int = 240) -> bytes:
    rng = np.random.default_rng(seed)
    ok, buf = cv2.imencode(".jpg", rng.integers(30, 220, (h, w, 3), dtype=np.uint8))
    assert ok
    return buf.tobytes()


def _det(i: int, cls: str, unknown: bool = False) -> ClassifiedDetection:
    return ClassifiedDetection(
        index=i, bbox=(10.0 * i, 10.0, 10.0 * i + 8, 30.0), bbox_norm=(0.01 * i, 0.04, 0.01 * i + 0.02, 0.12),
        detector_confidence=0.8, predicted_class="UNKNOWN" if unknown else cls, sku_id=None,
        classifier_confidence=0.3 if unknown else 0.9, is_unknown=unknown, crop_valid=True,
        raw_classifier_class=cls, unknown_reason="below_threshold" if unknown else None,
        top_k=[{"class_name": cls, "confidence": 0.9}],
    )


class ScriptedPipeline:
    """Returns a scripted visible-count sequence, one entry per call."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def __call__(self, image, **kwargs):
        self.calls.append(kwargs)
        counts, unknown = self.script.pop(0)
        dets, i = [], 0
        for cls, n in counts.items():
            for _ in range(n):
                dets.append(_det(i, cls))
                i += 1
        for _ in range(unknown):
            dets.append(_det(i, "mystery", unknown=True))
            i += 1
        h, w = image.shape[:2]
        return FrameResult(
            frame_id=kwargs.get("frame_id"), source_id=kwargs.get("source_id", "t"),
            timestamp=kwargs.get("timestamp") or datetime.now(timezone.utc), image_width=w, image_height=h,
            detector_model_version="detector-v1", classifier_model_version="classifier-v1",
            detections=dets, total_detected=len(dets), total_classified=len(dets) - unknown,
            unknown_count=unknown, visible_counts={k: v for k, v in counts.items() if v > 0},
            zone_occupancy={"Whole": {"zone_id": None, "occupied": bool(dets)}},
            thresholds={"detector_confidence": kwargs.get("detector_conf"), "sku_confidence": kwargs.get("sku_conf")},
            data_origin=kwargs.get("data_origin", "local_test"),
        )


@pytest.fixture()
def fresh_shelf(client, admin_headers):
    r = client.post("/admin/shelves", headers=admin_headers, json={"camera_id": 1, "name": "Test Shelf"})
    assert r.status_code == 201, r.text
    return r.json()["shelf_id"]


def _upload(client, headers, shelf_id, seed):
    return client.post(
        "/frames", headers=headers, data={"shelf_id": str(shelf_id)},
        files={"file": (f"f{seed}.jpg", _noise_jpeg(seed), "image/jpeg")},
    )


def test_observation_flow_events_alerts_and_traceability(client, manager_headers, staff_headers,
                                                         fresh_shelf, monkeypatch):
    # consistency_frames=2 (seeded default): a change must persist for two frames
    fake = ScriptedPipeline([
        ({"milka": 3, "lays": 2}, 0),
        ({"milka": 3, "lays": 2}, 0),
        ({"milka": 0, "lays": 2}, 0),   # single-frame dropout: no event yet
        ({"milka": 0, "lays": 2}, 0),   # persisted: possible_removal + sku_not_visible alert
        ({"milka": 0, "lays": 2}, 3),   # mostly unknown: high_unknown_rate alert
    ])
    monkeypatch.setattr(ingest_pipeline, "run_two_stage_pipeline", fake)

    results = []
    for seed in range(5):
        r = _upload(client, manager_headers, fresh_shelf, seed)
        assert r.status_code == 200, r.text
        results.append(r.json())

    # Runtime thresholds from the settings table reach the pipeline
    assert fake.calls[0]["sku_conf"] == pytest.approx(0.60, abs=0.2)
    assert all("annotated_image_path" not in res for res in results)
    assert results[0]["raw_frame_url"].startswith("/media/frames/")

    assert [e for e in results[2]["events"] if e["event_type"] == "possible_removal"] == []
    removal = [e for e in results[3]["events"] if e["event_type"] == "possible_removal"]
    assert len(removal) == 1 and removal[0]["sku_class"] == "milka"
    assert removal[0]["before_count"] == 3 and removal[0]["after_count"] == 0
    assert not any(e["event_type"] == "possible_removal" for e in results[4]["events"])
    assert results[1]["comparison"]["comparable"] is True

    events = client.get(f"/events?shelf_id={fresh_shelf}", headers=manager_headers).json()
    assert all(e["event_type"] != "sale" for e in events)
    rem = [e for e in events if e["event_type"] == "possible_removal"]
    assert rem and rem[0]["evidence"]["snapshot_id"] == results[3]["snapshot_id"]

    alerts = client.get(f"/alerts?shelf_id={fresh_shelf}&status=open", headers=manager_headers).json()
    types = sorted(a["alert_type"] for a in alerts)
    assert types.count("sku_not_visible") == 1
    assert "high_unknown_rate" in types

    # Review queue: unknown detections of the last snapshot
    unknown = client.get(f"/detections?snapshot_id={results[4]['snapshot_id']}&unknown_only=true",
                         headers=manager_headers).json()
    assert len(unknown) == 3 and all(d["is_unknown"] for d in unknown)
    assert unknown[0]["raw_classifier_class"] == "mystery"

    # Media is served only to authenticated users of the store
    frame_url = results[0]["raw_frame_url"]
    assert client.get(frame_url).status_code == 401
    img = client.get(frame_url, headers=manager_headers)
    assert img.status_code == 200 and img.headers["content-type"].startswith("image/")

    # Acknowledge and dismiss
    a1, a2 = alerts[0]["alert_id"], alerts[1]["alert_id"]
    r_ack = client.post(f"/alerts/{a1}/acknowledge", headers=staff_headers)
    assert r_ack.status_code == 200 and r_ack.json()["status"] == "acknowledged"
    r_dis = client.post(f"/alerts/{a2}/dismiss", headers=staff_headers)
    assert r_dis.status_code == 200 and r_dis.json()["status"] == "dismissed"
    still_open = client.get(f"/alerts?shelf_id={fresh_shelf}&status=open", headers=manager_headers).json()
    assert {a["alert_id"] for a in still_open}.isdisjoint({a1, a2})


def test_threshold_change_breaks_comparability(client, manager_headers, admin_headers, fresh_shelf, monkeypatch):
    fake = ScriptedPipeline([({"milka": 3}, 0), ({"milka": 1}, 0), ({"milka": 1}, 0)])
    monkeypatch.setattr(ingest_pipeline, "run_two_stage_pipeline", fake)
    assert _upload(client, manager_headers, fresh_shelf, 10).status_code == 200

    original = client.get("/admin/settings", headers=admin_headers).json()
    original_value = next(s["value"] for s in original if s["key"] == "sku_confidence")
    try:
        assert client.put("/admin/settings/sku_confidence", headers=admin_headers,
                          json={"value": 0.75}).status_code == 200
        r2 = _upload(client, manager_headers, fresh_shelf, 11).json()
        assert fake.calls[1]["sku_conf"] == pytest.approx(0.75)
        assert r2["comparison"]["comparable"] is False
        assert any("sku_confidence" in reason for reason in r2["comparison"]["reasons"])
        assert not any(e["event_type"].startswith("possible_") for e in r2["events"])
    finally:
        client.put("/admin/settings/sku_confidence", headers=admin_headers, json={"value": original_value})


def test_invalid_settings_rejected(client, admin_headers):
    assert client.put("/admin/settings/sku_confidence", headers=admin_headers, json={"value": 1.5}).status_code == 422
    assert client.put("/admin/settings/consistency_frames", headers=admin_headers,
                      json={"value": "two"}).status_code == 422
    assert client.put("/admin/settings/not_a_setting", headers=admin_headers, json={"value": 1}).status_code in (400, 404, 422)


def test_runtime_thresholds_fall_back_on_bad_db_values():
    db = SessionLocal()
    try:
        row = db.query(Setting).filter(Setting.key == "detector_confidence").first()
        original = row.value
        row.value = "garbage"
        db.commit()
        th = ingest_pipeline.get_runtime_thresholds(db)
        assert 0.0 < th.detector_confidence < 1.0
        row.value = original
        db.commit()
    finally:
        db.close()


def test_upload_rejects_non_image_and_low_quality(client, manager_headers, fresh_shelf):
    r = client.post("/frames", headers=manager_headers, data={"shelf_id": str(fresh_shelf)},
                    files={"file": ("x.jpg", b"definitely not a jpeg", "image/jpeg")})
    assert r.status_code == 415

    ok, buf = cv2.imencode(".jpg", np.full((200, 200, 3), 3, np.uint8))  # nearly black
    r = client.post("/frames", headers=manager_headers, data={"shelf_id": str(fresh_shelf)},
                    files={"file": ("dark.jpg", buf.tobytes(), "image/jpeg")})
    assert r.status_code == 422
    assert r.json()["detail"]["frame_id"] is not None


def test_unknown_shelf_is_404_and_viewer_cannot_upload(client, manager_headers, viewer_headers):
    r = client.post("/frames", headers=manager_headers, data={"shelf_id": "99999"},
                    files={"file": ("a.jpg", _noise_jpeg(1), "image/jpeg")})
    assert r.status_code == 404
    r = client.post("/frames", headers=viewer_headers, data={"shelf_id": "1"},
                    files={"file": ("a.jpg", _noise_jpeg(1), "image/jpeg")})
    assert r.status_code == 403


def test_replay_status_step_and_reset(client, manager_headers, monkeypatch):
    fake = ScriptedPipeline([({"milka": 2}, 0)] * 4)
    monkeypatch.setattr(ingest_pipeline, "run_two_stage_pipeline", fake)

    client.post("/replay/reset", headers=manager_headers)
    status = client.get("/replay/status", headers=manager_headers).json()
    assert status["total_frames"] > 0 and status["next_index"] == 0
    assert "not real store footage" in status["note"]

    step = client.post("/replay/step?frames=2", headers=manager_headers)
    assert step.status_code == 200, step.text
    body = step.json()
    assert body["next_index"] >= 2
    assert client.get("/replay/status", headers=manager_headers).json()["next_index"] == body["next_index"]

    assert client.post("/replay/reset", headers=manager_headers).json()["next_index"] == 0
