"""
Test configuration.

The suite runs against an isolated, throw-away SQLite database by default so it never touches
the development PostgreSQL database. Set TEST_DATABASE_URL to run it against another database
(for example a dedicated PostgreSQL test database). Generated images go to a temporary folder.
"""
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="restockradar_tests_")
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_TMP}/test.db".replace("\\", "/")
os.environ["RAW_OUTPUT_DIR"] = os.path.join(_TMP, "data", "raw")
os.environ["ANNOTATED_OUTPUT_DIR"] = os.path.join(_TMP, "data", "annotated")
os.environ["CROPS_OUTPUT_DIR"] = os.path.join(_TMP, "data", "crops")
os.environ["LLM_PROVIDER"] = "mock"
os.environ["SMTP_ENABLED"] = "false"
os.environ["APP_ENV"] = "test"

import pytest
from fastapi.testclient import TestClient

from src.shelfwatcher.db.init_db import init_db

init_db(seed=True)

DEMO_PASSWORDS = {
    "admin@shelfwatcher.local": "admin123",
    "manager@shelfwatcher.local": "manager123",
    "staff@shelfwatcher.local": "staff123",
    "ml@shelfwatcher.local": "mlengineer123",
    "viewer@shelfwatcher.local": "viewer123",
}


@pytest.fixture(scope="session")
def client() -> TestClient:
    from src.shelfwatcher.api.main import app

    return TestClient(app)


def _login(client: TestClient, email: str) -> dict:
    r = client.post("/auth/login", json={"email": email, "password": DEMO_PASSWORDS[email]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin_headers(client) -> dict:
    return _login(client, "admin@shelfwatcher.local")


@pytest.fixture(scope="session")
def manager_headers(client) -> dict:
    return _login(client, "manager@shelfwatcher.local")


@pytest.fixture(scope="session")
def staff_headers(client) -> dict:
    return _login(client, "staff@shelfwatcher.local")


@pytest.fixture(scope="session")
def viewer_headers(client) -> dict:
    return _login(client, "viewer@shelfwatcher.local")


def pytest_sessionfinish(session, exitstatus):
    try:
        from src.shelfwatcher.db.session import engine

        engine.dispose()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
