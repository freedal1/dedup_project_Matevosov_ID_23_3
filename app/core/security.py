from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import User


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000).hex()
    return f"{salt_hex}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt_hex, expected_hex = stored_hash.split("$", 1)
    actual_hex = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000).hex()
    return hmac.compare_digest(actual_hex, expected_hex)


def create_session_token(username: str) -> str:
    sig = hmac.new(settings.session_secret.encode("utf-8"), username.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{username}.{sig}"


def read_session_username(token: Optional[str]) -> Optional[str]:
    if not token or "." not in token:
        return None
    username, sig = token.rsplit(".", 1)
    expected = hmac.new(settings.session_secret.encode("utf-8"), username.encode("utf-8"), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected):
        return username
    return None


def get_current_user(request: Request, db: Session) -> Optional[User]:
    token = request.cookies.get(settings.session_cookie_name)
    username = read_session_username(token)
    if not username:
        return None
    return db.query(User).filter(User.username == username).first()
