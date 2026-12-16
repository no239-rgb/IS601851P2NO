# app/models/user.py
"""
User Model Module

This module defines the User model for the application, handling:
- User authentication
- Password hashing
- Token generation and validation
- User registration

The User model is designed to follow security best practices:
- Secure password hashing
- JWT-based authentication
- Account status tracking
- Timezone-aware timestamps
"""

import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import Column, String, Boolean, DateTime, Index, func, or_
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship
from app.core.config import get_settings
from app.database import Base
from app.models.calculation import Calculation

settings = get_settings()

def utcnow():
    """
    Helper function to get current UTC datetime with timezone information.
    
    Using timezone-aware datetimes prevents issues with timezone
    differences and daylight saving time changes.
    
    Returns:
        datetime: Current UTC time with timezone info
    """
    return datetime.now(timezone.utc)

class User(Base):
    """
    User model with authentication and token management capabilities.
    
    This model represents a user in the system and provides methods for:
    - User registration and validation
    - Password hashing and verification
    - JWT token generation
    - Authentication
    
    It follows the Active Record pattern, where the model encapsulates
    both data and behavior related to users.
    """
    
    __tablename__ = "users"
    
    # Primary key and identifying fields
    id = Column(PG_UUID(as_uuid=True), 
                primary_key=True, 
                default=uuid.uuid4,  # Auto-generate UUIDs
                unique=True, 
                index=True)          # Index for faster lookups
    
    username = Column(String(50), 
                      unique=True,    # Prevent duplicate usernames 
                      nullable=False, 
                      index=True)     # Index for faster lookups and login
    
    email = Column(String, 
                   unique=True,       # Prevent duplicate emails
                   nullable=False, 
                   index=True)        # Index for faster lookups and login

    # Usernames and emails are unique ignoring case ("JohnDoe" = "johndoe"). register()
    # checks this first; these indexes make the database enforce it too, so two
    # registrations sent at the same moment cannot both succeed.
    # (They refer to the columns above, not to the text "username" / "email".)
    __table_args__ = (
        Index("uq_users_username_lower", func.lower(username), unique=True),
        Index("uq_users_email_lower", func.lower(email), unique=True),
    )
    
    password = Column(String, 
                      nullable=False) # Stored as hashed, not plaintext
    
    # Personal information
    first_name = Column(String(50), nullable=False)
    last_name = Column(String(50), nullable=False)
    
    # Status flags for account management
    is_active = Column(Boolean, 
                       default=True)  # For disabling accounts without deletion
    
    is_verified = Column(Boolean, 
                         default=False) # For email verification status
    
    # Timestamps - All timezone-aware
    created_at = Column(DateTime(timezone=True), 
                        default=utcnow, 
                        nullable=False)
    
    updated_at = Column(DateTime(timezone=True), 
                        default=utcnow, 
                        onupdate=utcnow,  # Auto-update on record changes
                        nullable=False)
    
    last_login = Column(DateTime(timezone=True), 
                        nullable=True)  # Track login activity
    
    # Relationships - one-to-many with Calculation model
    calculations = relationship("Calculation", 
                               back_populates="user", 
                               cascade="all, delete-orphan")  # Delete user's calculations when user is deleted
    
    def __init__(self, *args, **kwargs):
        """Initialize a new user, handling password hashing if provided."""
        if "hashed_password" in kwargs:
            kwargs["password"] = kwargs.pop("hashed_password")
        super().__init__(*args, **kwargs)

    def __str__(self):
        """String representation of the user."""
        return f"<User(name={self.first_name} {self.last_name}, email={self.email})>"

    def update(self, **kwargs):
        """
        Update user attributes and ensure updated_at is refreshed.
        
        Args:
            **kwargs: Attributes to update
            
        Returns:
            User: The updated user instance
        """
        for key, value in kwargs.items():
            setattr(self, key, value)
        self.updated_at = utcnow()
        return self

    @property
    def hashed_password(self):
        """Return the stored hashed password."""
        return self.password

    def verify_password(self, plain_password: str) -> bool:
        """
        Verify a plain-text password against this user's stored hashed password.
        
        Args:
            plain_password: The plain-text password to verify
            
        Returns:
            bool: True if password matches, False otherwise
        """
        from app.auth import jwt
        return jwt.verify_password(plain_password, self.password)

    @classmethod
    def hash_password(cls, password: str) -> str:
        """
        Hash a plain-text password using the application's password hashing utility.
        
        Args:
            password: The plain-text password to hash
            
        Returns:
            str: The hashed password
        """
        from app.auth.jwt import get_password_hash
        return get_password_hash(password)

    @classmethod
    def register(cls, db, user_data: dict):
        """
        Register a new user.

        Args:
            db: SQLAlchemy database session
            user_data: Dictionary containing user registration data
            
        Returns:
            User: The newly created user instance
            
        Raises:
            ValueError: If password is invalid or username/email already exists
        """
        password = user_data.get("password")
        if not password or len(password) < 6:
            raise ValueError("Password must be at least 6 characters long")
        # bcrypt's limit; without this check hash_password's own error text was shown
        if len(password.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 characters "
                             "(accented letters and emoji count as more than one)")
        
        # Check for duplicate email or username, ignoring case: "JohnDoe" and
        # "johndoe" (or JOHN@example.com and john@example.com) are the same account.
        # The username and email are stored as entered.
        existing_user = db.query(cls).filter(
            or_(
                func.lower(cls.email) == user_data["email"].lower(),
                func.lower(cls.username) == user_data["username"].lower(),
            )
        ).first()
        if existing_user:
            raise ValueError("Username or email already exists")
        
        # Create new user instance
        hashed_password = cls.hash_password(password)
        user = cls(
            first_name=user_data["first_name"],
            last_name=user_data["last_name"],
            email=user_data["email"],
            username=user_data["username"],
            password=hashed_password,
            is_active=True,
            is_verified=False
        )
        db.add(user)
        return user

    @classmethod
    def authenticate(cls, db, username_or_email: str, password: str):
        """
        Authenticate a user by username/email and password.
        
        Args:
            db: SQLAlchemy database session
            username_or_email: Username or email to authenticate
            password: Password to verify
            
        Returns:
            dict: Authentication result with tokens and user data, or None if authentication fails
        """
        # Usernames and emails are matched ignoring case (see register)
        login_name = username_or_email.lower()
        user = db.query(cls).filter(
            or_(func.lower(cls.username) == login_name, func.lower(cls.email) == login_name)
        ).first()

        if user is None:
            # Same bcrypt work as a wrong password, so timing doesn't reveal the account
            # doesn't exist (#43); the result is always False.
            from app.auth import jwt
            jwt.verify_password(password, jwt.DUMMY_PASSWORD_HASH)
            return None
        if not user.verify_password(password):
            return None

        # Update the last_login timestamp
        user.last_login = utcnow()
        db.flush()

        # Generate tokens
        access_token = cls.create_access_token({"sub": str(user.id)})
        refresh_token = cls.create_refresh_token({"sub": str(user.id)})
        expires_at = utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_at": expires_at,
            "user": user
        }

    @classmethod
    def create_access_token(cls, data: dict) -> str:
        """
        Create a JWT access token.
        
        Args:
            data: Token payload data
            
        Returns:
            str: JWT access token
        """
        from app.auth.jwt import create_token
        from app.schemas.token import TokenType
        return create_token(data["sub"], TokenType.ACCESS)

    @classmethod
    def create_refresh_token(cls, data: dict) -> str:
        """
        Create a JWT refresh token.
        
        Args:
            data: Token payload data
            
        Returns:
            str: JWT refresh token
        """
        from app.auth.jwt import create_token
        from app.schemas.token import TokenType
        return create_token(data["sub"], TokenType.REFRESH)

    @classmethod
    def verify_token(cls, token: str):
        """
        Verify a JWT token and return the user identifier.
        
        Args:
            token: JWT token to verify
            
        Returns:
            UUID: User ID if token is valid, None otherwise
        """
        claims = cls.access_token_claims(token)
        return claims["user_id"] if claims else None

    @classmethod
    def access_token_claims(cls, token: str):
        """
        Verify an access token and return {"user_id", "jti", "expires_at"}, or None if
        the token is invalid, expired, or has no user id or token id (jti). The jti is
        what logout records (see app/models/revoked_token.py); expires_at is naive UTC.
        """
        from app.core.config import settings
        from jose import jwt, JWTError
        try:
            payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.ALGORITHM])
        except JWTError:
            return None
        try:
            user_id = uuid.UUID(payload["sub"])
        except (KeyError, ValueError, TypeError, AttributeError):
            return None
        jti, exp = payload.get("jti"), payload.get("exp")
        if not isinstance(jti, str) or not jti or not isinstance(exp, (int, float)):
            return None
        expires_at = datetime.fromtimestamp(exp, timezone.utc).replace(tzinfo=None)
        return {"user_id": user_id, "jti": jti, "expires_at": expires_at}