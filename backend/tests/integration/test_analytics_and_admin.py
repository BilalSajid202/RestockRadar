from fastapi.testclient import TestClient

from src.shelfwatcher.api.main import app


def _get_token(client: TestClient, email: str, password: str) -> str:
    res = client.post("/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return res.json()["access_token"]


def test_analytics_and_admin_endpoints():
    client = TestClient(app)
    mgr_token = _get_token(client, "manager@shelfwatcher.local", "manager123")
    mgr_headers = {"Authorization": f"Bearer {mgr_token}"}

    r_overview = client.get("/analytics/overview", headers=mgr_headers)
    assert r_overview.status_code == 200
    body = r_overview.json()
    assert "monitored_shelves" in body
    assert "open_tickets" in body
    assert "pending_approvals" in body

    r_hist = client.get("/analytics/history?shelf_id=1", headers=mgr_headers)
    assert r_hist.status_code == 200
    assert isinstance(r_hist.json(), list)

    r_events = client.get("/analytics/events?shelf_id=1", headers=mgr_headers)
    assert r_events.status_code == 200
    assert "events" in r_events.json()

    r_cmp = client.get("/analytics/compare?shelf_id=1", headers=mgr_headers)
    assert r_cmp.status_code == 200
    assert "comparable" in r_cmp.json()

    # Manager can list sources and suppliers, but cannot update settings (Admin only)
    assert client.get("/admin/sources", headers=mgr_headers).status_code == 200
    assert client.get("/admin/suppliers", headers=mgr_headers).status_code == 200
    assert (
        client.put(
            "/admin/settings/sku_confidence",
            headers=mgr_headers,
            json={"value": 0.65, "scope": "vision"},
        ).status_code
        == 403
    )

    # Admin can update settings and inspect audit logs
    adm_token = _get_token(client, "admin@shelfwatcher.local", "admin123")
    adm_headers = {"Authorization": f"Bearer {adm_token}"}
    r_set = client.put(
        "/admin/settings/sku_confidence",
        headers=adm_headers,
        json={"value": 0.60, "scope": "vision"},
    )
    assert r_set.status_code == 200
    assert client.get("/admin/audit-logs", headers=adm_headers).status_code == 200
