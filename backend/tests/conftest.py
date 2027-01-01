"""
Shared pytest fixtures. Sets required env vars BEFORE anything imports
app.config (Settings() is built at import time), so it must run first -
that's why this is conftest.py and not inside a test module.
"""
import os

os.environ.setdefault("API_KEY", "test-api-key")
os.environ.setdefault("DEBUG", "True")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_flood_predictions.db")

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def api_key() -> str:
    return os.environ["API_KEY"]


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth_headers(api_key):
    return {"X-API-Key": api_key}
