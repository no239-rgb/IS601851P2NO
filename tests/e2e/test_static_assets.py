"""
Playwright browser tests for what the pages load besides the app's own HTML.

Every page used to load the Inter font from two outside websites (rsms.me and Google
Fonts), so the app, and every browser test, depended on them, and the favicon the
layout links to did not exist (404). The font is now served by the app itself
(static/fonts/) and the favicon is static/img/favicon.svg.
"""
import uuid
from urllib.parse import urljoin

import pytest
import requests
from playwright.sync_api import expect

PASSWORD = "SecurePass123!"
FONT_PATH = "/static/fonts/InterVariable.woff2"


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


@pytest.fixture
def user_with_calc(base_url):
    """A registered user with one calculation, for the logged-in pages."""
    name = "assets_" + uuid.uuid4().hex[:10]
    response = requests.post(f"{base_url}/auth/register", json={
        "username": name, "email": f"{name}@example.com",
        "first_name": "Test", "last_name": "User",
        "password": PASSWORD, "confirm_password": PASSWORD,
    })
    assert response.status_code == 201, response.text
    login = requests.post(f"{base_url}/auth/login", json={"username": name, "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    calc = requests.post(f"{base_url}/calculations", headers=headers,
                         json={"type": "addition", "inputs": [1, 2]})
    assert calc.status_code == 201, calc.text
    return {"username": name, "calc_id": calc.json()["id"]}


def visit_every_page(page, base_url, user):
    """Open each page (logging in through the login page on the way) and yield its name."""
    for path in ["/", "/register", "/login"]:
        page.goto(base_url + path)
        yield path
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)
    expect(page.locator("#loadingRow")).to_have_count(0)
    yield "/dashboard"
    for path in [f"/dashboard/view/{user['calc_id']}", f"/dashboard/edit/{user['calc_id']}"]:
        page.goto(base_url + path)
        yield path


@pytest.mark.e2e
def test_pages_load_nothing_from_other_websites(page, base_url, user_with_calc):
    requested = []
    page.on("request", lambda r: requested.append(r.url))
    failed = []
    page.on("response", lambda r: failed.append((r.status, r.url)) if r.status >= 400 else None)

    visited = list(visit_every_page(page, base_url, user_with_calc))

    assert len(visited) == 6
    outside = sorted({url for url in requested if not url.startswith(base_url + "/")})
    assert outside == [], f"requests to other websites: {outside}"
    assert failed == [], f"failed requests: {failed}"


@pytest.mark.e2e
def test_every_page_uses_the_apps_own_inter_font(page, base_url, user_with_calc):
    # Every font the browser fetches, from any website
    font_requests = set()
    page.on("request", lambda r: font_requests.add(r.url) if r.resource_type == "font" else None)

    for path in visit_every_page(page, base_url, user_with_calc):
        # Wait for the fonts the page's text needs, then check which file supplied Inter
        page.evaluate("document.fonts.ready")
        inter_loaded = page.evaluate("""async () => {
            await document.fonts.load('16px Inter');
            return [...document.fonts].some(f => f.family.replace(/["']/g, '') === 'Inter'
                                              && f.status === 'loaded');
        }""")
        # Font files this page used (the browser lists files from the app's own site here)
        font_files = page.evaluate("""performance.getEntriesByType('resource')
            .map(e => e.name).filter(n => n.includes('.woff'))""")
        assert inter_loaded, f"{path}: Inter is not loaded"
        outside = sorted(u for u in font_requests if not u.startswith(base_url + "/"))
        assert outside == [], f"{path}: fonts fetched from other websites: {outside}"
        assert font_files == [base_url + FONT_PATH], f"{path}: font files {font_files}"

    assert font_requests == {base_url + FONT_PATH}, f"fonts fetched: {sorted(font_requests)}"


@pytest.mark.e2e
def test_font_and_favicon_are_served(page, base_url):
    page.goto(f"{base_url}/")
    favicon = page.locator("link[rel=icon]").get_attribute("href")

    icon = requests.get(urljoin(base_url + "/", favicon))
    assert icon.status_code == 200, favicon
    assert icon.headers["content-type"].startswith("image/svg+xml")

    font = requests.get(base_url + FONT_PATH)
    assert font.status_code == 200
    assert font.content[:4] == b"wOF2"  # a WOFF2 font file
