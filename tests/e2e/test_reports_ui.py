"""
Playwright browser tests for the Reports page (/dashboard/reports), positive and
negative. Calculations are created through the API, then the page is checked against
the numbers they must give. Nothing here waits on the page's timers: every check waits
for a visible result (Playwright's expect), and the period tests use dates that don't
depend on the time of day (a period in the year 2000, or one ending "today" as the page
itself computes it).
"""
import json
import uuid

import pytest
import requests
from playwright.sync_api import expect

PASSWORD = "SecurePass123!"
STATS = "**/calculations/stats*"


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


def new_user(base_url: str) -> dict:
    name = "rep_" + uuid.uuid4().hex[:10]
    user = {"username": name, "email": f"{name}@example.com", "first_name": "Re",
            "last_name": "Port", "password": PASSWORD, "confirm_password": PASSWORD}
    assert requests.post(f"{base_url}/auth/register", json=user).status_code == 201
    login = requests.post(f"{base_url}/auth/login", json={"username": name, "password": PASSWORD})
    user["headers"] = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return user


def create_calcs(base_url: str, user: dict) -> None:
    """4 calculations: results 3 and 15 (addition), 8 (multiplication), 3 (division)."""
    for calc_type, inputs in [("addition", [1, 2]), ("addition", [10, 5]),
                              ("multiplication", [2, 4]), ("division", [9, 3])]:
        response = requests.post(f"{base_url}/calculations", headers=user["headers"],
                                 json={"type": calc_type, "inputs": inputs})
        assert response.status_code == 201, response.text


def login_in_browser(page, base_url: str, user: dict) -> None:
    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)


def open_reports(page, base_url: str, user: dict) -> None:
    """Log in, then open Reports through the header link."""
    login_in_browser(page, base_url, user)
    page.click("#layoutReportsLink")
    page.wait_for_url(f"{base_url}/dashboard/reports")
    expect(page.locator("#reportContent")).to_be_visible()


def row(page, calc_type: str, field: str):
    return page.locator(f'#typeTableBody tr[data-type="{calc_type}"] [data-field="{field}"]')


def stats_requests(page) -> list:
    """Record every request the page sends to the stats endpoint."""
    sent = []
    page.on("request", lambda request: "/calculations/stats" in request.url and sent.append(request.url))
    return sent


# ---- Positive ------------------------------------------------------------------------

@pytest.mark.e2e
def test_reports_show_the_users_numbers(page, base_url):
    user = new_user(base_url)
    create_calcs(base_url, user)
    open_reports(page, base_url, user)

    expect(page.locator("#statTotal")).to_have_text("4")
    expect(page.locator("#statMostUsed")).to_have_text("addition")
    expect(page.locator("#statAverage")).to_have_text("7.25")
    expect(page.locator("#statLast")).not_to_have_text("—")
    expect(page.locator("#emptyState")).to_be_hidden()

    expect(page.locator("#typeTableBody tr")).to_have_count(6)   # every type, zeros included
    expect(row(page, "addition", "count")).to_have_text("2")
    expect(row(page, "addition", "share")).to_contain_text("50%")
    expect(row(page, "addition", "average")).to_have_text("9")
    expect(row(page, "addition", "minimum")).to_have_text("3")
    expect(row(page, "addition", "maximum")).to_have_text("15")
    expect(row(page, "subtraction", "count")).to_have_text("0")
    expect(row(page, "subtraction", "average")).to_have_text("—")
    expect(row(page, "division", "share")).to_contain_text("25%")

    bar = page.locator('#typeTableBody tr[data-type="addition"] .share-bar')
    assert "width: 50%" in bar.get_attribute("style")
    footer = page.locator("#allTypesRow")
    expect(footer.locator('[data-field="minimum"]')).to_have_text("3")
    expect(footer.locator('[data-field="maximum"]')).to_have_text("15")


@pytest.mark.e2e
def test_reports_only_count_the_users_own_calculations(page, base_url):
    other = new_user(base_url)
    create_calcs(base_url, other)
    user = new_user(base_url)
    requests.post(f"{base_url}/calculations", headers=user["headers"],
                  json={"type": "subtraction", "inputs": [10, 4]})
    open_reports(page, base_url, user)
    expect(page.locator("#statTotal")).to_have_text("1")
    expect(page.locator("#statMostUsed")).to_have_text("subtraction")


@pytest.mark.e2e
def test_reports_for_a_user_without_calculations(page, base_url):
    open_reports(page, base_url, new_user(base_url))
    expect(page.locator("#statTotal")).to_have_text("0")
    expect(page.locator("#statMostUsed")).to_have_text("—")
    expect(page.locator("#emptyState")).to_have_text(
        "No calculations yet. Add some on the dashboard to see your report.")


@pytest.mark.e2e
def test_period_filter(page, base_url):
    user = new_user(base_url)
    create_calcs(base_url, user)
    open_reports(page, base_url, user)
    today = page.evaluate("localDateString(new Date())")

    def apply(button: str) -> str:
        """Click, wait for the page's own stats reply and its rendering; return the URL.
        (The total can already show the expected number from the previous load, so
        waiting for the text alone could pass before the new reply arrives.)"""
        with page.expect_response(STATS) as reply:
            page.click(button)
        assert reply.value.status == 200
        expect(page.locator("#reportContent")).to_be_visible()
        return reply.value.url

    # A period up to today includes everything created before the page loaded
    page.fill("#periodFrom", "2000-01-01")
    page.fill("#periodTo", today)
    url = apply("#periodApply")
    assert "start=" in url and "end=" in url
    expect(page.locator("#statTotal")).to_have_text("4")
    expect(page.locator("#periodLabel")).not_to_have_text("All time")

    # A period long ago has nothing
    page.fill("#periodTo", "2000-12-31")
    apply("#periodApply")
    expect(page.locator("#statTotal")).to_have_text("0")
    expect(page.locator("#emptyState")).to_have_text("No calculations in this period.")

    # "All time" clears the period
    url = apply("#periodClear")
    assert "start=" not in url and "end=" not in url
    expect(page.locator("#statTotal")).to_have_text("4")
    expect(page.locator("#periodLabel")).to_have_text("All time")


@pytest.mark.e2e
def test_dashboard_links_to_reports(page, base_url):
    login_in_browser(page, base_url, new_user(base_url))
    page.click("#reportsLink")
    page.wait_for_url(f"{base_url}/dashboard/reports")
    expect(page.locator("#reportContent")).to_be_visible()


# ---- Negative ------------------------------------------------------------------------

@pytest.mark.e2e
@pytest.mark.parametrize("dates, message", [
    (("2026-12-10", "2026-12-01"), "The start date must be on or before the end date."),
    (("2000-01-01", "2999-01-01"), "Dates cannot be in the future."),
    (("2999-01-01", ""), "Dates cannot be in the future."),
], ids=["start-after-end", "end-in-future", "start-in-future"])
def test_bad_period_is_refused_and_nothing_is_sent(page, base_url, dates, message):
    open_reports(page, base_url, new_user(base_url))
    sent = stats_requests(page)
    page.fill("#periodFrom", dates[0])
    page.fill("#periodTo", dates[1])
    page.click("#periodApply")
    expect(page.locator("#errorMessage")).to_have_text(message)
    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#periodLabel")).to_have_text("All time")
    # The round trip guarantees the click's handlers have run before counting
    page.evaluate("() => true")
    assert sent == []


@pytest.mark.e2e
def test_reports_need_a_login(page, base_url):
    page.goto(f"{base_url}/dashboard/reports")
    page.wait_for_url(f"{base_url}/login")
    expect(page.locator("#layoutReportsLink")).to_be_hidden()


@pytest.mark.e2e
def test_server_error_is_shown_and_retry_works(page, base_url):
    login_in_browser(page, base_url, new_user(base_url))
    page.route(STATS, lambda route: route.fulfill(
        status=500, content_type="text/plain", body="Internal Server Error"))
    page.goto(f"{base_url}/dashboard/reports")
    expect(page.locator("#errorStateMessage")).to_have_text("Could not load the report.")
    expect(page.locator("#reportContent")).to_be_hidden()

    page.unroute(STATS)
    page.click("#retryButton")
    expect(page.locator("#reportContent")).to_be_visible()
    expect(page.locator("#statTotal")).to_have_text("0")


@pytest.mark.e2e
def test_server_validation_message_is_shown(page, base_url):
    """If the server refuses a period (e.g. a crafted request), its message is shown."""
    login_in_browser(page, base_url, new_user(base_url))
    detail = [{"type": "value_error", "loc": ["query"],
               "msg": "Value error, The start of the period must be before its end"}]
    page.route(STATS, lambda route: route.fulfill(
        status=422, content_type="application/json", body=json.dumps({"detail": detail})))
    page.goto(f"{base_url}/dashboard/reports")
    expect(page.locator("#errorStateMessage")).to_have_text(
        "The start of the period must be before its end")


@pytest.mark.e2e
def test_expired_session_goes_to_login(page, base_url):
    user = new_user(base_url)
    login_in_browser(page, base_url, user)
    page.evaluate("localStorage.setItem('access_token', 'expired.or.invalid')")
    page.goto(f"{base_url}/dashboard/reports")
    page.wait_for_url(f"{base_url}/login")
    assert page.evaluate("localStorage.getItem('access_token')") is None
