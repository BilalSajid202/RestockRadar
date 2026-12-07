from fastapi.testclient import TestClient

from src.shelfwatcher.ai.sql_validator import validate_sql
from src.shelfwatcher.api.main import app


def _manager_headers(client: TestClient) -> dict:
    r = client.post(
        "/auth/login",
        json={"email": "manager@shelfwatcher.local", "password": "manager123"},
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_sql_validator_allows_safe_select_and_enforces_limit():
    res = validate_sql(
        "SELECT s.shelf_id, s.name FROM shelves s JOIN cameras c ON s.camera_id = c.camera_id "
        "WHERE c.store_id = :store_id",
        max_rows=25,
    )
    assert res.valid is True, res.reason
    assert res.sanitized_sql is not None
    assert "LIMIT 25" in res.sanitized_sql


def test_sql_validator_blocks_star_unscoped_and_sensitive_columns():
    star = validate_sql("SELECT * FROM cameras c WHERE c.store_id = :store_id")
    assert star.valid is False and "SELECT *" in star.reason
    unscoped = validate_sql("SELECT shelf_id, name FROM shelves")
    assert unscoped.valid is False and "store_id" in unscoped.reason
    path_leak = validate_sql(
        "SELECT f.path FROM frames f JOIN cameras c ON f.camera_id = c.camera_id WHERE c.store_id = :store_id"
    )
    assert path_leak.valid is False
    counted = validate_sql(
        "SELECT COUNT(*) FROM frames f JOIN cameras c ON f.camera_id = c.camera_id WHERE c.store_id = :store_id"
    )
    assert counted.valid is True, counted.reason
    neutral = validate_sql("SELECT sku_id, class_name FROM skus")
    assert neutral.valid is True, neutral.reason


def test_sql_validator_rejects_write_and_unauthorized_tables():
    for bad_sql in [
        "DELETE FROM shelf_snapshots",
        "DROP TABLE shelves",
        "UPDATE tickets SET status = 'closed'",
        "INSERT INTO tickets(store_id, shelf_id, issue_type, description) VALUES (1,1,'x','y')",
        "SELECT * FROM users",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT 1; DROP TABLE shelves",
        "SELECT pg_sleep(10)",
    ]:
        res = validate_sql(bad_sql)
        assert res.valid is False, f"Expected rejection for: {bad_sql}"


def test_chatbot_english_and_urdu_with_history():
    client = TestClient(app)
    headers = _manager_headers(client)

    r_en = client.post(
        "/ai/chat",
        headers=headers,
        json={"message": "Which products were frequently classified as UNKNOWN?"},
    )
    assert r_en.status_code == 200
    data_en = r_en.json()
    assert data_en["language"] == "en"
    assert "observed_facts" in data_en
    assert "ai_interpretation" in data_en
    session_id = data_en["session_id"]

    r_ur = client.post(
        "/ai/chat",
        headers=headers,
        json={
            "session_id": session_id,
            "message": "آج کن شیلفز کا معائنہ کرنے کی ضرورت ہے؟",
        },
    )
    assert r_ur.status_code == 200
    data_ur = r_ur.json()
    assert data_ur["language"] == "ur"
    assert data_ur["session_id"] == session_id

    r_hist = client.get(f"/ai/sessions/{session_id}/messages", headers=headers)
    assert r_hist.status_code == 200
    assert len(r_hist.json()) == 4


def test_operational_summary_daily_weekly_en_ur():
    client = TestClient(app)
    headers = _manager_headers(client)

    r_daily = client.post(
        "/ai/summary",
        headers=headers,
        json={"period": "daily", "language": "en"},
    )
    assert r_daily.status_code == 200
    metrics = r_daily.json()["metrics"]
    for key in [
        "total_frames_processed",
        "total_product_detections",
        "total_classified_products",
        "unknown_detections",
        "zones_with_zero_visible_products",
        "possible_additions",
        "possible_removals",
        "open_inspection_tickets",
        "outstanding_approvals",
        "camera_or_inference_failures",
    ]:
        assert key in metrics

    r_weekly_ur = client.post(
        "/ai/summary",
        headers=headers,
        json={"period": "weekly", "language": "ur"},
    )
    assert r_weekly_ur.status_code == 200
    assert r_weekly_ur.json()["language"] == "ur"
    assert "آپریشنل خلاصہ" in r_weekly_ur.json()["summary_text"]
