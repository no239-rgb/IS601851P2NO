"""
Playwright browser tests for the calculation pages: Browse, Read, Edit, Add, Delete.

Each part has positive and negative tests. The tests drive the real pages in
headless Chromium against a live server started by the `fastapi_server` fixture
(tests/conftest.py), and check the result through the API as well as on screen.
"""
import re
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import requests
from playwright.sync_api import expect

PASSWORD = "SecurePass123!"


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


def new_user(base_url: str) -> dict:
    """Register a user through the API and return its details plus an auth header."""
    name = "bread_" + uuid.uuid4().hex[:10]
    user = {
        "username": name,
        "email": f"{name}@example.com",
        "first_name": "Test",
        "last_name": "User",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
    }
    response = requests.post(f"{base_url}/auth/register", json=user)
    assert response.status_code == 201, response.text
    login = requests.post(f"{base_url}/auth/login",
                          json={"username": name, "password": PASSWORD})
    assert login.status_code == 200, login.text
    user["headers"] = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return user


def create_calc(base_url: str, user: dict, calc_type: str, inputs: list) -> dict:
    response = requests.post(f"{base_url}/calculations", headers=user["headers"],
                             json={"type": calc_type, "inputs": inputs})
    assert response.status_code == 201, response.text
    return response.json()


def get_calc(base_url: str, user: dict, calc_id: str) -> requests.Response:
    return requests.get(f"{base_url}/calculations/{calc_id}", headers=user["headers"])


def list_calcs(base_url: str, user: dict) -> list:
    response = requests.get(f"{base_url}/calculations", headers=user["headers"])
    assert response.status_code == 200, response.text
    return response.json()


def login_in_browser(page, base_url: str, user: dict) -> None:
    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)
    # Wait until the table has finished loading
    expect(page.locator("#loadingRow")).to_have_count(0)


def pause_clock(page) -> None:
    """
    Pause the page's clock, so its timers (alert fade-outs, row highlights, redirects)
    fire only when the test moves time on with `page.clock.run_for(ms)`.

    Call `page.clock.install()` before the first page loads: the clock then runs
    normally while the pages load and log in, and is paused here once they are ready.
    Tests that use this never race the page's timers, however slow the machine is.
    """
    # Jump one second ahead of the page's current time (pause_at only moves forward)
    page.clock.pause_at(page.evaluate("Date.now()") / 1000 + 1)


@pytest.fixture
def user(base_url):
    return new_user(base_url)


@pytest.fixture
def logged_in(page, base_url, user):
    """A browser page logged in as `user`, on the dashboard."""
    login_in_browser(page, base_url, user)
    return page


def row_for(page, calc_id: str):
    """The dashboard table row that holds the delete button for calc_id."""
    return page.locator("#calculationsTable tr").filter(
        has=page.locator(f".delete-calc[data-id='{calc_id}']"))


# ---------------------------------------------------------------------------
# Browse
# ---------------------------------------------------------------------------
@pytest.mark.e2e
def test_browse_lists_own_calculations_only(page, base_url, user):
    mine = create_calc(base_url, user, "multiplication", [6, 7])
    other_user = new_user(base_url)
    theirs = create_calc(base_url, other_user, "subtraction", [99, 1])

    login_in_browser(page, base_url, user)

    row = row_for(page, mine["id"])
    expect(row).to_have_count(1)
    expect(row).to_contain_text("multiplication")
    expect(row).to_contain_text("6, 7")
    expect(row).to_contain_text("42")
    expect(row.locator(f"a[href='/dashboard/view/{mine['id']}']")).to_be_visible()
    expect(row.locator(f"a[href='/dashboard/edit/{mine['id']}']")).to_be_visible()
    expect(row_for(page, theirs["id"])).to_have_count(0)


@pytest.mark.e2e
def test_browse_empty_list_shows_message(logged_in):
    expect(logged_in.locator("#calculationsTable")).to_contain_text("No calculations found")


@pytest.mark.e2e
def test_browse_without_login_redirects_to_login(page, base_url):
    page.goto(f"{base_url}/dashboard")
    page.wait_for_url(f"{base_url}/login", timeout=5000)


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------
@pytest.mark.e2e
def test_read_shows_calculation_details(logged_in, base_url, user):
    calc = create_calc(base_url, user, "division", [100, 4])
    page = logged_in
    page.reload()
    row_for(page, calc["id"]).locator("a", has_text="View").click()
    page.wait_for_url(f"{base_url}/dashboard/view/{calc['id']}", timeout=5000)

    details = page.locator("#calcDetails")
    expect(details).to_contain_text("25")
    expect(details).to_contain_text("division")
    expect(details).to_contain_text("100, 4")
    expect(details).to_contain_text(calc["id"])
    expect(page.locator("#editLink")).to_have_attribute("href", f"/dashboard/edit/{calc['id']}")
    expect(page.locator("#errorState")).to_be_hidden()


@pytest.mark.e2e
def test_read_other_users_calculation_is_not_found(logged_in, base_url):
    other_user = new_user(base_url)
    theirs = create_calc(base_url, other_user, "addition", [1, 2])
    page = logged_in

    page.goto(f"{base_url}/dashboard/view/{theirs['id']}")
    expect(page.locator("#errorState")).to_be_visible()
    expect(page.locator("#errorState")).to_contain_text("Calculation Not Found")
    expect(page.locator("#calculationCard")).to_be_hidden()


@pytest.mark.e2e
def test_edit_other_users_calculation_is_not_found(logged_in, base_url):
    """Another user's calculation cannot be opened for editing."""
    other = new_user(base_url)
    theirs = create_calc(base_url, other, "addition", [1, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{theirs['id']}")

    expect(page.locator("#errorState")).to_be_visible()
    expect(page.locator("#editCard")).to_be_hidden()
    assert get_calc(base_url, other, theirs["id"]).json()["inputs"] == [1, 2]


@pytest.mark.e2e
@pytest.mark.parametrize("view", ["view", "edit"])
def test_view_and_edit_without_login_redirect_to_login(page, base_url, user, view):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page.goto(f"{base_url}/dashboard/{view}/{calc['id']}")
    page.wait_for_url(f"{base_url}/login", timeout=5000)


@pytest.mark.e2e
def test_read_unknown_id_is_not_found(logged_in, base_url):
    page = logged_in
    page.goto(f"{base_url}/dashboard/view/{uuid.uuid4()}")
    expect(page.locator("#errorState")).to_be_visible()
    expect(page.locator("#calculationCard")).to_be_hidden()


@pytest.mark.e2e
def test_dates_are_shown_in_the_browsers_time_zone(browser_context, base_url, user):
    """
    The API sends UTC; the dashboard and the View page must show it in the browser's own
    time zone (New York here), not as if the UTC time were local.
    """
    calc = create_calc(base_url, user, "addition", [1, 2])
    created = datetime.fromisoformat(calc["created_at"].replace("Z", "+00:00"))
    assert created.utcoffset() is not None, "created_at must carry a time zone"
    local = created.astimezone(ZoneInfo("America/New_York"))

    context = browser_context.new_context(timezone_id="America/New_York", locale="en-US")
    page = context.new_page()
    try:
        login_in_browser(page, base_url, user)
        # Dashboard: e.g. "Dec 11, 2026" and "10:37 AM"
        when = row_for(page, calc["id"]).locator("td").nth(3)
        expect(when).to_contain_text(f"{local:%b} {local.day}, {local.year}")
        expect(when).to_contain_text(local.strftime("%I:%M %p"))

        # View page: e.g. "December 11, 2026 at 10:37 AM"
        page.goto(f"{base_url}/dashboard/view/{calc['id']}")
        expect(page.locator("#calcDetails")).to_contain_text(
            f"{local:%B} {local.day}, {local.year} at {local.hour % 12 or 12}:{local:%M} {local:%p}")
    finally:
        context.close()


# Bug #22: replies that are not JSON (a plain-text 500, a proxy's HTML page)
PLAIN_500 = {"status": 500, "content_type": "text/plain", "body": "Internal Server Error"}
HTML_200 = {"status": 200, "content_type": "text/html", "body": "<html><body>Proxy page</body></html>"}
UNEXPECTED = "The server sent an unexpected response. Please try again."


def assert_no_parser_message(page) -> None:
    text = page.locator("#errorMessage").inner_text()
    assert "JSON" not in text and "Unexpected token" not in text, text


@pytest.mark.e2e
def test_add_server_error_without_json_shows_readable_error(logged_in, base_url, user):
    page = logged_in
    page.route("**/calculations",
               lambda route: route.fulfill(**PLAIN_500) if route.request.method == "POST"
               else route.continue_())
    page.fill("#calcInputs", "1, 2")
    page.click("#calculationForm button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text("Failed to create calculation")
    assert_no_parser_message(page)
    expect(page.locator("#calculationForm button[type=submit]")).to_be_enabled()


@pytest.mark.e2e
def test_browse_reply_without_json_shows_readable_error(page, base_url, user):
    # Log in by storing the user's token (login_in_browser waits for a table that
    # never loads here)
    page.goto(f"{base_url}/login")
    token = user["headers"]["Authorization"].removeprefix("Bearer ")
    page.evaluate("t => localStorage.setItem('access_token', t)", token)
    page.route("**/calculations", lambda route: route.fulfill(**HTML_200))
    page.goto(f"{base_url}/dashboard")

    expect(page.locator("#errorMessage")).to_have_text(UNEXPECTED)


@pytest.mark.e2e
@pytest.mark.parametrize("view", ["view", "edit"])
def test_read_reply_without_json_shows_error_state(logged_in, base_url, user, view):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page = logged_in
    page.route(f"**/calculations/{calc['id']}", lambda route: route.fulfill(**HTML_200))
    page.goto(f"{base_url}/dashboard/{view}/{calc['id']}")

    expect(page.locator("#errorState")).to_be_visible()
    expect(page.locator("#loadingState")).to_be_hidden()


@pytest.mark.e2e
def test_edit_server_error_without_json_shows_readable_error(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#editCard")).to_be_visible()
    page.route(f"**/calculations/{calc['id']}",
               lambda route: route.fulfill(**PLAIN_500) if route.request.method == "PUT"
               else route.continue_())
    page.fill("#calcInputs", "3, 4")
    page.click("#editCalculationForm button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text("Failed to update calculation")
    assert_no_parser_message(page)


# ---------------------------------------------------------------------------
# Edit
# ---------------------------------------------------------------------------
@pytest.mark.e2e
def test_edit_updates_calculation(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#editCard")).to_be_visible()
    expect(page.locator("#calcType")).to_have_value("addition")
    expect(page.locator("#calcInputs")).to_have_value("1, 2")

    page.fill("#calcInputs", "10, 20, 30")
    with page.expect_response(f"**/calculations/{calc['id']}") as response_info:
        page.click("#editCalculationForm button[type=submit]")
    assert response_info.value.request.method == "PUT"
    assert response_info.value.status == 200
    # The edit page reports success with the layout's toast notification
    expect(page.get_by_text("Calculation updated successfully!")).to_be_visible()

    # The page goes to the View page, which shows the new values
    page.wait_for_url(f"{base_url}/dashboard/view/{calc['id']}", timeout=5000)
    expect(page.locator("#calcDetails")).to_contain_text("60")
    expect(page.locator("#calcDetails")).to_contain_text("10, 20, 30")

    saved = get_calc(base_url, user, calc["id"]).json()
    assert saved["inputs"] == [10, 20, 30]
    assert saved["result"] == 60


@pytest.mark.e2e
def test_edit_with_one_number_shows_error_and_saves_nothing(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#editCard")).to_be_visible()
    puts = []
    page.on("request", lambda r: puts.append(r.url) if r.method == "PUT" else None)

    page.fill("#calcInputs", "5")
    page.click("#editCalculationForm button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_contain_text("at least two valid numbers")
    assert puts == [], "nothing should be sent with fewer than two numbers"
    assert page.url == f"{base_url}/dashboard/edit/{calc['id']}"
    saved = get_calc(base_url, user, calc["id"]).json()
    assert saved["inputs"] == [1, 2]
    assert saved["result"] == 3


@pytest.mark.e2e
def test_edit_invalid_number_shows_error_and_saves_nothing(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#editCard")).to_be_visible()
    puts = []
    page.on("request", lambda r: puts.append(r.url) if r.method == "PUT" else None)

    page.fill("#calcInputs", "5, abc, 10px")
    # The live preview doesn't calculate with the bad entry
    expect(page.locator("#previewResult")).to_contain_text("Enter at least two valid numbers")
    page.click("#editCalculationForm button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_have_text('"abc" is not a valid number.')
    expect(page.locator("#inputHelp")).to_have_text('"abc" is not a valid number.')
    assert puts == []
    saved = get_calc(base_url, user, calc["id"]).json()
    assert saved["inputs"] == [1, 2]


@pytest.mark.e2e
def test_edit_division_by_zero_shows_error_and_saves_nothing(logged_in, base_url, user):
    calc = create_calc(base_url, user, "division", [10, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#editCard")).to_be_visible()

    page.fill("#calcInputs", "10, 0")
    page.click("#editCalculationForm button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_contain_text("Division by zero")
    saved = get_calc(base_url, user, calc["id"]).json()
    assert saved["inputs"] == [10, 2]
    assert saved["result"] == 5


# ---------------------------------------------------------------------------
# Add
# ---------------------------------------------------------------------------
@pytest.mark.e2e
def test_add_calculation_appears_in_table(logged_in, base_url, user):
    page = logged_in
    page.select_option("#calcType", "subtraction")
    page.fill("#calcInputs", "20, 5, 3")
    with page.expect_response("**/calculations") as response_info:
        page.click("#calculationForm button[type=submit]")
    assert response_info.value.request.method == "POST"
    assert response_info.value.status == 201
    created = response_info.value.json()

    expect(page.locator("#successMessage")).to_contain_text("Calculation complete: 12")
    row = row_for(page, created["id"])
    expect(row).to_contain_text("subtraction")
    expect(row).to_contain_text("20, 5, 3")
    expect(row).to_contain_text("12")

    saved = list_calcs(base_url, user)
    assert [c["id"] for c in saved] == [created["id"]]
    assert saved[0]["result"] == 12


@pytest.mark.e2e
def test_add_puts_new_calculation_first_and_highlights_it(page, base_url, user):
    older = [create_calc(base_url, user, "addition", [n, 1]) for n in range(3)]
    page.clock.install()
    login_in_browser(page, base_url, user)
    # Existing history: newest first
    ids = page.locator("#calculationsTable tr").evaluate_all("rows => rows.map(r => r.dataset.id)")
    assert ids == [c["id"] for c in reversed(older)]

    pause_clock(page)  # the highlight's 2-second timer runs only when the test says so
    page.select_option("#calcType", "multiplication")
    page.fill("#calcInputs", "7, 6")
    with page.expect_response("**/calculations") as response_info:
        page.click("#calculationForm button[type=submit]")
    new_id = response_info.value.json()["id"]

    first_row = page.locator("#calculationsTable tr").first
    expect(first_row).to_have_attribute("data-id", new_id)
    expect(first_row).to_have_class(re.compile(r"\bbg-blue-50\b"))
    # Only the new row is highlighted; it still is just before 2 seconds, and not after
    highlighted = page.locator("#calculationsTable tr.bg-blue-50")
    expect(highlighted).to_have_count(1)
    page.clock.run_for(1900)
    expect(highlighted).to_have_count(1)
    page.clock.run_for(200)
    expect(highlighted).to_have_count(0)


@pytest.mark.e2e
def test_add_with_one_number_shows_error_and_sends_nothing(logged_in, base_url, user):
    page = logged_in
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)

    page.fill("#calcInputs", "5")
    page.click("#calculationForm button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_contain_text("at least two valid numbers")
    assert posts == []
    assert list_calcs(base_url, user) == []


@pytest.mark.e2e
@pytest.mark.parametrize("entered, bad_entry", [
    ("5, abc, 10px", "abc"),
    ("5, 10px", "10px"),
    ("0x10, 2", "0x10"),
])
def test_add_invalid_number_shows_error_and_sends_nothing(logged_in, base_url, user, entered, bad_entry):
    """Every entry must be a valid number; nothing is dropped or changed silently."""
    page = logged_in
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)

    page.fill("#calcInputs", entered)
    page.click("#calculationForm button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_have_text(f'"{bad_entry}" is not a valid number.')
    assert posts == []
    assert list_calcs(base_url, user) == []


@pytest.mark.e2e
def test_add_accepts_all_valid_number_formats(logged_in, base_url, user):
    page = logged_in
    page.select_option("#calcType", "addition")
    page.fill("#calcInputs", " -2.5 ,1e3, .5, +4 ")
    with page.expect_response("**/calculations") as response_info:
        page.click("#calculationForm button[type=submit]")
    assert response_info.value.status == 201
    assert response_info.value.json()["inputs"] == [-2.5, 1000, 0.5, 4]
    # Shown with thousands separators (formatNumber); the API value is checked above
    expect(page.locator("#successMessage")).to_contain_text("Calculation complete: 1,002")


@pytest.mark.e2e
@pytest.mark.parametrize("entered", ["10, 0", "10, 2, -0"])
def test_add_division_by_zero_shows_error_and_sends_nothing(logged_in, base_url, user, entered):
    """Checked in the browser (the server's 422 is covered by the API tests)."""
    page = logged_in
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
    page.select_option("#calcType", "division")
    page.fill("#calcInputs", entered)
    page.click("#calculationForm button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_have_text("Division by zero is not allowed.")
    assert posts == []
    assert list_calcs(base_url, user) == []


@pytest.mark.e2e
def test_add_division_with_zero_first_is_allowed(logged_in, base_url, user):
    """Only divisors are checked: 0 / 5 is fine."""
    page = logged_in
    page.select_option("#calcType", "division")
    page.fill("#calcInputs", "0, 5")
    with page.expect_response("**/calculations") as response_info:
        page.click("#calculationForm button[type=submit]")
    assert response_info.value.status == 201
    expect(page.locator("#successMessage")).to_contain_text("Calculation complete: 0")


@pytest.mark.e2e
def test_add_invalid_operation_type_shows_error_and_sends_nothing(logged_in, base_url, user):
    """A type the server does not know (e.g. a page edited in the browser's dev tools)."""
    page = logged_in
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
    page.evaluate("""() => {
        const select = document.getElementById('calcType');
        select.add(new Option('Logarithm', 'logarithm'));
        select.value = 'logarithm';
    }""")
    page.fill("#calcInputs", "10, 3")
    page.click("#calculationForm button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text("Please choose a valid operation type.")
    assert posts == []
    assert list_calcs(base_url, user) == []


@pytest.mark.e2e
def test_add_result_too_large_shows_error_and_saves_nothing(logged_in, base_url, user):
    page = logged_in
    page.select_option("#calcType", "multiplication")
    page.fill("#calcInputs", "1e200, 1e200")
    with page.expect_response("**/calculations") as response_info:
        page.click("#calculationForm button[type=submit]")
    assert response_info.value.status == 400

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_have_text("The result is too large to calculate.")
    assert list_calcs(base_url, user) == []
    # The history still loads
    page.reload()
    expect(page.locator("#calculationsTable")).to_contain_text("No calculations found")


@pytest.mark.e2e
def test_edit_result_too_large_shows_error_and_saves_nothing(logged_in, base_url, user):
    calc = create_calc(base_url, user, "multiplication", [2, 3])
    page = logged_in
    page.goto(f"{base_url}/dashboard/edit/{calc['id']}")
    expect(page.locator("#editCard")).to_be_visible()

    page.fill("#calcInputs", "1e200, 1e200")
    with page.expect_response(f"**/calculations/{calc['id']}") as response_info:
        page.click("#editCalculationForm button[type=submit]")
    assert response_info.value.status == 400

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_have_text("The result is too large to calculate.")
    saved = get_calc(base_url, user, calc["id"]).json()
    assert saved["inputs"] == [2, 3]
    assert saved["result"] == 6


# ---------------------------------------------------------------------------
# Bug #45: UI polish (alerts, clear button, Save during the redirect)
# ---------------------------------------------------------------------------
@pytest.mark.e2e
def test_alert_timer_of_earlier_message_does_not_hide_newer_one(page, base_url, user):
    page.clock.install()
    login_in_browser(page, base_url, user)
    pause_clock(page)  # the alerts' 5-second timers run only when the test says so
    alert = page.locator("#errorAlert")
    fading = re.compile(r"\bopacity-0\b")

    page.fill("#calcInputs", "5")
    page.click("#calculationForm button[type=submit]")
    expect(alert).to_be_visible()

    page.clock.run_for(3500)
    page.fill("#calcInputs", "5, abc")
    page.click("#calculationForm button[type=submit]")
    expect(page.locator("#errorMessage")).to_have_text('"abc" is not a valid number.')

    # 6 s after the first message (its timer was due at 5 s), the newer one is still shown
    page.clock.run_for(2500)
    expect(alert).to_be_visible()
    expect(alert).not_to_have_class(fading)
    # 5 s after the newer message appeared it fades out, and 0.3 s later it is hidden
    page.clock.run_for(2600)
    expect(alert).to_have_class(fading)
    expect(alert).to_be_visible()
    page.clock.run_for(300)
    expect(alert).to_be_hidden()


@pytest.mark.e2e
def test_error_alert_replaces_success_alert(page, base_url, user):
    page.clock.install()
    login_in_browser(page, base_url, user)
    pause_clock(page)  # no alert can time out on its own during the test
    page.fill("#calcInputs", "1, 2")
    page.click("#calculationForm button[type=submit]")
    expect(page.locator("#successAlert")).to_be_visible()

    page.fill("#calcInputs", "1")
    page.click("#calculationForm button[type=submit]")
    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#successAlert")).to_be_hidden()

    page.fill("#calcInputs", "3, 4")
    page.click("#calculationForm button[type=submit]")
    expect(page.locator("#successAlert")).to_be_visible()
    expect(page.locator("#errorAlert")).to_be_hidden()


@pytest.mark.e2e
def test_clear_button_goes_away_after_adding(logged_in):
    page = logged_in
    page.fill("#calcInputs", "1, 2")
    expect(page.locator(".clear-button")).to_have_count(1)
    page.click("#calculationForm button[type=submit]")
    expect(page.locator("#successAlert")).to_be_visible()

    expect(page.locator("#calcInputs")).to_have_value("")
    expect(page.locator(".clear-button")).to_have_count(0)


@pytest.mark.e2e
def test_edit_save_stays_disabled_until_redirect(page, base_url, user):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page.clock.install()
    login_in_browser(page, base_url, user)
    edit_url = f"{base_url}/dashboard/edit/{calc['id']}"
    page.goto(edit_url)
    expect(page.locator("#editCard")).to_be_visible()
    pause_clock(page)  # the 1.5-second redirect runs only when the test says so
    puts = []
    page.on("request", lambda r: puts.append(r.url) if r.method == "PUT" else None)
    save = page.locator("#editCalculationForm button[type=submit]")

    page.fill("#calcInputs", "3, 4")
    with page.expect_response(f"**/calculations/{calc['id']}"):
        save.click()
    # During the 1.5-second wait before the View page, Save cannot be used again
    expect(save).to_be_disabled()
    expect(save).to_have_text("Saved")
    page.press("#calcInputs", "Enter")
    expect(page).to_have_url(edit_url)  # still waiting to go to the View page
    page.clock.run_for(1600)
    page.wait_for_url(f"{base_url}/dashboard/view/{calc['id']}", timeout=5000)
    assert len(puts) == 1, puts


@pytest.mark.e2e
def test_view_shows_last_updated_only_after_an_edit(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [1, 2])
    page = logged_in
    page.goto(f"{base_url}/dashboard/view/{calc['id']}")
    expect(page.locator("#calcDetails")).to_contain_text("Created")
    expect(page.locator("#calcDetails")).not_to_contain_text("Last Updated")

    # Edited straight away: no waiting, since any edit makes updated_at differ
    response = requests.put(f"{base_url}/calculations/{calc['id']}",
                            headers=user["headers"], json={"inputs": [5, 6]})
    assert response.status_code == 200
    page.reload()
    expect(page.locator("#calcDetails")).to_contain_text("Last Updated")


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------
@pytest.mark.e2e
def test_delete_from_dashboard_by_clicking_icon(logged_in, base_url, user):
    keep = create_calc(base_url, user, "addition", [1, 1])
    calc = create_calc(base_url, user, "addition", [2, 2])
    page = logged_in
    page.reload()
    expect(row_for(page, calc["id"])).to_have_count(1)
    page.once("dialog", lambda dialog: dialog.accept())

    with page.expect_response(f"**/calculations/{calc['id']}") as response_info:
        page.click(f".delete-calc[data-id='{calc['id']}'] svg")
    assert response_info.value.request.method == "DELETE"
    assert response_info.value.status == 204

    expect(page.locator("#successMessage")).to_contain_text("deleted successfully")
    expect(row_for(page, calc["id"])).to_have_count(0)
    expect(row_for(page, keep["id"])).to_have_count(1)
    assert get_calc(base_url, user, calc["id"]).status_code == 404
    assert get_calc(base_url, user, keep["id"]).status_code == 200


@pytest.mark.e2e
def test_delete_cancelled_keeps_calculation(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [3, 3])
    page = logged_in
    page.reload()
    deletes = []
    page.on("request", lambda r: deletes.append(r.url) if r.method == "DELETE" else None)
    page.once("dialog", lambda dialog: dialog.dismiss())

    page.click(f".delete-calc[data-id='{calc['id']}']")

    expect(row_for(page, calc["id"])).to_have_count(1)
    assert deletes == []
    assert get_calc(base_url, user, calc["id"]).status_code == 200


@pytest.mark.e2e
def test_delete_from_view_page(logged_in, base_url, user):
    calc = create_calc(base_url, user, "multiplication", [3, 3])
    page = logged_in
    page.goto(f"{base_url}/dashboard/view/{calc['id']}")
    expect(page.locator("#calculationCard")).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())

    page.click("#deleteBtn")

    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)
    expect(page.locator("#loadingRow")).to_have_count(0)
    expect(row_for(page, calc["id"])).to_have_count(0)
    assert get_calc(base_url, user, calc["id"]).status_code == 404


@pytest.mark.e2e
def test_delete_already_deleted_shows_error_and_restores_button(logged_in, base_url, user):
    calc = create_calc(base_url, user, "addition", [4, 4])
    page = logged_in
    page.goto(f"{base_url}/dashboard/view/{calc['id']}")
    expect(page.locator("#calculationCard")).to_be_visible()
    # Deleted somewhere else (another tab) after the page loaded
    requests.delete(f"{base_url}/calculations/{calc['id']}", headers=user["headers"])
    page.once("dialog", lambda dialog: dialog.accept())

    with page.expect_response(f"**/calculations/{calc['id']}") as response_info:
        page.click("#deleteBtn")
    assert response_info.value.status == 404

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_contain_text("Failed to delete calculation")
    expect(page.locator("#deleteBtn")).to_be_enabled()
    expect(page.locator("#deleteBtn")).to_contain_text("Delete")
    assert page.url == f"{base_url}/dashboard/view/{calc['id']}"
