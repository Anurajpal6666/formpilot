"""Authentication (Argon2id), RBAC, and secure HttpOnly session cookie management."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from argon2 import PasswordHasher, Type as Argon2Type
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from formpilot.config import settings
from formpilot.db import get_db
from formpilot.models import SavedProfileItem, User, UserSession
from formpilot.security import encrypt_field_value

DEMO_EMAIL = "demo@formpilot.local"
DEMO_PASSWORD = "FormPilotDemo2026!"
DEMO_NAME = "Jordan Ellis (Demo)"

# OWASP-recommended Argon2id password hasher
_argon2 = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Argon2Type.ID,
)


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    return _argon2.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against Argon2id (or legacy scrypt$) hash in constant time."""
    if not stored_hash:
        return False
    if stored_hash.startswith("$argon2"):
        try:
            return _argon2.verify(stored_hash, password)
        except VerifyMismatchError:
            return False
        except Exception:
            return False

    # Backward compatibility for legacy scrypt$ hashes
    try:
        scheme, salt, hex_digest = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=16384,
            r=8,
            p=1,
            dklen=32,
        )
        return hmac.compare_digest(dk.hex(), hex_digest)
    except Exception:
        return False


def needs_password_rehash(stored_hash: str) -> bool:
    if not stored_hash.startswith("$argon2"):
        return True
    try:
        return _argon2.check_needs_rehash(stored_hash)
    except Exception:
        return True


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(f"{settings.session_secret}:{raw_token}".encode("utf-8")).hexdigest()


def create_session_cookie(db: Session, user: User, response: Response) -> str:
    """Create a persistent DB session with automatic expiration and attach an HttpOnly SameSite=Lax cookie."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours)

    db_session = UserSession(
        token_hash=token_hash,
        user_id=user.id,
        expires_at=expires_at,
    )
    db.add(db_session)
    db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    return raw_token


def clear_session_cookie(db: Session, raw_token: Optional[str], response: Response) -> None:
    """Revoke session token in database and clear browser cookie."""
    if raw_token:
        token_hash = _hash_token(raw_token)
        db.query(UserSession).filter(UserSession.token_hash == token_hash).delete()
        db.commit()
    response.delete_cookie(key=settings.session_cookie_name, path="/")


def get_optional_user(
    db: Session = Depends(get_db),
    session_token: Optional[str] = Cookie(default=None, alias=settings.session_cookie_name),
) -> Optional[User]:
    """Return the authenticated User if a valid, non-expired session cookie is present."""
    if not session_token:
        return None
    token_hash = _hash_token(session_token)
    record = db.get(UserSession, token_hash)
    if record is None:
        return None

    now = datetime.now(timezone.utc)
    expires = record.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < now:
        db.delete(record)
        db.commit()
        return None
    return db.get(User, record.user_id)


def require_user(user: Optional[User] = Depends(get_optional_user)) -> User:
    """FastAPI dependency enforcing authenticated access."""
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to access this resource.")
    return user


def require_role(*allowed_roles: str) -> Callable[..., User]:
    """RBAC dependency restricting endpoints to specific user roles."""

    def _checker(user: User = Depends(require_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions for this action.")
        return user

    return _checker


def ensure_demo_user(db: Session) -> User:
    """Seed a synthetic dummy demo account (Argon2id password + field-level encrypted dummy profile)."""
    existing = db.query(User).filter(User.email == DEMO_EMAIL).first()
    if existing:
        return existing

    user = User(
        id=f"usr_{uuid.uuid4().hex[:12]}",
        email=DEMO_EMAIL,
        full_name=DEMO_NAME,
        role="user",
        password_hash=hash_password(DEMO_PASSWORD),
    )
    db.add(user)

    dummy_items = [
        ("full_name", "Full Name", "Jordan M. Ellis", "identity"),
        ("email_address", "Email Address", "jordan.ellis@example.org", "contact"),
        ("phone_number", "Phone Number", "(555) 014-8821", "contact"),
        ("home_address", "Mailing Address", "412 Oakridge Ave, Portland, OR 97205", "contact"),
        ("date_of_birth", "Date of Birth", "1991-04-18", "identity"),
    ]
    for key, label, val, cat in dummy_items:
        db.add(
            SavedProfileItem(
                id=f"prf_{uuid.uuid4().hex[:10]}",
                user_id=user.id,
                field_key=key,
                label=label,
                value=encrypt_field_value(val, aad=f"profile:{user.id}:{key}"),
                category=cat,
            )
        )
    db.commit()
    db.refresh(user)
    return user
