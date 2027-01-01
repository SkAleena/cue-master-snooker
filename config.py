"""Application configuration loaded from environment variables / .env."""

import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _mysql_url_parts():
    """Parse mysql://user:pass@host:port/dbname from MYSQL_URL or DATABASE_URL."""
    from urllib.parse import urlparse

    raw = os.getenv("MYSQL_URL") or os.getenv("DATABASE_URL") or ""
    if not raw.startswith(("mysql://", "mysql+pymysql://", "mysql2://")):
        return {}
    parsed = urlparse(raw.replace("mysql+pymysql://", "mysql://").replace("mysql2://", "mysql://"))
    return {
        "DB_HOST": parsed.hostname,
        "DB_PORT": parsed.port,
        "DB_NAME": parsed.path.lstrip("/"),
        "DB_USER": parsed.username,
        "DB_PASSWORD": parsed.password,
    }


_URL_PARTS = _mysql_url_parts()


def _db(name: str, default: str, railway_name: str = ""):
    return (
        os.getenv(name)
        or (_URL_PARTS.get(name) if _URL_PARTS.get(name) else None)
        or (os.getenv(railway_name) if railway_name else None)
        or default
    )


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    SECRET_KEY_FROM_ENV = bool(os.getenv("SECRET_KEY"))
    DEBUG = os.getenv("FLASK_DEBUG", "1") == "1"
    ENV = os.getenv("FLASK_ENV", "development")
    PERMANENT_SESSION_LIFETIME = timedelta(days=30)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("FLASK_ENV") == "production"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB (logo uploads)

    DB_HOST = _db("DB_HOST", "127.0.0.1", "MYSQL_HOST")
    DB_PORT = int(_db("DB_PORT", "3306", "MYSQL_PORT"))
    DB_NAME = _db("DB_NAME", "cue_master_snooker", "MYSQL_DATABASE")
    DB_USER = _db("DB_USER", "cue_master", "MYSQL_USER")
    DB_PASSWORD = _db("DB_PASSWORD", "", "MYSQL_PASSWORD")
    DB_CHARSET = os.getenv("DB_CHARSET", "utf8mb4")
    DB_SSL = os.getenv("DB_SSL", "1" if os.getenv("VERCEL") else "0") == "1"
    AUTO_INIT_DB = os.getenv("AUTO_INIT_DB", "1" if os.getenv("RAILWAY_ENVIRONMENT") else "0") == "1"

    CLUB_NAME = os.getenv("CLUB_NAME", "Cue Master Snooker Academy")
    CLUB_PHONE = os.getenv("CLUB_PHONE", "+91 90000 00000")
    CLUB_EMAIL = os.getenv("CLUB_EMAIL", "hello@cuemastersnooker.in")
    CLUB_ADDRESS = os.getenv(
        "CLUB_ADDRESS", "12 Green Frame Road, Indiranagar, Bengaluru, Karnataka 560038"
    )
    CLUB_HOURS = os.getenv("CLUB_HOURS", "10:00 AM - 10:00 PM")
    CLUB_TAGLINE = os.getenv("CLUB_TAGLINE", "Learn.Practice.Excel")
    OWNER_NAME = os.getenv("OWNER_NAME", "")
    OWNER_PHONE = os.getenv("OWNER_PHONE", "")
    OWNER_EMAIL = os.getenv("OWNER_EMAIL", "")
    HOURLY_RATE_INR = _int("HOURLY_RATE_INR", 300)
    CLUB_TIMEZONE = os.getenv("CLUB_TIMEZONE", "Asia/Kolkata")
    HOST = os.getenv("HOST", "0.0.0.0" if os.getenv("RAILWAY_ENVIRONMENT") else "127.0.0.1")
    PORT = _int("PORT", 5000)
    _public_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
    BASE_URL = (
        os.getenv("BASE_URL")
        or (f"https://{_public_domain}" if _public_domain else "http://127.0.0.1:5000")
    ).rstrip("/")

    OPEN_HOUR = 10
    CLOSE_HOUR = 22  # exclusive: 12 one-hour slots, 10 AM - 10 PM
    MAX_PLAYERS = 7

    WHATSAPP_ENABLED = os.getenv("WHATSAPP_ENABLED", "0") == "1"
    WHATSAPP_MODE = os.getenv("WHATSAPP_MODE", "development").lower()

    # VAPID keys for Web Push notifications
    VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
    VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
    VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:owner@" + CLUB_NAME.lower().replace(" ", ""))
    PUSH_ENABLED = os.getenv("PUSH_ENABLED", "0") == "1"
    WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v21.0")
    WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
    WHATSAPP_TEMPLATE_NAME = os.getenv("WHATSAPP_TEMPLATE_NAME", "")
    WHATSAPP_TEMPLATE_LANGUAGE = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")
    OWNER_WHATSAPP_NUMBER = os.getenv("OWNER_WHATSAPP_NUMBER", "")

    MYSQLDUMP_PATH = os.getenv("MYSQLDUMP_PATH", "")
    if os.getenv("VERCEL"):
        # Vercel serverless filesystem is read-only; use /tmp for temporary files.
        BACKUP_DIR = Path("/tmp/backups")
        EXPORT_DIR = Path("/tmp/exports")
    else:
        BACKUP_DIR = BASE_DIR / os.getenv("BACKUP_DIR", "backups")
        EXPORT_DIR = BASE_DIR / "exports"

    UPLOAD_FOLDER = BASE_DIR / "static" / "images"
