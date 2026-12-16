"""
Tests for the test server itself (the `fastapi_server` fixture in tests/conftest.py),
which every browser test depends on.

The server logs a line for every request. Its output used to go to a pipe that nothing
read; once the pipe held 64 KB (about 1,100 requests) the server blocked on its next log
line and stopped answering, which would have frozen the browser tests as their number grew.
"""
import pytest
import requests

# Well past the ~1,100 requests that filled the old 64 KB pipe
REQUESTS = 3000
# Only a guard so a frozen server fails the test instead of hanging it: a /health
# request takes milliseconds, so this is not a timing check
HANG_GUARD_SECONDS = 30


@pytest.mark.e2e
def test_server_keeps_answering_however_much_it_logs(fastapi_server):
    health_url = f"{fastapi_server}health"
    with requests.Session() as session:
        for number in range(1, REQUESTS + 1):
            try:
                response = session.get(health_url, timeout=HANG_GUARD_SECONDS)
            except requests.exceptions.Timeout:
                pytest.fail(f"The test server stopped answering at request {number}")
            assert response.status_code == 200, f"request {number}: {response.status_code}"
