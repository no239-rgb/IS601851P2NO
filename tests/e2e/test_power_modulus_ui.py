"""
Playwright tests for the Phase 8 operation types (power, modulus) in the pages:
Add on the dashboard (positive, and refusals checked in the browser with nothing sent),
the server's message for a result too large, the View page's operator, the Edit
preview, and the Reports table. Each check waits for a visible result; no timers.
"""
import uuid

import pytest
import requests
from playwright.sync_api import expect

PASSWORD = "SecurePass123!"


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


@pytest.fixture
def user(base_url) -> dict:
    name = "pm_" + uuid.uuid4().hex[:10]
    details = {"username": name, "email": f"{name}@example.com", "first_name": "Po",
               "last_name": "Mod", "password": PASSWORD, "confirm_password": PASSWORD}
    assert requests.post(f"{base_url}/auth/register", json=details).status_code == 201
    login = requests.post(f"{base_url}/auth/login", json={"username": name, "password": PASSWORD})
    details["headers"] = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return details


@pytest.fixture
def logged_in(page, base_url, user):
    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)
    expect(page.locator("#loadingRow")).to_have_count(0)
    return page


def saved(base_url, user) -> list:
    return requests.get(f"{base_url}/calculations", headers=user["headers"]).json()


def submit(page, calc_type: str, inputs: str) -> None:
    page.select_option("#calcType", calc_type)
    page.fill("#calcInputs", inputs)
    page.click("#calculationForm button[type=submit]")


@pytest.mark.e2e
def test_dashboard_offers_the_new_types(logged_in):
    options = logged_in.locator("#calcType option").evaluate_all("els => els.map(e => e.value)")
    assert options == ["addition", "subtraction", "multiplication", "division", "power", "modulus"]


@pytest.mark.e2e
@pytest.mark.parametrize("calc_type, inputs, shown, label", [
    ("power", "2, 10", "1,024", "power"),
    ("modulus", "17, 5", "2", "modulus"),
    ("modulus", "-7, 3", "-1", "modulus"),
])
def test_add_new_types(logged_in, base_url, user, calc_type, inputs, shown, label):
    submit(logged_in, calc_type, inputs)
    expect(logged_in.locator("#successMessage")).to_have_text(f"Calculation complete: {shown}")
    calc = saved(base_url, user)[0]
    row = logged_in.locator(f'#calculationsTable tr[data-id="{calc["id"]}"]')
    expect(row).to_contain_text(label, ignore_case=True)
    expect(row.locator("td").nth(2)).to_have_text(shown)


@pytest.mark.e2e
@pytest.mark.parametrize("calc_type, inputs, message", [
    ("modulus", "10, 0", "Division by zero is not allowed."),
    ("power", "0, -1", "Zero cannot be raised to a negative power."),
    ("power", "-8, 0.5", "A negative number cannot be raised to a fractional power."),
    ("power", "-2, 3, 0.5", "A negative number cannot be raised to a fractional power."),
], ids=["modulus-zero", "zero-negative", "negative-fraction", "running-result"])
def test_refused_in_the_browser_and_nothing_sent(logged_in, base_url, user, calc_type, inputs, message):
    posts = []
    logged_in.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
    submit(logged_in, calc_type, inputs)
    expect(logged_in.locator("#errorMessage")).to_have_text(message)
    logged_in.evaluate("() => true")   # the click's handlers have run
    assert posts == []
    assert saved(base_url, user) == []


@pytest.mark.e2e
def test_too_large_power_shows_the_servers_message(logged_in, base_url, user):
    with logged_in.expect_response("**/calculations") as reply:
        submit(logged_in, "power", "10, 400")
    assert reply.value.status == 400
    expect(logged_in.locator("#errorMessage")).to_have_text("The result is too large to calculate.")
    assert saved(base_url, user) == []


@pytest.mark.e2e
def test_view_page_shows_the_operators(logged_in, base_url, user):
    for calc_type, inputs, operator, shown in [("power", [2, 3, 2], "^", "64"),
                                               ("modulus", [100, 7, 3], "mod", "2")]:
        calc = requests.post(f"{base_url}/calculations", headers=user["headers"],
                             json={"type": calc_type, "inputs": inputs}).json()
        logged_in.goto(f"{base_url}/dashboard/view/{calc['id']}")
        expect(logged_in.locator("#resultValue")).to_have_text(shown)
        visual = logged_in.locator("#calculationVisual")
        expect(visual).to_contain_text(operator)
        assert "?" not in visual.inner_text()   # an unknown type would show "?"


@pytest.mark.e2e
def test_edit_preview_for_the_new_types(logged_in, base_url, user):
    calc = requests.post(f"{base_url}/calculations", headers=user["headers"],
                         json={"type": "power", "inputs": [2, 3]}).json()
    logged_in.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(logged_in.locator("#calcInputs")).to_have_value("2, 3")
    preview = logged_in.locator("#previewResult")
    logged_in.fill("#calcInputs", "2, 20")
    expect(preview).to_contain_text("1,048,576")
    logged_in.fill("#calcInputs", "-8, 0.5")
    expect(preview).to_contain_text("A negative number cannot be raised to a fractional power.")

    calc = requests.post(f"{base_url}/calculations", headers=user["headers"],
                         json={"type": "modulus", "inputs": [17, 5]}).json()
    logged_in.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(logged_in.locator("#calcInputs")).to_have_value("17, 5")
    logged_in.fill("#calcInputs", "-7, 3")
    expect(preview).to_contain_text("-1")
    logged_in.fill("#calcInputs", "7, 0")
    expect(preview).to_contain_text("Cannot divide by zero")


@pytest.mark.e2e
def test_edit_saves_a_new_type(logged_in, base_url, user):
    calc = requests.post(f"{base_url}/calculations", headers=user["headers"],
                         json={"type": "modulus", "inputs": [17, 5]}).json()
    logged_in.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(logged_in.locator("#calcInputs")).to_have_value("17, 5")
    logged_in.fill("#calcInputs", "100, 7")
    logged_in.click("#editCalculationForm button[type=submit]")
    logged_in.wait_for_url(f"{base_url}/dashboard/view/{calc['id']}")
    expect(logged_in.locator("#resultValue")).to_have_text("2")


@pytest.mark.e2e
def test_reports_list_the_new_types(logged_in, base_url, user):
    for calc_type, inputs in [("power", [2, 2]), ("power", [3, 2]), ("modulus", [17, 5])]:
        requests.post(f"{base_url}/calculations", headers=user["headers"],
                      json={"type": calc_type, "inputs": inputs})
    logged_in.goto(f"{base_url}/dashboard/reports")
    expect(logged_in.locator("#reportContent")).to_be_visible()
    expect(logged_in.locator("#statMostUsed")).to_have_text("power")
    expect(logged_in.locator('#typeTableBody tr[data-type="power"] [data-field="count"]')).to_have_text("2")
    expect(logged_in.locator('#typeTableBody tr[data-type="power"] [data-field="average"]')).to_have_text("6.5")
    expect(logged_in.locator('#typeTableBody tr[data-type="modulus"] [data-field="count"]')).to_have_text("1")
