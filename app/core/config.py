# app/core/config.py
import logging
import secrets
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

logger = logging.getLogger(__name__)

def _random_secret() -> str:
    return secrets.token_urlsafe(32)

class Settings(BaseSettings):
    # Database settings (keeping your existing default)
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/fastapi_db"

    # JWT Settings
    # No fixed defaults: a default written in the repo is public, and anyone could use it
    # to forge tokens. Set these in the environment or .env (at least 32 characters).
    # If they are not set, a random secret is generated when the app starts, so the app
    # always runs and tokens can't be forged; tokens then stop working on restart.
    JWT_SECRET_KEY: str = Field(default_factory=_random_secret, min_length=32)
    JWT_REFRESH_SECRET_KEY: str = Field(default_factory=_random_secret, min_length=32)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Security
    BCRYPT_ROUNDS: int = 12
    # Rate limiting (app/auth/rate_limit.py): at most this many attempts per window,
    # counted per client address (login: also per username). 0 turns a limit off.
    LOGIN_RATE_LIMIT: int = 10
    REGISTER_RATE_LIMIT: int = 5
    RATE_LIMIT_WINDOW_SECONDS: int = 300
    # No CORS settings: the pages are served by this app, so the browser calls the API
    # from the same origin and CORS never applies. If a separate front end is added,
    # install CORSMiddleware in app/main.py with that front end's exact origin, not "*".

    # Redis (optional, for token blacklisting)
    REDIS_URL: Optional[str] = "redis://localhost:6379/0"

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True)

# Create a global settings instance
settings = Settings()

for _name in ("JWT_SECRET_KEY", "JWT_REFRESH_SECRET_KEY"):
    if _name not in settings.model_fields_set:
        logger.warning(
            "%s is not set; using a random secret for this run. "
            "Logins will not survive a restart. Set it in the environment or .env.",
            _name,
        )

# Cached settings getter. Returns the same object as `settings`, so tokens are signed
# (app/auth/jwt.py) and verified (app/models/user.py) with the same secret.
@lru_cache()
def get_settings() -> Settings:
    return settings
