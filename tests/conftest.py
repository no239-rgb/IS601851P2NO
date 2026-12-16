import os
import socket
import subprocess
import time
import logging
from typing import Generator, Dict, List
from contextlib import contextmanager
from pathlib import Path

from dotenv import dotenv_values

# ======================================================================================
# Test Database Isolation
# ======================================================================================
# The setup fixture below DROPS ALL TABLES. Point DATABASE_URL at a dedicated test
# database *before* any `app` module is imported, so that every engine in this process
# (app.database.engine, init_db/drop_db, test_engine) and the e2e server subprocess,
# which inherits this environment, use the test database and never the dev database.
DEFAULT_TEST_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/fastapi_test_db"
TEST_DATABASE_URL = (
    os.environ.get("TEST_DATABASE_URL")
    or dotenv_values(".env").get("TEST_DATABASE_URL")
    or DEFAULT_TEST_DATABASE_URL
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# The suite logs in and registers far more often than real users would, so the rate
# limits are off here; tests/integration/test_rate_limit.py turns them on itself.
os.environ["LOGIN_RATE_LIMIT"] = "0"
os.environ["REGISTER_RATE_LIMIT"] = "0"

import pytest
import requests
from faker import Faker
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from playwright.sync_api import sync_playwright, Browser, Page

from app.database import get_engine, get_sessionmaker
from app.models.user import User
from app.core.config import settings
from app.database_init import init_db, drop_db

# ======================================================================================
# Logging Configuration
# ======================================================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ======================================================================================
# Database Configuration
# ======================================================================================
fake = Faker()
Faker.seed(12345)

assert settings.DATABASE_URL == TEST_DATABASE_URL, (
    "app settings were loaded before conftest redirected DATABASE_URL to the test database"
)
test_engine = get_engine(database_url=TEST_DATABASE_URL)
TestingSessionLocal = get_sessionmaker(engine=test_engine)

# ======================================================================================
# Helper Functions
# ======================================================================================
def create_fake_user() -> Dict[str, str]:
    """Generate a dictionary of fake user data for testing."""
    return {
        "first_name": fake.first_name(),
        "last_name": fake.last_name(),
        "email": fake.unique.email(),
        "username": fake.unique.user_name(),
        "password": fake.password(length=12)
    }

@contextmanager
def managed_db_session():
    """Context manager for safe database session handling."""
    session = TestingSessionLocal()
    try:
        yield session
    except SQLAlchemyError as e:
        logger.error(f"Database error: {str(e)}")
        session.rollback()
        raise
    finally:
        session.close()

# ======================================================================================
# Server Startup / Healthcheck
# ======================================================================================
def wait_for_server(url: str, timeout: int = 30, process: subprocess.Popen = None) -> bool:
    """
    Wait for the server to be ready by repeatedly issuing GET requests until
    we receive a 200 status code or hit the timeout.

    Each request has its own time limit, so a server that accepts the connection but
    never answers cannot hang the test run, and every failed attempt is followed by a
    short pause (a non-200 reply used to be retried at once, in a busy loop). If the
    server process has already exited (e.g. an import error), give up at once.
    """
    start_time = time.time()
    while (time.time() - start_time) < timeout:
        if process is not None and process.poll() is not None:
            return False
        try:
            if requests.get(url, timeout=5).status_code == 200:
                return True
        except requests.exceptions.RequestException:
            pass
        time.sleep(0.5)
    return False

class ServerStartupError(Exception):
    """Raised when the test server fails to start properly."""
    pass

# ======================================================================================
# Database Fixtures
# ======================================================================================
@pytest.fixture(scope="session", autouse=True)
def setup_test_database(request):
    """
    Set up the test database before the session starts, and tear it down after tests
    unless --preserve-db is provided. Skipped when only unit tests are collected, so
    `pytest tests/unit` runs without a database.
    """
    unit_dir = Path(__file__).parent / "unit"
    if all(unit_dir in item.path.parents for item in request.session.items):
        logger.info("Only unit tests collected; skipping test database setup.")
        yield
        return

    logger.info("Setting up test database...")
    try:
        # Start empty, then build the tables with the app's migrations (as the app does)
        drop_db(bind=test_engine)
        init_db(bind=test_engine)
        logger.info("Test database initialized.")
    except Exception as e:
        logger.error(f"Error setting up test database: {str(e)}")
        raise

    yield  # Tests run after this

    if not request.config.getoption("--preserve-db"):
        logger.info("Dropping test database tables...")
        drop_db(bind=test_engine)

@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """
    Provide a test-scoped database session. Commits after a successful test;
    rolls back if an exception occurs.
    """
    session = TestingSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

# ======================================================================================
# Test Data Fixtures
# ======================================================================================
@pytest.fixture
def fake_user_data() -> Dict[str, str]:
    """Provide fake user data."""
    return create_fake_user()

@pytest.fixture
def test_user(db_session: Session) -> User:
    """
    Create and return a single test user in the database.
    """
    user_data = create_fake_user()
    user = User(**user_data)
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    logger.info(f"Created test user ID: {user.id}")
    return user

@pytest.fixture
def seed_users(db_session: Session, request) -> List[User]:
    """
    Seed multiple test users in the database. By default, 5 users are created
    unless a 'param' value is provided (e.g., via @pytest.mark.parametrize).
    """
    num_users = getattr(request, "param", 5)
    users = [User(**create_fake_user()) for _ in range(num_users)]
    db_session.add_all(users)
    db_session.commit()
    logger.info(f"Seeded {len(users)} users.")
    return users

# ======================================================================================
# FastAPI Server Fixture
# ======================================================================================
def find_available_port() -> int:
    """Find an available port for the test server by binding to port 0."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]

@pytest.fixture(scope="session")
def fastapi_server(tmp_path_factory):
    """
    Start a FastAPI test server in a subprocess. If the chosen port (default: 8000)
    is already in use, find another available port. Wait until the server is up
    before yielding its base URL.

    The server's output goes to a log file, not to a pipe. Nothing reads a pipe while
    the tests run, and once it holds 64 KB (about 1,100 logged requests) the server
    blocks on its next log line and stops answering. A file never fills up, and it
    keeps the server's messages for when a test fails.
    """
    log_path = tmp_path_factory.mktemp("server") / "uvicorn.log"
    base_port = 8000
    server_url = f'http://127.0.0.1:{base_port}/'

    # Check if port is free; if not, pick an available port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(('127.0.0.1', base_port)) == 0:
            base_port = find_available_port()
            server_url = f'http://127.0.0.1:{base_port}/'

    logger.info(f"Starting FastAPI server on port {base_port} (log: {log_path})...")

    log_file = open(log_path, "w")
    process = subprocess.Popen(
        ['uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(base_port)],
        stdout=log_file,
        stderr=subprocess.STDOUT,  # one file, in the order the server wrote it
        cwd='.'  # ensure the working directory is set correctly
    )

    try:
        # IMPORTANT: Use the /health endpoint for the check!
        health_url = f"{server_url}health"
        if not wait_for_server(health_url, timeout=30, process=process):
            log_file.flush()
            logger.error(f"Server failed to start. Uvicorn output:\n{log_path.read_text()}")
            raise ServerStartupError(f"Failed to start test server on {health_url}")

        logger.info(f"Test server running on {server_url}.")
        yield server_url
    finally:
        logger.info("Stopping test server...")
        process.terminate()
        try:
            process.wait(timeout=5)
            logger.info("Test server stopped.")
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            logger.warning("Test server forcefully stopped.")
        finally:
            log_file.close()

# ======================================================================================
# Playwright Fixtures for UI Testing
# ======================================================================================
@pytest.fixture(scope="session")
def browser_context():
    """Provide a Playwright browser context for UI tests (session-scoped)."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage']
        )
        logger.info("Playwright browser launched.")
        try:
            yield browser
        finally:
            logger.info("Closing Playwright browser.")
            browser.close()

@pytest.fixture
def page(browser_context: Browser):
    """
    Provide a new browser page for each test, with a standard viewport.
    Closes the page and context after each test.
    """
    context = browser_context.new_context(
        viewport={'width': 1920, 'height': 1080},
        ignore_https_errors=True
    )
    page = context.new_page()
    logger.info("New browser page created.")
    try:
        yield page
    finally:
        logger.info("Closing browser page and context.")
        page.close()
        context.close()

# ======================================================================================
# Pytest Command-Line Options
# ======================================================================================
def pytest_addoption(parser):
    """
    Add custom command line options:
      --preserve-db : Keep test database after tests
      --run-slow    : Run tests marked as 'slow'
    """
    parser.addoption("--preserve-db", action="store_true", help="Keep test database after tests")
    parser.addoption("--run-slow", action="store_true", help="Run tests marked as slow")

def pytest_collection_modifyitems(config, items):
    """
    Skip tests marked as 'slow' unless --run-slow is specified.
    """
    if not config.getoption("--run-slow"):
        skip_slow = pytest.mark.skip(reason="use --run-slow to run")
        for item in items:
            if "slow" in item.keywords:
                item.add_marker(skip_slow)
