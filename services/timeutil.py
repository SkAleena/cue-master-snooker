"""Club timezone helpers for cancellation cut-offs and reports."""

from datetime import date, datetime

from flask import current_app

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None


def club_tz():
    name = current_app.config.get("CLUB_TIMEZONE", "Asia/Kolkata") if current_app else "Asia/Kolkata"
    if ZoneInfo:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return None


def club_now() -> datetime:
    tz = club_tz()
    return datetime.now(tz).replace(tzinfo=None) if tz else datetime.now()


def club_today() -> date:
    return club_now().date()
