"""
FastAPI Main Application Module

This module defines the main FastAPI application, including:
- Application initialization and configuration
- API endpoints for user authentication
- API endpoints for calculation management (BREAD operations)
- Web routes for HTML templates
- Database migrations on startup

The application follows a RESTful API design with proper separation of concerns:
- Routes handle HTTP requests and responses
- Models define database structure
- Schemas validate request/response data
- Dependencies handle authentication and database sessions
"""

from contextlib import asynccontextmanager  # Used for startup/shutdown events
from datetime import datetime, timezone, timedelta
from uuid import UUID  # For type validation of UUIDs in path parameters
from typing import List

# FastAPI imports
from fastapi import Body, FastAPI, Depends, HTTPException, Query, status, Request, Form
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles  # For serving static files (CSS, JS)
from fastapi.templating import Jinja2Templates  # For HTML templates
from typing import Annotated

from sqlalchemy.exc import IntegrityError  # Database errors
from sqlalchemy.orm import Session  # SQLAlchemy database session

import math
import uvicorn  # ASGI server for running FastAPI apps

# Application imports
from app.auth.dependencies import get_current_active_user, get_current_user, oauth2_scheme  # Authentication dependencies
from app.auth import rate_limit  # Login/registration rate limits (429)
from app.core.config import settings  # App settings (token lifetimes)
from app.models.calculation import Calculation, utcnow_naive  # Database model for calculations
from app.models.user import User  # Database model for users
from app.models.revoked_token import RevokedToken  # Logged-out access tokens
from app.schemas.calculation import CalculationBase, CalculationResponse, CalculationUpdate  # API request/response schemas
from app.schemas.stats import CalculationStats, StatsPeriod  # Reports schemas
from app.calculation_stats import calculation_stats  # Reports numbers
from app.schemas.token import TokenResponse  # API token schema
from app.schemas.user import UserCreate, UserResponse, UserLogin  # User schemas
from app.database import get_db  # Database connection
from app.database_init import init_db  # Alembic migrations


# ------------------------------------------------------------------------------
# Bring the database up to date on startup using the lifespan event
# ------------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan context manager for FastAPI.

    This runs when the application starts and applies the Alembic migrations in
    migrations/versions/, which create the tables on an empty database and change them
    when a new migration is added (see app/database_init.py).

    Args:
        app: FastAPI application instance
    """
    init_db()
    yield  # This is where application runs
    # Cleanup code would go here (after yield), but we don't need any

# Initialize the FastAPI application with metadata and lifespan
app = FastAPI(
    title="Calculations API",
    description="API for managing calculations",
    version="1.0.0",
    lifespan=lifespan  # Pass our lifespan context manager
)


# ------------------------------------------------------------------------------
# Validation errors with inf / nan in them
# ------------------------------------------------------------------------------
def _json_safe(value):
    """Replace inf and nan (which JSON can't represent) with their text, recursively."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # "inf", "-inf" or "nan"
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _mentions_password(value) -> bool:
    """True if value is (or contains, at any depth) a dict with a password-like key."""
    if isinstance(value, dict):
        return any("password" in str(key).lower() or _mentions_password(item)
                   for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return any(_mentions_password(item) for item in value)
    return False


def _without_secrets(request: Request, errors) -> list:
    """
    Leave the submitted value ("input") out of 422 errors that could contain a password,
    so a password is never sent back (where it can end up in logs, proxies or browser
    tools). The message and field location are kept, so the pages show the same text.
    Hidden: every error on /auth/ routes (they all carry credentials, whatever shape the
    body has), any error on a password field, and any echoed value holding a password
    key (whole-body errors, e.g. "Passwords do not match", echo the entire body).
    """
    on_auth_route = request.url.path.startswith("/auth/")
    cleaned = []
    for error in errors:
        if (on_auth_route
                or any("password" in str(part).lower() for part in error.get("loc", ()))
                or _mentions_password(error.get("input"))):
            error = {key: value for key, value in error.items() if key != "input"}
        cleaned.append(error)
    return cleaned


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    Same 422 response as FastAPI's default, with two changes:
    - JSON-safe: a 422 echoes the rejected input back, and Python's JSON parser reads
      1e400, Infinity and NaN as inf or nan, which can't be written as JSON; the default
      handler then fails with 500.
    - Passwords are never echoed (see _without_secrets).
    """
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": _json_safe(jsonable_encoder(_without_secrets(request, exc.errors())))},
    )

# ------------------------------------------------------------------------------
# Static Files and Templates Configuration
# ------------------------------------------------------------------------------
# Mount the static files directory for serving CSS, JS, and images
app.mount("/static", StaticFiles(directory="static"), name="static")

# Set up Jinja2 templates directory for HTML rendering
templates = Jinja2Templates(directory="templates")


# ------------------------------------------------------------------------------
# Web (HTML) Routes
# ------------------------------------------------------------------------------
# Our web routes use HTML responses with Jinja2 templates
# These provide a user-friendly web interface alongside the API

@app.get("/", response_class=HTMLResponse, tags=["web"])
def read_index(request: Request):
    """
    Landing page.
    
    Displays the welcome page with links to register and login.
    """
    return templates.TemplateResponse(request, "index.html")

@app.get("/login", response_class=HTMLResponse, tags=["web"])
def login_page(request: Request):
    """
    Login page.
    
    Displays a form for users to enter credentials and log in.
    """
    return templates.TemplateResponse(request, "login.html")

@app.get("/register", response_class=HTMLResponse, tags=["web"])
def register_page(request: Request):
    """
    Registration page.
    
    Displays a form for new users to create an account.
    """
    return templates.TemplateResponse(request, "register.html")

@app.get("/dashboard", response_class=HTMLResponse, tags=["web"])
def dashboard_page(request: Request):
    """
    Dashboard page, listing calculations & new calculation form.
    
    This is the main interface after login, where users can:
    - See all their calculations
    - Create a new calculation
    - Access links to view/edit/delete calculations
    
    JavaScript in this page calls the API endpoints to fetch and display data.
    """
    return templates.TemplateResponse(request, "dashboard.html")

@app.get("/dashboard/view/{calc_id}", response_class=HTMLResponse, tags=["web"])
def view_calculation_page(request: Request, calc_id: str):
    """
    Page for viewing a single calculation (Read).
    
    Part of the BREAD (Browse, Read, Edit, Add, Delete) pattern:
    - This is the Read page
    
    Args:
        request: The FastAPI request object (required by Jinja2)
        calc_id: UUID of the calculation to view
        
    Returns:
        HTMLResponse: Rendered template with calculation ID passed to frontend
    """
    return templates.TemplateResponse(request, "view_calculation.html", {"calc_id": calc_id})

@app.get("/dashboard/edit/{calc_id}", response_class=HTMLResponse, tags=["web"])
def edit_calculation_page(request: Request, calc_id: str):
    """
    Page for editing a calculation (Update).
    
    Part of the BREAD (Browse, Read, Edit, Add, Delete) pattern:
    - This is the Edit page
    
    Args:
        request: The FastAPI request object (required by Jinja2)
        calc_id: UUID of the calculation to edit
        
    Returns:
        HTMLResponse: Rendered template with calculation ID passed to frontend
    """
    return templates.TemplateResponse(request, "edit_calculation.html", {"calc_id": calc_id})

@app.get("/dashboard/reports", response_class=HTMLResponse, tags=["web"])
def reports_page(request: Request):
    """
    Reports page: totals and per-type numbers for the user's calculations, optionally
    for a period. Its JavaScript calls GET /calculations/stats.
    """
    return templates.TemplateResponse(request, "reports.html")


# ------------------------------------------------------------------------------
# Health Endpoint
# ------------------------------------------------------------------------------
@app.get("/health", tags=["health"])
def read_health():
    """Health check."""
    return {"status": "ok"}


# ------------------------------------------------------------------------------
# User Registration Endpoint
# ------------------------------------------------------------------------------
@app.post(
    "/auth/register", 
    response_model=UserResponse, 
    status_code=status.HTTP_201_CREATED,
    tags=["auth"]
)
def register(user_create: UserCreate, request: Request, db: Session = Depends(get_db)):
    """
    Create a new user account. Rate limited per client address (429 when over).
    """
    rate_limit.enforce(db, request, "register")
    user_data = user_create.model_dump(exclude={"confirm_password"})
    try:
        user = User.register(db, user_data)
        db.commit()
        db.refresh(user)
        return user
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except IntegrityError:
        # Another registration with the same username or email was saved between
        # register()'s check and this commit; the database's unique indexes stop it
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Username or email already exists")


# ------------------------------------------------------------------------------
# User Login Endpoints
# ------------------------------------------------------------------------------
@app.post("/auth/login", response_model=TokenResponse, tags=["auth"])
def login_json(user_login: UserLogin, request: Request, db: Session = Depends(get_db)):
    """
    Login with JSON payload (username & password).
    Returns an access token and user info.
    Rate limited per client address and per username (429 when over).
    """
    rate_limit.enforce(db, request, "login", user_login.username)
    auth_result = User.authenticate(db, user_login.username, user_login.password)
    if auth_result is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = auth_result["user"]
    db.commit()  # commit the last_login update

    # Report the access token's real lifetime (ACCESS_TOKEN_EXPIRE_MINUTES), as a
    # timezone-aware UTC time. (The old else branch replaced every aware value with a
    # hard-coded 15 minutes, while the token itself lasted 30.)
    expires_at = auth_result.get("expires_at")
    if expires_at is None:
        expires_at = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    elif expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    return TokenResponse(
        access_token=auth_result["access_token"],
        token_type="bearer",
        expires_at=expires_at,
        user_id=user.id,
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        is_active=user.is_active,
        is_verified=user.is_verified
    )

@app.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["auth"])
def logout(
    token: str = Depends(oauth2_scheme),
    current_user = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Log out: the access token used for this request stops working at once (it would
    otherwise stay valid until it expires). Other sessions of the same user are not
    affected. A token that is invalid, expired or already logged out gets 401.
    """
    claims = User.access_token_claims(token)
    RevokedToken.revoke(db, claims["jti"], claims["expires_at"])
    db.commit()


@app.post("/auth/token", tags=["auth"])
def login_form(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """
    Login with form data (Swagger/UI).
    Returns an access token.
    Rate limited like /auth/login (the same counts).
    """
    rate_limit.enforce(db, request, "login", form_data.username)
    auth_result = User.authenticate(db, form_data.username, form_data.password)
    if auth_result is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    db.commit()  # commit the last_login update (as /auth/login does)

    return {
        "access_token": auth_result["access_token"],
        "token_type": "bearer"
    }


# ------------------------------------------------------------------------------
# Calculations Endpoints (BREAD)
# ------------------------------------------------------------------------------
# Create (Add) Calculation
@app.post(
    "/calculations",
    response_model=CalculationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["calculations"],
)
def create_calculation(
    calculation_data: CalculationBase,
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Create a new calculation for the authenticated user.
    Automatically computes the 'result'.
    """
    try:
        new_calculation = Calculation.create(
            calculation_type=calculation_data.type,
            user_id=current_user.id,
            inputs=calculation_data.inputs,
        )
        new_calculation.result = new_calculation.get_result()

        db.add(new_calculation)
        db.commit()
        db.refresh(new_calculation)
        return new_calculation

    except ValueError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


# Browse / List Calculations
@app.get("/calculations", response_model=List[CalculationResponse], tags=["calculations"])
def list_calculations(
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    List all calculations belonging to the current authenticated user.
    """
    calculations = (
        db.query(Calculation)
        .filter(Calculation.user_id == current_user.id)
        # Newest first; id breaks ties so the order is always the same
        .order_by(Calculation.created_at.desc(), Calculation.id)
        .all()
    )
    return calculations


# Reports: statistics for the user's calculations.
# Declared before /calculations/{calc_id}, which would otherwise take "stats" as an id.
@app.get("/calculations/stats", response_model=CalculationStats, tags=["calculations"])
def read_calculation_stats(
    period: Annotated[StatsPeriod, Query()],
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Totals for the current user's calculations: how many, the average, smallest and
    largest result, the first and latest creation time, the most used type(s), and the
    same numbers for each operation type (types not used are listed with 0).

    Optional `start` and `end` (ISO 8601 with a timezone) limit it to calculations
    created at or after `start` and before `end`; `start` must be before `end` (422).
    Only the user's own calculations are ever counted.
    """
    return calculation_stats(db, current_user.id, period)


# Read / Retrieve a Specific Calculation by ID
@app.get("/calculations/{calc_id}", response_model=CalculationResponse, tags=["calculations"])
def get_calculation(
    calc_id: str,
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Retrieve a single calculation by its UUID, if it belongs to the current user.
    """
    try:
        calc_uuid = UUID(calc_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid calculation id format.")

    calculation = db.query(Calculation).filter(
        Calculation.id == calc_uuid,
        Calculation.user_id == current_user.id
    ).first()
    if not calculation:
        raise HTTPException(status_code=404, detail="Calculation not found.")

    return calculation


# Edit / Update a Calculation
@app.put("/calculations/{calc_id}", response_model=CalculationResponse, tags=["calculations"])
def update_calculation(
    calc_id: str,
    calculation_update: CalculationUpdate,
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Update the inputs (and thus the result) of a specific calculation.
    """
    try:
        calc_uuid = UUID(calc_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid calculation id format.")

    calculation = db.query(Calculation).filter(
        Calculation.id == calc_uuid,
        Calculation.user_id == current_user.id
    ).first()
    if not calculation:
        raise HTTPException(status_code=404, detail="Calculation not found.")

    if calculation_update.inputs is not None:
        calculation.inputs = calculation_update.inputs
        try:
            calculation.result = calculation.get_result()
        except ValueError as e:
            # e.g. a division whose new inputs include a zero divisor, or a result too
            # large to store. Same response as create_calculation; roll back so the
            # stored calculation is unchanged.
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e)
            )

    calculation.updated_at = utcnow_naive()
    db.commit()
    db.refresh(calculation)
    return calculation


# Delete a Calculation
@app.delete("/calculations/{calc_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["calculations"])
def delete_calculation(
    calc_id: str,
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    """
    Delete a calculation by its UUID, if it belongs to the current user.
    """
    try:
        calc_uuid = UUID(calc_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid calculation id format.")

    calculation = db.query(Calculation).filter(
        Calculation.id == calc_uuid,
        Calculation.user_id == current_user.id
    ).first()
    if not calculation:
        raise HTTPException(status_code=404, detail="Calculation not found.")

    db.delete(calculation)
    db.commit()
    return None


# ------------------------------------------------------------------------------
# Main Block to Run the Server
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8001, log_level="info")
