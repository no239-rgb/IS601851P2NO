# Calculations App: IS601851 Final Project

A FastAPI web app where users register, log in, and Browse, Read, Edit, Add and Delete their own calculations (addition, subtraction, multiplication, division, power and modulus), stored in PostgreSQL. The final project adds a **Reports** page with statistics over a chosen period (section III), the **power** and **modulus** operation types, results shown with thousands separators, Alembic migrations, login and registration rate limiting, and a JWT library without open security findings (PyJWT). It is tested with unit, integration, Playwright browser and Node tests, and deployed by GitHub Actions to Docker Hub.

## I. Run or Test Locally
Requires:
* Python 3.12
* Docker Desktop 

### 1. Create & Activate Environment  

```bash
python3.12 -m venv venv    # Pin to v3.12
source venv/bin/activate   # Mac/Linux
venv\Scripts\activate.bat  # Windows
```

### 2. Install Dependencies & Playwright Browsers
```bash
pip install -r requirements.txt
playwright install --with-deps --only-shell chromium
```
This downloads the headless Chromium browser used by the Playwright tests and, with `--with-deps`, the operating-system libraries it needs. On Linux/WSL (Ubuntu/Debian) these are installed with `apt-get`, so it asks for your `sudo` password; on macOS there is nothing extra to install; on Windows it may add the Windows Media Feature Pack.

If it reports `unknown option '--only-shell'`, your shell is running another `playwright` (e.g. Debian's `node-playwright`, remembered from before `pip install`): run `hash -r` or open a new terminal, or use `python -m playwright install --with-deps --only-shell chromium`.

### 3. Calculation-Only Tests (No Database Required)
```bash
pytest tests/unit/
```
When only unit tests are collected, the test setup skips the database, so these run with PostgreSQL stopped. Any run that includes integration or e2e tests needs the database (step 4).

The shared page helpers in `static/js/script.js` (number parsing, calculation checks, error messages, alerts) have their own unit tests in `tests/js/`, run with Node's built-in test runner (Node 24 or later; no `npm install` needed):
```bash
node --test "tests/js/*.test.js"
```

### 4. PostgreSQL Test Setup & Running Full Test Suite Locally
Start the PostgreSQL container (`User: postgres` / `Password: postgres` / `Database: fastapi_db` on `localhost:5432`, matching `docker-compose.yml`):
```bash
docker compose up -d db  # Run PostgreSQL container in detached mode
docker compose ps        # List all running containers in current project
```
PostgreSQL (`5432`) and pgAdmin (`localhost:5050`) are published on `127.0.0.1` only, so they can be reached from this machine but not from the rest of the network. Their passwords in `docker-compose.yml` are development values. On its very first start pgAdmin takes a minute or two before its page answers.

Tests always run against a separate test database, never `fastapi_db`, because the test setup drops all tables. By default this is `fastapi_test_db` (created by `init-db.sh`); set `TEST_DATABASE_URL` (in the environment or `.env`) to use a different one.

Run the PostgreSQL integration and end-to-end tests:
```bash
pytest tests/integration/
pytest tests/e2e/
```
The Playwright browser tests (positive and negative scenarios) use the Chromium installed in step 2:
* `test_bread_ui.py`: the BREAD operations (invalid inputs, unauthorized access, error responses);
* `test_auth_ui.py`: registration, login, logout and rate-limit messages;
* `test_reports_ui.py`: the Reports page (numbers, period filter and its checks, errors);
* `test_power_modulus_ui.py`: the power and modulus types on every page;
* `test_result_format_ui.py`: results with thousands separators;
* `test_static_assets.py`: no request leaves the app (self-hosted font, favicon).

Page timers are controlled with Playwright's clock instead of waits, so the tests don't depend on the machine's speed. To list each browser test by name:
```bash
pytest tests/e2e -v
```
Run all tests (Requires Database):
```bash
pytest 
```
The full suite can also run inside the app container, which has Chromium installed (after step 5):
```bash
docker compose exec web pytest --no-cov -p no:cacheprovider
```
The two options stop pytest writing its coverage file and cache into the project folder, which the container shares with your machine but cannot write to (it runs as a different user).

### 5. Container Order
Start and initialize the db container before running the full stack to ensure correct initialization:
```bash
docker compose up -d db
docker compose stop db
docker compose up --build
```
Run the final command in a split terminal without `-d` if live log auditing is needed.


### 6. Run Application Locally & Connect to Front End
Port 8000 must be free. If the compose `web` container from step 5 is running, it holds the port: stop it with `docker compose stop web` (the database keeps running). Any other process using the port can be stopped with:
```bash
sudo fuser -k 8000/tcp
```
#### JWT secret (optional, recommended)
The app signs login tokens with a secret, `JWT_SECRET_KEY` (at least 32 characters). If it is not set, the app generates a random one each time it starts and logs a warning. It still works, but **everyone is logged out whenever the app restarts**, including every automatic restart from `--reload` after a code change. Setting it in a `.env` file in the project root keeps logins working across restarts. `.env` is git-ignored, so the secret is never committed.

**Run this command once in your terminal, from the project root.** Do not paste it into a file: it generates a random secret and adds it to `.env` for you, creating the file if needed.
```bash
echo "JWT_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
```
Afterwards `.env` should contain exactly one line like this, with a random value of about 43 characters:
```
JWT_SECRET_KEY=Xq3v...random...
```
* If you run the command again, delete the old line first, because `>>` adds a line rather than replacing it.
* If the `echo` command doesn't work in your shell (e.g. Windows Command Prompt), run `python -c "import secrets; print(secrets.token_urlsafe(32))"` and paste the value into `.env` in the format above.
* `.env` may only contain settings the app knows; any other line stops the app with an error naming it (this also catches typos). An older `.env` with a `JWT_REFRESH_SECRET_KEY` line needs that line deleted: refresh tokens no longer exist.
* Leave the file's permissions as created (readable): `docker compose` mounts the project folder into the container, where the app runs as a different user and must be able to read `.env`.
* `docker-compose.yml` does not set the JWT secret, so the app in `docker compose up` reads it from this `.env` too. The test suite doesn't need `.env`.
* Optional settings (in `.env` or the environment) for the login and registration rate limits: `LOGIN_RATE_LIMIT` (default `10` attempts per username and per address), `REGISTER_RATE_LIMIT` (default `5` per address) and `RATE_LIMIT_WINDOW_SECONDS` (default `300`); `0` turns a limit off.

Run program locally (Requires Database)     
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
``` 
* Go to browser and type: localhost:8000
* This should appear: `Welcome to the Calculations App` with `A simple yet powerful way to perform, store, and manage your calculations` below.
* The password at registration must follow the pattern `SecurePass123!` with `8 to 72 characters`; containing:  `lower case letters`, `upper case letters`, `numbers`, and *`special characters`* (one of `!@#$%^&*()_+-=[]{}|;:,.<>?`). The limit of 72 comes from bcrypt, which hashes the passwords: accented letters and emoji count as more than one character. The registration page checks all of these before submitting, and any error the server returns is shown as a readable message.
* Usernames and emails are not case-sensitive: `JohnDoe` and `johndoe` are the same account, and you can log in with either your username or your email.

#### Database migrations (Alembic)
The tables are created and updated by Alembic migrations in `migrations/versions/`. The app runs them itself when it starts (`uvicorn`, `docker compose up`, the Docker image) and the test setup runs them on the test database, so normally nothing needs to be typed. A database made before migrations were added is kept: if its tables match the app's models it is marked as up to date, otherwise the app stops and lists the differences.

To change the schema (with the venv active and the database running), change the model in `app/models/`, then create a migration, review the generated file, and restart the app to apply it:
```bash
alembic revision --autogenerate -m "short description"
alembic current      # the database's version
alembic history      # all migrations
```
* Commit the new file in `migrations/versions/` together with the model change. Never edit a migration that has already been pushed; add a new one instead.
* `alembic` uses the app's `DATABASE_URL` (default `fastapi_db` on `localhost:5432`).

#### Styling (Tailwind CSS)
The pages load a compiled stylesheet, `static/css/tailwind.css`, instead of the Tailwind CDN. After adding or changing Tailwind classes in `templates/`, rebuild it with Tailwind's standalone CLI v4.3.5 (no Node needed; download `tailwindcss-linux-x64` from https://github.com/tailwindlabs/tailwindcss/releases/tag/v4.3.5) and commit the new file:
```bash
tailwindcss-linux-x64 -i static/css/tailwind.input.css -o static/css/tailwind.css --minify
```


## II. DockerHub & CI/CD 
* DockerHub URL: https://hub.docker.com/r/nosaomoregie/601_p2no
* Matching Docker Image Tag: `nosaomoregie/601_p2no:latest` and `nosaomoregie/601_p2no:<commit-sha>` where 40 character `<commit-sha>` can be found in latest `deploy` under `Actions` in `Run actions/checkout@v7` as the last line.
* Matching Workflow: `CI/CD` (`.github/workflows/test.yml` on branch `main`): `test` (JavaScript unit tests, then Python unit, integration and Playwright tests against PostgreSQL 17), `security` (Trivy image scan) and `deploy` (push to Docker Hub for `linux/amd64` and `linux/arm64`).

Example docker pull:
```bash
docker pull nosaomoregie/601_p2no:latest
```

The image contains no JWT secret. It runs without one (generating a random one at startup, so logins reset when the container restarts); pass your own to keep logins across restarts:
```bash
docker run -p 8000:8000 \
  -e DATABASE_URL=postgresql://<user>:<password>@<host>:5432/<db> \
  -e JWT_SECRET_KEY=<random 32+ chars> \
  nosaomoregie/601_p2no:latest
```


## III. BREAD Operations
All calculation endpoints require a logged-in user (`Authorization: Bearer <token>`); without a valid token they return `401`. A user only ever sees their own calculations: another user's calculation returns `404`, as if it did not exist. The interactive API documentation is at `localhost:8000/docs`.

| Operation | Endpoint | Page |
|---|---|---|
| Browse | `GET /calculations` (newest first) | Dashboard: calculation history |
| Read | `GET /calculations/{id}` | View page |
| Edit | `PUT /calculations/{id}` (new inputs) | Edit page, with a live result preview |
| Add | `POST /calculations` (type and inputs) | Dashboard: New Calculation form |
| Delete | `DELETE /calculations/{id}` | Dashboard and View page |

* Operation types: `addition`, `subtraction`, `multiplication`, `division`, and (final project) `power` and `modulus`. Enter two or more numbers separated by commas, e.g. `5, 10.5, -3e2`. Every type works left to right: power `2, 3, 2` = (2³)² = 64; modulus `100, 7, 3` = (100 mod 7) mod 3 = 2, with the remainder taking the sign of the number divided (`-7, 3` = -1, as in JavaScript).
* The pages check the inputs before sending them: every entry must be a valid number, division by zero is refused (division and modulus), power refuses zero to a negative power and a negative number to a fractional power (no complex results), and the operation type must be one of the six. The server checks the same rules again, and also refuses results too large to store.
* `POST /auth/logout` (used by the Logout button) ends the session on the server as well, so a copy of the token stops working at once.

### Security
* Passwords are hashed with bcrypt; login tokens are HS256 JWTs (PyJWT), checked against the user in the database on every request, and revoked on logout.
* Login and registration are rate limited (counted in PostgreSQL, so the limit holds across the Docker image's 4 uvicorn workers); too many attempts get `429` with `Retry-After`. Only SHA-256 fingerprints of usernames and addresses are stored.
* A login with an unknown username takes as long as one with a wrong password, so response times don't reveal which accounts exist.
* Validation errors (`422`) never repeat a submitted password back.
* Users only ever reach their own calculations (`404` otherwise). The pages put only server-checked values (operation types, numbers, ids, dates) into HTML; text a person typed, such as the username or an error message, is shown with `textContent`.

### Reports (final-project feature)
`GET /calculations/stats` and the **Reports** page (`/dashboard/reports`, linked in the header and from the dashboard) summarise the logged-in user's own calculations: how many, the most used type, the average, smallest and largest result, the latest calculation, and the same numbers for each operation type with a bar showing its share.

* Optional period: `?start=...&end=...` (ISO 8601 with a timezone, e.g. `2026-12-01T05:00:00Z`; `start` inclusive, `end` exclusive). The server refuses a period whose start is not before its end, a time without a timezone, or an unknown parameter (`422`).
* On the page, pick From/To days and press **Apply** (**All time** clears them). The page checks them before sending: the start may not be after the end, and neither may be in the future. Your local days are converted to UTC, so "today" means your today.
* Averages are computed exactly (PostgreSQL `numeric`), so even results near the largest possible number (about 1.8e308) can't overflow the report.

### Screenshots
Front end performing each BREAD operation and the final-project features (in `docs/screenshots/`):

| | |
|---|---|
| Register | [01-register.png](docs/screenshots/01-register.png) |
| Add | [02-add-calculation.png](docs/screenshots/02-add-calculation.png) |
| Browse | [03-browse-history.png](docs/screenshots/03-browse-history.png) |
| Read | [04-read-calculation.png](docs/screenshots/04-read-calculation.png) |
| Edit (live preview) | [05-edit-calculation.png](docs/screenshots/05-edit-calculation.png) |
| Edit (saved) | [06-edit-saved.png](docs/screenshots/06-edit-saved.png) |
| Delete | [07-delete-calculation.png](docs/screenshots/07-delete-calculation.png) |
| Validation: invalid number | [08-validation-invalid-number.png](docs/screenshots/08-validation-invalid-number.png) |
| Validation: division by zero | [09-validation-division-by-zero.png](docs/screenshots/09-validation-division-by-zero.png) |
| Reports | [10-reports.png](docs/screenshots/10-reports.png) |
| Power and modulus | [11-power-modulus.png](docs/screenshots/11-power-modulus.png) |
| Validation: power | [12-validation-power.png](docs/screenshots/12-validation-power.png) |
| CI/CD failure cause (GitHub Actions Docker outage, 2026-12-16) | [13-github-docker-down.png](docs/screenshots/13-github-docker-down.png) |

The screenshots of the successful GitHub Actions run and of the image on Docker Hub are taken from the final push and submitted separately as PDFs.


## IV. Reflection
See [REFLECTION.md](REFLECTION.md) for the experiences and challenges of developing and deploying this project.
