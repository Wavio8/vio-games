from contextlib import contextmanager

import pytest
from psycopg import OperationalError

from app.main import app

ASSETS = {
    "snowzippy": "Build/SnowZippy.wasm.unityweb",
    "hogwarts": "Build/Web-fast.wasm.unityweb",
}


@pytest.mark.parametrize("slug", ASSETS)
def test_games_and_assets_require_login(client, slug):
    redirect = client.get(f"/play/{slug}", follow_redirects=False)
    assert redirect.status_code == 303
    assert redirect.headers["location"] == "/"
    for path in (f"/games/{slug}/", f"/games/{slug}/{ASSETS[slug]}", "/api/games"):
        assert client.get(path).status_code == 401
    assert client.head(f"/games/{slug}/{ASSETS[slug]}").status_code == 401


def test_catalog_and_csp(client, flow):
    assert "'unsafe-inline'" not in client.get("/").headers["content-security-policy"]
    flow.login()
    catalog = client.get("/api/games").json()
    assert [game["id"] for game in catalog] == list(ASSETS)
    for game in catalog:
        assert game["available"] and game["description"]
        assert client.get(game["image"]).headers["content-type"] == "image/webp"
        assert client.get(game["play_url"]).status_code == 200
        response = client.get(game["frame_url"])
        assert response.status_code == 200
        assert "'wasm-unsafe-eval'" in response.headers["content-security-policy"]
        assert response.headers["cross-origin-embedder-policy"] == "require-corp"


@pytest.mark.parametrize("slug", ASSETS)
def test_unity_content_headers(client, flow, slug):
    flow.login()
    response = client.head(f"/games/{slug}/{ASSETS[slug]}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "content-encoding" not in response.headers
    assert response.headers["cache-control"] == "private, no-store"
    loader = "SnowZippy.loader.js" if slug == "snowzippy" else "Web-fast.loader.js"
    assert client.head(f"/games/{slug}/Build/{loader}").headers["content-type"] == "application/javascript"


def test_game_file_path_is_confined(client, flow):
    flow.login()
    assert client.get("/games/snowzippy/%2e%2e/%2e%2e/app/schema.sql").status_code == 404
    assert client.get("/games/snowzippy/%2e%2e/hogwarts/index.html").status_code == 404
    assert client.get("/ui/games/snowzippy/index.html").status_code == 404


@pytest.mark.parametrize("route", ["request-code", "verify-code", "refresh", "logout"])
def test_reject_cross_origin_post(client, route):
    assert client.post(
        f"/api/auth/{route}", headers={"Origin": "https://another.example"},
        json={"email": "player@example.com", "code": "123456"},
    ).status_code == 403


def test_health_database_failure_returns_503(client, monkeypatch):
    assert client.get("/healthz").status_code == 200

    @contextmanager
    def unavailable(*args, **kwargs):
        raise OperationalError("database unavailable")
        yield

    monkeypatch.setattr(app.state.pool, "connection", unavailable)
    assert client.get("/healthz").status_code == 503
