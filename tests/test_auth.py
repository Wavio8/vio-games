from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import auth, database
from app.main import app
from app.settings import get_settings


def execute(query):
    with app.state.pool.connection() as conn:
        cursor = conn.execute(query)
        return cursor.fetchone() if cursor.description else None


def test_email_code_and_account_creation(client, flow, inbox, email):
    flow.request(email.upper())
    assert inbox[0][0] == email
    assert execute("SELECT count(*) AS n FROM arcade_users")["n"] == 0
    assert flow.verify(inbox[0][1]).json()["email"] == email
    assert execute("SELECT count(*) AS n FROM arcade_users")["n"] == 1
    execute("UPDATE arcade_email_codes SET requested_at = now() - interval '2 minutes'")
    flow.login()
    assert execute("SELECT count(*) AS n FROM arcade_users")["n"] == 1


def test_invalid_email(client, inbox):
    assert client.post("/api/auth/request-code", json={"email": "invalid"}).status_code == 422
    assert not inbox


def test_expired_code(flow):
    code = flow.request()
    execute("UPDATE arcade_email_codes SET expires_at = now() - interval '1 second'")
    assert flow.verify(code).status_code == 400


def test_one_time_code(flow):
    code = flow.request()
    assert flow.verify(code).status_code == 200
    assert flow.verify(code).status_code == 400


def test_wrong_code_attempts(flow):
    code = flow.request()
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for attempts in range(4, -1, -1):
        assert flow.verify(wrong).status_code == 400
        assert execute("SELECT attempts_left FROM arcade_email_codes")["attempts_left"] == attempts
    assert flow.verify(code).status_code == 400


def test_resend_invalidates_previous_code(client, flow, email, monkeypatch):
    numbers = iter((123456, 0, 654321))
    monkeypatch.setattr(auth.secrets, "randbelow", lambda _: next(numbers))
    code = flow.request()
    limited = client.post("/api/auth/request-code", json={"email": email})
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    execute("UPDATE arcade_email_codes SET requested_at = now() - interval '2 minutes'")
    newer = flow.request()
    assert flow.verify(code).status_code == 400
    assert flow.verify(newer).status_code == 200


@pytest.mark.parametrize(("scope", "override"), [("email", "mail_per_email_hour"), ("ip", "mail_per_ip_hour"), ("global", "mail_per_day")])
def test_mail_rate_quotas(client, flow, email, monkeypatch, scope, override):
    monkeypatch.setattr(get_settings(), override, 1)
    flow.request()
    execute("UPDATE arcade_email_codes SET requested_at = now() - interval '2 minutes'")
    address = email if scope == "email" else "another@example.com"
    assert client.post("/api/auth/request-code", json={"email": address}).status_code == 429


def test_simultaneous_verification(flow, email, client):
    code = flow.request()

    # The running app owns the pool. Clients in worker threads issue requests without starting a second lifespan.
    def isolated_verify(_):
        isolated = TestClient(app, base_url=str(client.base_url), headers={"Origin": client.headers["origin"]})
        try:
            return isolated.post("/api/auth/verify-code", json={"email": email, "code": code}).status_code
        finally:
            isolated.close()

    with ThreadPoolExecutor(2) as executor:
        assert sorted(executor.map(isolated_verify, range(2))) == [200, 400]


def test_mail_failure_invalidates_code(client, inbox, monkeypatch, email):
    def fail(settings, address, code):
        inbox.append((address, code))
        raise auth.MailDeliveryError("simulated")

    monkeypatch.setattr(auth, "send_code", fail)
    response = client.post("/api/auth/request-code", json={"email": email})
    assert response.status_code == 503
    code = inbox[0][1]
    assert code not in response.text
    assert client.post("/api/auth/verify-code", json={"email": email, "code": code}).status_code == 400


def test_cleanup(client, flow):
    flow.login()
    execute("UPDATE arcade_email_codes SET requested_at = now() - interval '3 days'")
    execute("UPDATE arcade_rate_limits SET window_start = now() - interval '3 days'")
    execute("UPDATE arcade_sessions SET refresh_expires_at = now() - interval '1 second'")
    database.purge_expired(app.state.pool)
    assert execute("SELECT count(*) AS n FROM arcade_sessions")["n"] == 0
    assert execute("SELECT count(*) AS n FROM arcade_email_codes")["n"] == 0
    assert execute("SELECT count(*) AS n FROM arcade_rate_limits")["n"] == 0
    assert execute("SELECT count(*) AS n FROM arcade_users")["n"] == 1
