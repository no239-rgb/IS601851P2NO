"""
Playwright browser tests for the register and login pages.

Each test drives the real pages in headless Chromium against a live server
started by the `fastapi_server` fixture (tests/conftest.py).
"""
import re
import uuid

import pytest
import requests
from playwright.sync_api import expect

PASSWORD = "SecurePass123!"


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


def new_user() -> dict:
    name = "ui_" + uuid.uuid4().hex[:10]
    return {
        "username": name,
        "email": f"{name}@example.com",
        "first_name": "Test",
        "last_name": "User",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
    }


def register_via_api(base_url: str, user: dict) -> None:
    response = requests.post(f"{base_url}/auth/register", json=user)
    assert response.status_code == 201, response.text


def fill_registration_form(page, user: dict) -> None:
    page.fill("#username", user["username"])
    page.fill("#email", user["email"])
    page.fill("#first_name", user["first_name"])
    page.fill("#last_name", user["last_name"])
    page.fill("#password", user["password"])
    page.fill("#confirm_password", user["confirm_password"])


# 1. Successful registration
@pytest.mark.e2e
def test_register_success(page, base_url):
    user = new_user()
    page.goto(f"{base_url}/register")
    fill_registration_form(page, user)

    with page.expect_response("**/auth/register") as response_info:
        page.click("button[type=submit]")
    assert response_info.value.status == 201

    expect(page.locator("#successAlert")).to_be_visible()
    expect(page.locator("#successMessage")).to_contain_text("Registration successful")
    expect(page.locator("#errorAlert")).to_be_hidden()
    page.wait_for_url(f"{base_url}/login", timeout=5000)

    # The new account can log in
    login = requests.post(f"{base_url}/auth/login",
                          json={"username": user["username"], "password": PASSWORD})
    assert login.status_code == 200


# 2. Successful login stores the JWT
@pytest.mark.e2e
def test_login_success_stores_jwt(page, base_url):
    user = new_user()
    register_via_api(base_url, user)

    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    with page.expect_response("**/auth/login") as response_info:
        page.click("button[type=submit]")
    assert response_info.value.status == 200

    expect(page.locator("#successAlert")).to_be_visible()
    expect(page.locator("#successMessage")).to_contain_text("Login successful")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)

    token = page.evaluate("localStorage.getItem('access_token')")
    assert token and token.count(".") == 2, "access_token should be a JWT stored in localStorage"
    assert page.evaluate("localStorage.getItem('username')") == user["username"]
    # No refresh token any more (removed: nothing accepted it and logout couldn't revoke it)
    assert page.evaluate("localStorage.getItem('refresh_token')") is None

    # The stored token is accepted by the API
    response = requests.get(f"{base_url}/calculations",
                            headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


# 3. Short password is rejected in the page, before anything is sent
@pytest.mark.e2e
def test_register_short_password_shows_error(page, base_url):
    user = new_user()
    user["password"] = user["confirm_password"] = "Ab1!"
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/auth/register" in r.url else None)

    page.goto(f"{base_url}/register")
    fill_registration_form(page, user)
    page.click("button[type=submit]")

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_contain_text(re.compile(r"8.*characters"))
    expect(page.locator("#successAlert")).to_be_hidden()
    assert sent == [], "the form should not be submitted with an invalid password"
    assert page.url == f"{base_url}/register"


# 3b. Passwords over 72 bytes (bcrypt's limit) are stopped in the browser (#48)
@pytest.mark.e2e
@pytest.mark.parametrize("password", ["Aa1!" + "x" * 69, "Aa1!" + "é" * 35],
                         ids=["73-ascii", "74-bytes-accented"])
def test_register_password_over_72_bytes_shows_error(page, base_url, password):
    user = new_user()
    user["password"] = user["confirm_password"] = password
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/auth/register" in r.url else None)

    page.goto(f"{base_url}/register")
    fill_registration_form(page, user)
    page.click("button[type=submit]")

    expect(page.locator("#errorMessage")).to_contain_text("8-72 characters")
    assert sent == [], "the form should not be submitted with an over-long password"


# 3c. A 72-byte password with accented letters registers
@pytest.mark.e2e
def test_register_password_of_72_bytes_succeeds(page, base_url):
    user = new_user()
    user["password"] = user["confirm_password"] = "Aa1!" + "é" * 34  # 38 characters
    page.goto(f"{base_url}/register")
    fill_registration_form(page, user)
    with page.expect_response("**/auth/register") as response_info:
        page.click("button[type=submit]")
    assert response_info.value.status == 201
    expect(page.locator("#successAlert")).to_be_visible()



# 3d. The password hint lists every rule the form enforces
@pytest.mark.e2e
def test_register_password_hint_lists_all_rules(page, base_url):
    page.goto(f"{base_url}/register")
    hint = " ".join(page.locator("#passwordHint").inner_text().split())
    for rule in ("8-72 characters", "uppercase", "lowercase", "number", "special character"):
        assert rule in hint, (rule, hint)

# 4. Wrong password returns 401 and shows an error
@pytest.mark.e2e
def test_login_wrong_password_shows_error(page, base_url):
    user = new_user()
    register_via_api(base_url, user)

    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", "WrongPass123!")
    with page.expect_response("**/auth/login") as response_info:
        page.click("button[type=submit]")
    assert response_info.value.status == 401

    expect(page.locator("#errorAlert")).to_be_visible()
    expect(page.locator("#errorMessage")).to_have_text("Invalid username or password")
    expect(page.locator("#successAlert")).to_be_hidden()
    assert page.evaluate("localStorage.getItem('access_token')") is None
    assert page.url == f"{base_url}/login"


# 5. A server validation error is shown as readable text, not "[object Object]"
@pytest.mark.e2e
def test_register_server_validation_error_is_readable(page, base_url):
    user = new_user()
    user["first_name"] = "A" * 51  # the server allows at most 50; the page doesn't check
    page.goto(f"{base_url}/register")
    fill_registration_form(page, user)

    with page.expect_response("**/auth/register") as response_info:
        page.click("button[type=submit]")
    assert response_info.value.status == 422

    expect(page.locator("#errorAlert")).to_be_visible()
    message = page.locator("#errorMessage").inner_text()
    assert "[object Object]" not in message
    assert "50 characters" in message


def login_via_page(page, base_url: str, user: dict, remember: bool = False) -> None:
    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", PASSWORD)
    if remember:
        page.check("#remember")
    page.click("button[type=submit]")
    page.wait_for_url(f"{base_url}/dashboard", timeout=5000)



# 5b. A short wrong password gets the same message as any wrong password (#17)
@pytest.mark.e2e
def test_login_short_password_shows_invalid_credentials(page, base_url):
    user = new_user()
    register_via_api(base_url, user)

    page.goto(f"{base_url}/login")
    page.fill("#username", user["username"])
    page.fill("#password", "abc")
    with page.expect_response("**/auth/login") as response_info:
        page.click("button[type=submit]")
    assert response_info.value.status == 401

    expect(page.locator("#errorMessage")).to_have_text("Invalid username or password")
    assert page.evaluate("localStorage.getItem('access_token')") is None

# 6. Logout asks once; OK logs out
@pytest.mark.e2e
def test_logout_asks_once_and_logs_out(page, base_url):
    user = new_user()
    register_via_api(base_url, user)
    login_via_page(page, base_url, user)
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))

    page.click("#layoutLogoutBtn")
    page.wait_for_url(f"{base_url}/login", timeout=5000)

    assert dialogs == ["Are you sure you want to logout?"], dialogs
    assert page.evaluate("localStorage.getItem('access_token')") is None



# 6b. After logout, a copy of the token no longer works on the server (#25)
@pytest.mark.e2e
def test_logout_revokes_the_token_on_the_server(page, base_url):
    user = new_user()
    register_via_api(base_url, user)
    login_via_page(page, base_url, user)
    token = page.evaluate("localStorage.getItem('access_token')")
    headers = {"Authorization": f"Bearer {token}"}
    assert requests.get(f"{base_url}/calculations", headers=headers).status_code == 200

    page.on("dialog", lambda d: d.accept())
    with page.expect_response("**/auth/logout") as response_info:
        page.click("#layoutLogoutBtn")
    assert response_info.value.status == 204
    page.wait_for_url(f"{base_url}/login", timeout=5000)

    assert requests.get(f"{base_url}/calculations", headers=headers).status_code == 401

# 7. Cancel keeps the user logged in
@pytest.mark.e2e
def test_logout_cancel_keeps_session(page, base_url):
    user = new_user()
    register_via_api(base_url, user)
    login_via_page(page, base_url, user)
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    page.click("#layoutLogoutBtn")
    # A round trip to the page returns only after the click's handlers have run, so
    # any second confirm dialog would already have been recorded (no fixed wait needed)
    page.evaluate("() => true")

    assert len(dialogs) == 1, dialogs
    assert page.url == f"{base_url}/dashboard"
    assert page.evaluate("localStorage.getItem('access_token')") is not None


# 8. "Remember me" survives a logout
@pytest.mark.e2e
def test_remember_me_survives_logout(page, base_url):
    user = new_user()
    register_via_api(base_url, user)
    login_via_page(page, base_url, user, remember=True)
    page.on("dialog", lambda d: d.accept())

    page.click("#layoutLogoutBtn")
    page.wait_for_url(f"{base_url}/login", timeout=5000)
    page.reload()

    expect(page.locator("#username")).to_have_value(user["username"])
    expect(page.locator("#remember")).to_be_checked()
    assert page.evaluate("localStorage.getItem('access_token')") is None


# 9. "Remember me" also survives an expired session (the 401 path)
@pytest.mark.e2e
def test_remember_me_survives_expired_session(page, base_url):
    user = new_user()
    register_via_api(base_url, user)
    login_via_page(page, base_url, user, remember=True)

    # The server rejects the token (as after it expires); the dashboard sends the user to /login
    page.evaluate("localStorage.setItem('access_token', 'expired.or.invalid')")
    page.goto(f"{base_url}/dashboard")
    page.wait_for_url(f"{base_url}/login", timeout=5000)

    expect(page.locator("#username")).to_have_value(user["username"])
    expect(page.locator("#remember")).to_be_checked()
    assert page.evaluate("localStorage.getItem('access_token')") is None


# Bug #22: replies that are not JSON (a plain-text 500, a proxy's HTML page)
PLAIN_500 = {"status": 500, "content_type": "text/plain", "body": "Internal Server Error"}
HTML_200 = {"status": 200, "content_type": "text/html", "body": "<html><body>Proxy page</body></html>"}


def assert_no_parser_message(page) -> None:
    text = page.locator("#errorMessage").inner_text()
    assert "JSON" not in text and "Unexpected token" not in text, text


# 10. Register: a plain-text 500 shows the page's own message
@pytest.mark.e2e
def test_register_server_error_without_json_shows_readable_error(page, base_url):
    page.route("**/auth/register", lambda route: route.fulfill(**PLAIN_500))
    page.goto(f"{base_url}/register")
    fill_registration_form(page, new_user())
    page.click("button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text("Registration failed")
    assert_no_parser_message(page)
    expect(page.locator("button[type=submit]")).to_be_enabled()


# 11. Login: a plain-text 500 shows the page's own message
@pytest.mark.e2e
def test_login_server_error_without_json_shows_readable_error(page, base_url):
    page.route("**/auth/login", lambda route: route.fulfill(**PLAIN_500))
    page.goto(f"{base_url}/login")
    page.fill("#username", "someone")
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text("Login failed")
    assert_no_parser_message(page)
    assert page.evaluate("localStorage.getItem('access_token')") is None


# 12. Login: a 200 that is not JSON does not log in
@pytest.mark.e2e
def test_login_success_without_json_shows_error_and_stores_nothing(page, base_url):
    page.route("**/auth/login", lambda route: route.fulfill(**HTML_200))
    page.goto(f"{base_url}/login")
    page.fill("#username", "someone")
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text(
        "The server sent an unexpected response. Please try again.")
    assert page.evaluate("localStorage.getItem('access_token')") is None
    assert page.url == f"{base_url}/login"


# 13. Rate limits (#43): the pages show the server's 429 message. The reply is faked,
# so the test needs no real limit to be reached (the suite runs with the limits off).
TOO_MANY = {"status": 429, "content_type": "application/json",
            "headers": {"Retry-After": "120"},
            "body": '{"detail": "Too many attempts. Please try again in 120 seconds."}'}


@pytest.mark.e2e
def test_login_too_many_attempts_shows_the_wait(page, base_url):
    page.route("**/auth/login", lambda route: route.fulfill(**TOO_MANY))
    page.goto(f"{base_url}/login")
    page.fill("#username", "someone")
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text(
        "Too many attempts. Please try again in 120 seconds.")
    assert page.evaluate("localStorage.getItem('access_token')") is None


@pytest.mark.e2e
def test_register_too_many_attempts_shows_the_wait(page, base_url):
    page.route("**/auth/register", lambda route: route.fulfill(**TOO_MANY))
    page.goto(f"{base_url}/register")
    fill_registration_form(page, new_user())
    page.click("button[type=submit]")

    expect(page.locator("#errorMessage")).to_have_text(
        "Too many attempts. Please try again in 120 seconds.")
    expect(page.locator("button[type=submit]")).to_be_enabled()
