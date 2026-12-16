FROM python:3.12-slim

# Set environment variables for Python
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Install system dependencies
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends gcc python3-dev libssl-dev curl && \
    rm -rf /var/lib/apt/lists/*

# Upgrade pip and essential Python tools
RUN python -m pip install --upgrade pip "setuptools>=78.1.1" wheel

# Create non-root user
RUN groupadd -r appgroup && \
    useradd -r -g appgroup appuser

# Copy dependencies and install them
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Headless Chromium and the system libraries it needs, so the Playwright browser tests
# (tests/e2e) also run in the container. It goes in PLAYWRIGHT_BROWSERS_PATH, outside
# /app, so appuser can use it and the compose volume mount doesn't hide it.
RUN playwright install --with-deps --only-shell chromium && \
    rm -rf /var/lib/apt/lists/*

# Copy application code
COPY . .

# Ensure correct ownership
RUN chown -R appuser:appgroup /app

# Switch to non-root user
USER appuser

# Health check for the service
HEALTHCHECK --interval=30s --timeout=30s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Run database initialization before starting the app.
# If no JWT secret was passed in (-e / compose), generate one random secret here so all
# 4 uvicorn workers share it; otherwise each worker would make its own and reject the
# others' tokens. A secret that was passed in is used unchanged.
CMD export JWT_SECRET_KEY="${JWT_SECRET_KEY:-$(python -c 'import secrets; print(secrets.token_urlsafe(32))')}" && \
    python -m app.database_init && \
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
