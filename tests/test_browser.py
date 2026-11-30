import os
import re
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

LIVE_URL = os.getenv("TEST_LIVE_URL")
MAILPIT_URL = os.getenv("TEST_MAILPIT_URL", "http://localhost:8025")


def check_fullscreen(page, *, native):
    expand = page.get_by_role("button", name="Развернуть игру")
    collapse = page.get_by_role("button", name="Свернуть игру")
    expand.click()
    expect(collapse).to_be_visible()
    assert page.evaluate("document.fullscreenElement?.id === 'game-stage'") == native
    size = page.locator("#game-frame").bounding_box()
    viewport = page.evaluate("({width: innerWidth, height: innerHeight})")
    assert abs(size["width"] - viewport["width"]) <= 1
    assert abs(size["height"] - viewport["height"]) <= 1
    collapse.click()
    expect(collapse).to_be_hidden()
    expect(expand).to_be_focused()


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
        page.goto(f"{LIVE_URL}/play/hogwarts")
        expect(page).to_have_url(f"{LIVE_URL}/")
        page.goto(f"{LIVE_URL}/?next=/play/hogwarts")
        expect(page.locator(".auth-art .developer-link")).to_have_attribute("href", "https://t.me/VioWaivi")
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
        expect(page.get_by_role("link", name="Играть", exact=True)).to_have_count(2)
        expect(page.locator("#game-frame")).to_have_count(0)

        for slug, title, canvas, loader, retry_label in (
            ("snowzippy", "SnowZippy", "#game", "SnowZippy", "Повторить загрузку"),
            ("hogwarts", "Ворота Хогвартса", "#unity-canvas", "Web-fast", "Повторить"),
        ):
            page.route(f"**/Build/{loader}.loader.js", lambda route: route.abort(), times=1)
            card = page.locator(".game-card").filter(has=page.get_by_role("heading", name=title))
            card.get_by_role("link", name="Играть").click()
            expect(page.get_by_role("heading", name=title)).to_be_visible()
            frame = page.frame_locator("#game-frame")
            retry = frame.get_by_role("button", name=retry_label)
            expect(retry).to_be_visible()
            retry.click()
            expect(frame.locator(canvas)).to_be_visible()
            expect(frame.locator("#loading")).to_be_hidden(timeout=150000)
            expect(frame.locator("#game-error")).to_be_hidden()
            assert page.evaluate("crossOriginIsolated")
            game_frame = page.frame(url=re.compile(f"/games/{slug}/$"))
            assert game_frame.evaluate("crossOriginIsolated")
            time_origin = game_frame.evaluate("performance.timeOrigin")
            check_fullscreen(page, native=True)
            assert game_frame.evaluate("performance.timeOrigin") == time_origin
            if slug == "snowzippy":
                page.context.clear_cookies(name="arcade_access")
                with page.expect_response(lambda response: (
                    response.url == f"{LIVE_URL}/games/snowzippy/Build/SnowZippy.loader.js"
                    and response.status == 401
                )):
                    assert game_frame.evaluate("fetch('Build/SnowZippy.loader.js').then(response => response.status)") == 200
                assert any(cookie["name"] == "arcade_access" for cookie in page.context.cookies())
                mobile = browser.new_context(is_mobile=True, has_touch=True, viewport={"width": 390, "height": 844})
                mobile.add_cookies(page.context.cookies())
                mobile.add_init_script("Object.defineProperty(Document.prototype, 'fullscreenEnabled', {get: () => false});")
                phone = mobile.new_page()
                phone.goto(f"{LIVE_URL}/play/snowzippy")
                expect(phone.locator("#expand-game .expand-label")).to_be_hidden()
                check_fullscreen(phone, native=False)
                phone.set_viewport_size({"width": 844, "height": 390})
                check_fullscreen(phone, native=False)
                mobile.close()
            page.get_by_role("link", name="Все игры").click()
            expect(page.get_by_role("heading", name="Игры")).to_be_visible()
        page.get_by_role("button", name="Выйти").click()
        expect(page.get_by_role("button", name="Получить код")).to_be_visible()
        assert page.request.head(f"{LIVE_URL}/games/hogwarts/Build/Web-fast.wasm.unityweb").status == 401
        assert not errors, errors
        browser.close()
