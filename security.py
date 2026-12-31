"""Security helpers: CSRF, password hashing, cancellation tokens, input validation."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime
from functools import wraps

from flask import abort, flash, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

MOBILE_RE = re.compile(r"^[+]?[\d\s\-()]{8,20}$")
NAME_RE = re.compile(r"^[\w\s.'\-]{2,120}$", re.UNICODE)
MAX_LOGIN_ATTEMPTS = 6
LOGIN_WINDOW_SECONDS = 300
_login_attempts = {}  # ip -> (count, first_attempt_timestamp)


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="scrypt")


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return check_password_hash(password_hash, password)
    except (ValueError, TypeError):
        return False


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def validate_csrf() -> bool:
    sent = request.headers.get("X-CSRFToken") or request.form.get("csrf_token") or ""
    expected = session.get("csrf_token", "")
    return bool(expected) and hmac.compare_digest(str(sent), str(expected))


def enforce_csrf():
    """Flask before_request hook for all unsafe HTTP methods."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if not validate_csrf():
            if request.is_json or request.path.startswith("/api/"):
                return {"error": "Invalid or expired CSRF token. Please refresh the page."}, 400
            abort(400, "Invalid or expired security token. Please refresh the page and try again.")
    return None


def generate_cancel_token() -> tuple[str, str]:
    """Return (raw_token, sha256_hash). Only the hash is stored in the database."""
    raw = secrets.token_urlsafe(32)
    return raw, hashlib.sha256(raw.encode("utf-8")).hexdigest()


def verify_cancel_token(raw_token: str, stored_hash: str) -> bool:
    if not raw_token or not stored_hash:
        return False
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, stored_hash)


def normalize_mobile(raw: str) -> str:
    """Normalize to E.164-like digit string (Indian 10-digit numbers get 91 prefix)."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10:
        digits = "91" + digits
    return digits


def pretty_mobile(digits: str) -> str:
    if not digits or digits.startswith("NA-"):
        return "—"
    if digits.startswith("91") and len(digits) == 12:
        return f"+91 {digits[2:6]} {digits[6:]}"
    return "+" + digits


def valid_name(value: str) -> bool:
    return bool(value and NAME_RE.match(value.strip()))


def valid_mobile(value: str) -> bool:
    digits = normalize_mobile(value)
    return 10 <= len(digits) <= 15


def check_login_rate_limit(ip: str) -> tuple[bool, int]:
    import time

    now = time.time()
    count, started = _login_attempts.get(ip, (0, now))
    if now - started > LOGIN_WINDOW_SECONDS:
        count, started = 0, now
    if count >= MAX_LOGIN_ATTEMPTS:
        return False, int(LOGIN_WINDOW_SECONDS - (now - started))
    return True, 0


def record_login_failure(ip: str):
    import time

    now = time.time()
    count, started = _login_attempts.get(ip, (0, now))
    if now - started > LOGIN_WINDOW_SECONDS:
        count, started = 0, now
    _login_attempts[ip] = (count + 1, started)


def clear_login_failures(ip: str):
    _login_attempts.pop(ip, None)


def owner_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            flash("Please sign in to access the owner dashboard.", "warning")
            return redirect(url_for("admin.login", next=request.path))
        return view(*args, **kwargs)

    return wrapper


def parse_date(value: str):
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError, TypeError):
        return None
