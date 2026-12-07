from fastapi.testclient import TestClient

from src.shelfwatcher.api.main import app


def test_auth_login_me_and_rbac():
    client = TestClient(app)

    # Unauthenticated /auth/me fails
    r_unauth = client.get("/auth/me")
    assert r_unauth.status_code == 401

    # Login as Manager
    r_login = client.post(
        "/auth/login",
        json={"email": "manager@shelfwatcher.local", "password": "manager123"},
    )
    assert r_login.status_code == 200
    data = r_login.json()
    assert "access_token" in data
    assert data["user"]["role"] == "Manager"

    headers = {"Authorization": f"Bearer {data['access_token']}"}
    r_me = client.get("/auth/me", headers=headers)
    assert r_me.status_code == 200
    assert r_me.json()["email"] == "manager@shelfwatcher.local"

    # Manager cannot create users (Admin only)
    r_forbidden = client.post(
        "/auth/users",
        headers=headers,
        json={"email": "x@local.test", "password": "password123", "role": "Floor Staff"},
    )
    assert r_forbidden.status_code == 403

    # Wrong password fails
    r_bad = client.post(
        "/auth/login",
        json={"email": "manager@shelfwatcher.local", "password": "wrongpassword"},
    )
    assert r_bad.status_code == 401
