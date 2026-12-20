import hashlib
import hmac
import secrets
from typing import Optional
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from app.core.config import settings

_secret_key = (
    getattr(settings, "secret_key", None)
    or getattr(settings, "SECRET_KEY", None)
    or "dedup-project-dev-secret-key-2026"
)
SERVER_BOOT_ID = secrets.token_hex(8)
_serializer = URLSafeTimedSerializer(_secret_key, salt="dedup-session-v1")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        parts = password_hash.split("$", 2)
        if len(parts) == 3 and parts[0] == "pbkdf2_sha256":
            _, salt, expected_hex = parts
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
            return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        pass
    return hmac.compare_digest(password, password_hash)


def create_session_token(user_id: int) -> str:
    return _serializer.dumps({"uid": int(user_id), "boot": SERVER_BOOT_ID})


def decode_session_token(token: str) -> Optional[int]:
    if not token:
        return None
    try:
        data = _serializer.loads(token, max_age=86400)
        if data.get("boot") != SERVER_BOOT_ID:
            return None
        uid = data.get("uid")
        return int(uid) if uid is not None else None
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return None
