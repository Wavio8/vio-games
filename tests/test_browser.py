import os
import re
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

LIVE_URL = os.getenv("TEST_LIVE_URL")
MAILPIT_URL = os.getenv("TEST_MAILPIT_URL", "http://localhost:8025")


@pytest.mark.skipif(not LIVE_URL, reason="Set TEST_LIVE_URL to run the live browser test.")
def test_login_games_retry_and_logout():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.getenv("TEST_CHROME_PATH"),
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: (errors.append(dialog.message), dialog.dismiss()))
        page.goto(LIVE_URL)
        email = f"playwright-{uuid4().hex[:9]}@example.com"
        page.get_by_role("textbox", name="Электронная почта").fill(email)
        page.get_by_role("button", name="Получить код").click()
        expect(page.get_by_role("heading", name="Введите код")).to_be_visible()
        messages = httpx.get(f"{MAILPIT_URL}/api/v1/search", params={"query": f"to:{email}"}).raise_for_status().json()
        message_id = messages["messages"][0]["ID"]
        message = httpx.get(f"{MAILPIT_URL}/api/v1/message/{message_id}").raise_for_status().json()
        code = re.search(r"[0-9]{6}", message["Text"])[0]
        page.get_by_role("textbox", name="Шестизначный код").fill(code)
        page.get_by_role("button", name="Войти", exact=True).click()
        expect(page.get_by_role("heading", name="Игры")).to_be_visible()

        for slug, title, canvas in (
            ("snowzippy", "SnowZippy", "#game"),
            ("hogwarts", "Ворота Хогвартса", "#unity-canvas"),
        ):
            if slug == "snowzippy":
                page.route("**/Build/SnowZippy.loader.js", lambda route: route.abort(), times=1)
            card = page.locator(".game-card").filter(has=page.get_by_role("heading", name=title))
            card.get_by_role("link", name="Играть").click()
            expect(page.get_by_role("heading", name=title)).to_be_visible()
            frame = page.frame_locator("#game-frame")
            if slug == "snowzippy":
                retry = frame.get_by_role("button", name="Повторить загрузку")
                expect(retry).to_be_visible()
                retry.click()
            expect(frame.locator(canvas)).to_be_visible()
            expect(frame.locator("#loading")).to_be_hidden(timeout=150000)
            expect(frame.locator("#game-error")).to_be_hidden()
            assert page.evaluate("crossOriginIsolated")
            game_frame = page.frame(url=re.compile(f"/games/{slug}/$"))
            assert game_frame.evaluate("crossOriginIsolated")
            if slug == "snowzippy":
                page.context.clear_cookies(name="arcade_access")
                with page.expect_response(lambda response: (
                    response.url == f"{LIVE_URL}/games/snowzippy/Build/SnowZippy.loader.js"
                    and response.status == 401
                )):
                    assert game_frame.evaluate("fetch('Build/SnowZippy.loader.js').then(response => response.status)") == 200
                assert any(cookie["name"] == "arcade_access" for cookie in page.context.cookies())
            page.get_by_role("link", name="Все игры").click()
            expect(page.get_by_role("heading", name="Игры")).to_be_visible()
        page.get_by_role("button", name="Выйти").click()
        expect(page.get_by_role("button", name="Получить код")).to_be_visible()
        assert page.request.head(f"{LIVE_URL}/games/hogwarts/Build/Web.wasm.unityweb").status == 401
        assert not errors, errors
        browser.close()
