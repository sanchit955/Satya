# auth.py — JWT-based authentication routes
import os
import time
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

from fastapi import APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr, validator
import jwt

from models import (
    create_user,
    get_user_by_email,
    get_user_by_id,
    verify_password,
    init_db
)

# ─────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────
SECRET_KEY      = os.environ.get("SATYA_SECRET", "satya_jwt_secret_change_in_prod")
ALGORITHM       = "HS256"
TOKEN_EXPIRE_H  = 24 * 7   # 7 days

router  = APIRouter(tags=["auth"])
bearer  = HTTPBearer(auto_error=False)

# ─────────────────────────────────────────────────────────────
#  SCHEMAS
# ─────────────────────────────────────────────────────────────
class SignupRequest(BaseModel):
    name:     str
    email:    str
    password: str

    @validator("name")
    def name_valid(cls, v):
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Name must be at least 2 characters.")
        return v

    @validator("email")
    def email_valid(cls, v):
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email address.")
        return v

    @validator("password")
    def password_valid(cls, v):
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return v


class LoginRequest(BaseModel):
    email:    str
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type:   str
    user:         Dict[str, Any]


# ─────────────────────────────────────────────────────────────
#  JWT HELPERS
# ─────────────────────────────────────────────────────────────
def create_token(user_id: str, email: str) -> str:
    payload = {
        "sub":   user_id,
        "email": email,
        "iat":   int(time.time()),
        "exp":   int(time.time()) + TOKEN_EXPIRE_H * 3600
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[Dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


# ─────────────────────────────────────────────────────────────
#  DEPENDENCY — get current user from Bearer token
# ─────────────────────────────────────────────────────────────
def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer)
) -> Optional[Dict]:
    """
    Extracts and validates JWT from Authorization header.
    Returns user dict or None (soft — endpoints decide whether to raise).
    """
    if not creds:
        return None
    payload = decode_token(creds.credentials)
    if not payload:
        return None
    user = get_user_by_id(payload.get("sub", ""))
    return user


def require_auth(user = Depends(get_current_user)) -> Dict:
    """Hard auth — raises 401 if no valid user."""
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token. Please log in again."
        )
    return user


# ─────────────────────────────────────────────────────────────
#  ROUTES
# ─────────────────────────────────────────────────────────────
@router.post("/signup", response_model=AuthResponse)
async def signup(req: SignupRequest):
    """
    Create a new account.
    Returns JWT token + user info on success.
    """
    # Attempt to create user
    user = create_user(req.name, req.email, req.password)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please log in."
        )

    token = create_token(user["id"], user["email"])

    print(f"[AUTH] New signup: {user['email']}")

    return {
        "access_token": token,
        "token_type":   "bearer",
        "user": {
            "id":    user["id"],
            "name":  user["name"],
            "email": user["email"]
        }
    }


@router.post("/login", response_model=AuthResponse)
async def login(req: LoginRequest):
    """
    Authenticate an existing user.
    Returns JWT token + user info on success.
    """
    db_user = get_user_by_email(req.email.strip().lower())

    # Use same error message for both "not found" and "wrong password"
    # (prevents email enumeration attacks)
    INVALID = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password."
    )

    if not db_user:
        raise INVALID

    if not verify_password(req.password, db_user["password"]):
        raise INVALID

    token = create_token(db_user["id"], db_user["email"])

    print(f"[AUTH] Login: {db_user['email']}")

    return {
        "access_token": token,
        "token_type":   "bearer",
        "user": {
            "id":    db_user["id"],
            "name":  db_user["name"],
            "email": db_user["email"]
        }
    }


@router.get("/me")
async def get_me(user: Dict = Depends(require_auth)):
    """Return current user profile."""
    return {
        "id":         user["id"],
        "name":       user["name"],
        "email":      user["email"],
        "created_at": user.get("created_at", "")
    }