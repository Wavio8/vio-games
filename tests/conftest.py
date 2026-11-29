import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from app import auth
from app.main import app
from app.settings import get_settings

ORIGIN = "http://localhost:8000"


@pytest.fixture(scope="session")
def live_app():
    settings = get_settings()
    target = conninfo_to_dict(settings.database_url.get_secret_value())
    if settings.production or target.get("dbname") != "arcade_test":
        pytest.fail("Use the isolated arcade_test database from Docker Compose.")
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        yield client


@pytest.fixture
def client(live_app):
    live_app.cookies.clear()
    with app.state.pool.connection() as conn:
        conn.execute("TRUNCATE arcade_users, arcade_sessions, arcade_email_codes, arcade_rate_limits")
    return live_app


@pytest.fixture
def inbox(monkeypatch):
    messages = []
    monkeypatch.setattr(auth, "send_code", lambda settings, address, code: messages.append((address, code)))
    return messages


@pytest.fixture
def email():
    return "player@example.com"


@pytest.fixture
def flow(client, inbox, email):
    def request(address=email):
        response = client.post("/api/auth/request-code", json={"email": address})
        assert response.status_code == 202, response.text
        code = inbox[-1][1]
        assert re.fullmatch(r"[0-9]{6}", code)
        return code

    def verify(code, address=email):
        return client.post("/api/auth/verify-code", json={"email": address, "code": code})

    def login():
        response = verify(request())
        assert response.status_code == 200, response.text
        return response

    return SimpleNamespace(request=request, verify=verify, login=login)
