# app/schemas/user.py

from typing import Optional
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field, ConfigDict, model_validator

class UserBase(BaseModel):
    """Base user schema with common fields"""
    first_name: str = Field(
        min_length=1,
        max_length=50,
        examples=["John"],
        description="User's first name"
    )
    last_name: str = Field(
        min_length=1,
        max_length=50,
        examples=["Doe"],
        description="User's last name"
    )
    email: EmailStr = Field(
        examples=["john.doe@example.com"],
        description="User's email address"
    )
    username: str = Field(
        min_length=3,
        max_length=50,
        examples=["johndoe"],
        description="User's unique username"
    )

    model_config = ConfigDict(from_attributes=True)

# bcrypt, which hashes the passwords, reads at most 72 bytes and the installed version
# refuses anything longer. Passwords are limited to that, with a clear message. Plain
# letters, digits and symbols are 1 byte each; accented letters and emoji take 2-4.
PASSWORD_MAX_BYTES = 72
PASSWORD_TOO_LONG = (
    "Password must be at most 72 characters "
    "(accented letters and emoji count as more than one)"
)


def check_password_length(password: str) -> None:
    """Raise ValueError if bcrypt cannot hash the password."""
    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(PASSWORD_TOO_LONG)


class UserCreate(UserBase):
    """Schema for user creation with password validation"""
    password: str = Field(
        min_length=8,
        max_length=PASSWORD_MAX_BYTES,
        examples=["SecurePass123!"],
        description="User's password (8-72 characters)"
    )
    # No length limits of its own: it only has to match password (checked below), and
    # its own limits repeated every password length error (bug #49).
    confirm_password: str = Field(
        examples=["SecurePass123!"],
        description="Password confirmation (must match password)"
    )

    @model_validator(mode='after')
    def verify_password_match(self) -> "UserCreate":
        """Verify that password and confirm_password match"""
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        return self

    @model_validator(mode='after')
    def validate_password_strength(self) -> "UserCreate":
        """Validate password strength requirements"""
        password = self.password
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters long")
        check_password_length(password)
        if not any(char.isupper() for char in password):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(char.islower() for char in password):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(char.isdigit() for char in password):
            raise ValueError("Password must contain at least one digit")
        if not any(char in "!@#$%^&*()_+-=[]{}|;:,.<>?" for char in password):
            raise ValueError("Password must contain at least one special character")
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "first_name": "John",
                "last_name": "Doe",
                "email": "john.doe@example.com",
                "username": "johndoe",
                "password": "SecurePass123!",
                "confirm_password": "SecurePass123!"
            }
        }
    )

class UserResponse(BaseModel):
    """Schema for user response data"""
    id: UUID
    username: str
    email: EmailStr
    first_name: str
    last_name: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class UserLogin(BaseModel):
    """
    Schema for user login. Only checks that both fields are filled in: a wrong
    username or password of any length gets 401 "Invalid username or password", like
    /auth/token. (Registration's minimum lengths used to give 422 here, which revealed
    the password rules and differed from a wrong password.) The upper limits only
    guard against oversized requests; 254 fits any email address.
    """
    username: str = Field(
        ...,
        min_length=1,
        max_length=254,
        examples=["johndoe"],
        description="Username or email"
    )
    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        examples=["SecurePass123!"],
        description="Password"
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "username": "johndoe",
                "password": "SecurePass123!"
            }
        }
    )

class UserUpdate(BaseModel):
    """Schema for user updates"""
    first_name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=50,
        examples=["John"],
        description="User's first name"
    )
    last_name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=50,
        examples=["Doe"],
        description="User's last name"
    )
    email: Optional[EmailStr] = Field(
        None,
        examples=["john.doe@example.com"],
        description="User's email address"
    )
    username: Optional[str] = Field(
        None,
        min_length=3,
        max_length=50,
        examples=["johndoe"],
        description="User's unique username"
    )

    model_config = ConfigDict(from_attributes=True)

class PasswordUpdate(BaseModel):
    """Schema for password updates"""
    # Checked against the stored hash, like the login password (#17), so it only has to
    # be filled in; 128 only guards against oversized requests.
    current_password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        examples=["OldPass123!"],
        description="Current password"
    )
    new_password: str = Field(
        ...,
        min_length=8,
        max_length=PASSWORD_MAX_BYTES,
        examples=["NewPass123!"],
        description="New password (8-72 characters)"
    )
    # No length limits of its own; it only has to match new_password (see confirm_password)
    confirm_new_password: str = Field(
        ...,
        examples=["NewPass123!"],
        description="Confirm new password (must match new password)"
    )

    @model_validator(mode='after')
    def verify_passwords(self) -> "PasswordUpdate":
        """Verify that new password and confirmation match"""
        if self.new_password != self.confirm_new_password:
            raise ValueError("New password and confirmation do not match")
        if self.current_password == self.new_password:
            raise ValueError("New password must be different from current password")
        check_password_length(self.new_password)
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "current_password": "OldPass123!",
                "new_password": "NewPass123!",
                "confirm_new_password": "NewPass123!"
            }
        }
    )
