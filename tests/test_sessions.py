from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from app.settings import get_settings

ASSET = "/games/snowzippy/Build/SnowZippy.wasm.unityweb"


def expire(column):
    assert column in {"access_expires_at", "previous_access_expires_at"}
    with app.state.pool.connection() as conn:
        conn.execute(f"UPDATE arcade_sessions SET {column} = now() - interval '1 second'")


def isolated_request(client, method, path, cookie):
    isolated = TestClient(app, base_url=str(client.base_url))
    try:
        return isolated.request(method, path, headers={"Origin": client.headers["origin"], "Cookie": cookie})
    finally:
        isolated.close()


def test_cookie_attributes(client, flow, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_env", "production")
    cookies = flow.login().headers.get_list("set-cookie")
    assert len(cookies) == 2
    assert all(all(flag in cookie for flag in ["HttpOnly", "Secure", "SameSite=strict"]) for cookie in cookies)
    assert "Path=/" in cookies[0] and "Path=/api/auth" in cookies[1]


def test_expired_access_can_only_be_refreshed(client, flow):
    flow.login()
    expire("access_expires_at")
    assert client.head(ASSET).status_code == 401
    assert client.post("/api/auth/refresh").status_code == 200
    assert client.head(ASSET).status_code == 200


def test_parallel_refresh_keeps_game_downloads_working(client, flow):
    flow.login()
    previous = f"arcade_access={client.cookies['arcade_access']}"
    refresh = f"arcade_refresh={client.cookies['arcade_refresh']}"
    with ThreadPoolExecutor(3) as executor:
        rotations = [
            executor.submit(isolated_request, client, "POST", "/api/auth/refresh", refresh)
            for _ in range(2)
        ]
        download = executor.submit(isolated_request, client, "HEAD", ASSET, previous)
        assert sorted(task.result().status_code for task in rotations) == [200, 401]
        assert download.result().status_code == 200
    assert isolated_request(client, "HEAD", ASSET, previous).status_code == 200
    assert isolated_request(client, "GET", "/api/games", previous).status_code == 401
    expire("previous_access_expires_at")
    assert isolated_request(client, "HEAD", ASSET, previous).status_code == 401


def test_logout_revokes_current_and_previous_credentials(client, flow):
    flow.login()
    previous = f"arcade_access={client.cookies['arcade_access']}"
    assert client.post("/api/auth/refresh").status_code == 200
    access = f"arcade_access={client.cookies['arcade_access']}"
    refresh = f"arcade_refresh={client.cookies['arcade_refresh']}"
    assert client.post("/api/auth/logout").status_code == 204
    assert not client.cookies
    for cookie in (access, previous):
        assert isolated_request(client, "HEAD", ASSET, cookie).status_code == 401
    assert isolated_request(client, "POST", "/api/auth/refresh", refresh).status_code == 401
