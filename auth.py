"""
Sara Express LLC - Driver Settlement Software
Authentication & Security Utilities:
- Session tokens with HMAC-SHA256 signatures and expiration.
- CSRF token generation and validation.
- Role-based authorization helpers (Admin vs Settlement Staff).
"""

import hmac
import hashlib
import time
import secrets
from typing import Optional, Dict

SECRET_KEY = "sara_express_settlement_secret_production_key_2026_salt"

def create_session_token(user_id: int, username: str, role: str) -> str:
    """
    Format: user_id:username:role:timestamp:nonce:signature
    """
    ts = str(int(time.time()))
    nonce = secrets.token_hex(8)
    payload = f"{user_id}:{username}:{role}:{ts}:{nonce}"
    sig = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"

def verify_session_token(token: str, max_age_seconds: int = 86400) -> Optional[Dict]:
    try:
        parts = token.split(":")
        if len(parts) != 6:
            return None
        user_id, username, role, ts_str, nonce, sig = parts
        payload = f"{user_id}:{username}:{role}:{ts_str}:{nonce}"
        expected_sig = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        ts = int(ts_str)
        if time.time() - ts > max_age_seconds:
            return None
        return {
            "id": int(user_id),
            "username": username,
            "role": role
        }
    except Exception:
        return None

def generate_csrf_token(session_token: str) -> str:
    """
    Derives a session-bound CSRF token.
    """
    return hmac.new(SECRET_KEY.encode(), f"csrf:{session_token}".encode(), hashlib.sha256).hexdigest()

def verify_csrf_token(csrf_token: str, session_token: str) -> bool:
    if not csrf_token or not session_token:
        return False
    expected = generate_csrf_token(session_token)
    return hmac.compare_digest(csrf_token, expected)
