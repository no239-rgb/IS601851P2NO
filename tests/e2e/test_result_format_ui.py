"""
Playwright tests for how results are shown (owner request, 2026-12-16): every page shows
a result the way the Reports page does (static/js/script.js formatNumber): thousands
separators (1,200,000), up to 6 decimals, a short exponent form for huge or tiny values,
and the exact value in a tooltip. Each check waits for a visible result; no timers.
"""
import uuid

import pytest
import requests
from playwright.sync_api import expect

PASSWORD = "SecurePass123!"


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


def new_user(base_url: str) -> dict:
    name = "fmt_" + uuid.uuid4().hex[:10]
    user = {"username": name, "email": f"{name}@example.com", "first_name": "For",
            "last_name": "Mat", "password": PASSWORD, "confirm_password": PASSWORD}
    assert requests.post(f"{base_url}/auth/register", json=user).status_code == 201
    login = requests.post(f"{base_url}/auth/login", json={"username": name, "password": PASSWORD})
    user["headers"] = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return user


def create_calc(base_url: str, user: dict, calc_type: str, inputs: list) -> dict:
    response = requests.post(f"{base_url}/calculations", headers=user["headers"],
                             json={"type": calc_type, "inputs": inputs})
    assert response.status_code == 201, response.text
    return response.json()


def login_in_browser(page, base_url: str, user: dict) -> None:
    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)
    expect(page.locator("#loadingRow")).to_have_count(0)


def result_cell(page, calc_id: str):
    return page.locator(f'#calculationsTable tr[data-id="{calc_id}"] td').nth(2)


@pytest.mark.e2e
@pytest.mark.parametrize("calc_type, inputs, shown, exact", [
    ("multiplication", [40, 30, 20, 50], "1,200,000", "1200000"),   # the owner's example
    ("division", [1, 3], "0.333333", "0.3333333333333333"),
    ("multiplication", [1.7e308, 1], "1.7e+308", "1.7e+308"),
    ("division", [1, 80000], "1.25e-5", "0.0000125"),
    ("subtraction", [5, 1005], "-1,000", "-1000"),
], ids=["thousands", "decimals", "huge", "tiny", "negative"])
def test_dashboard_formats_results(page, base_url, calc_type, inputs, shown, exact):
    user = new_user(base_url)
    calc = create_calc(base_url, user, calc_type, inputs)
    login_in_browser(page, base_url, user)
    cell = result_cell(page, calc["id"])
    expect(cell).to_have_text(shown)
    # The exact value is in the tooltip (JavaScript's own text for the number)
    assert cell.get_attribute("title") == page.evaluate(f"String({exact})")


@pytest.mark.e2e
def test_new_calculation_message_is_formatted(page, base_url):
    login_in_browser(page, base_url, new_user(base_url))
    page.select_option("#calcType", "multiplication")
    page.fill("#calcInputs", "40, 30, 20, 50")
    page.click("#calculationForm button[type=submit]")
    expect(page.locator("#successMessage")).to_have_text("Calculation complete: 1,200,000")


@pytest.mark.e2e
def test_view_page_formats_the_result(page, base_url):
    user = new_user(base_url)
    calc = create_calc(base_url, user, "multiplication", [40, 30, 20, 50])
    login_in_browser(page, base_url, user)
    page.goto(f"{base_url}/dashboard/view/{calc['id']}")
    expect(page.locator("#resultValue")).to_have_text("1,200,000")
    assert page.locator("#resultValue").get_attribute("title") == "1200000"
    expect(page.locator("#calculationVisual")).to_contain_text("1,200,000")


@pytest.mark.e2e
def test_edit_preview_formats_the_result(page, base_url):
    user = new_user(base_url)
    calc = create_calc(base_url, user, "multiplication", [2, 3])
    login_in_browser(page, base_url, user)
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#calcInputs")).to_have_value("2, 3")   # inputs stay as typed
    page.fill("#calcInputs", "1000, 1000")
    expect(page.locator("#previewResult")).to_contain_text("1,000,000")
    page.fill("#calcInputs", "1, 80000")
    expect(page.locator("#previewResult")).to_contain_text("80,000")
