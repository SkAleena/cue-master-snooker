"""MySQL connection management and transaction helpers."""

from contextlib import contextmanager

import pymysql
import pymysql.cursors
from flask import current_app, g, has_app_context

from config import Config


class DuplicateSlotError(Exception):
    """Raised when a (date, hour) slot is already reserved."""


class DatabaseError(Exception):
    """Friendly wrapper for database failures."""


def _cfg(cfg, key, default=None):
    return cfg.get(key, default) if isinstance(cfg, dict) else getattr(cfg, key, default)


def connect(config=None):
    """Open a standalone MySQL connection (also used by setup/CLI scripts)."""
    cfg = config or (current_app.config if has_app_context() else Config())
    return pymysql.connect(
        host=_cfg(cfg, "DB_HOST", "127.0.0.1"),
        port=int(_cfg(cfg, "DB_PORT", 3306)),
        user=_cfg(cfg, "DB_USER", "root"),
        password=_cfg(cfg, "DB_PASSWORD", ""),
        database=_cfg(cfg, "DB_NAME", "cue_master_snooker"),
        charset=_cfg(cfg, "DB_CHARSET", "utf8mb4"),
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
        ssl_verify_cert=False if _cfg(cfg, "DB_SSL", False) else None,
        ssl_verify_identity=False if _cfg(cfg, "DB_SSL", False) else None,
    )


def get_db():
    """Return the MySQL connection for the current request context."""
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_all(sql, params=None, db=None):
    conn = db or get_db()
    with conn.cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchall()


def query_one(sql, params=None, db=None):
    conn = db or get_db()
    with conn.cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchone()


def execute(sql, params=None, db=None):
    conn = db or get_db()
    with conn.cursor() as cur:
        cur.execute(sql, params or ())
        return cur.lastrowid


def _is_duplicate_slot_error(exc):
    if isinstance(exc, pymysql.err.IntegrityError):
        code, message = exc.args[0], str(exc.args[1]) if len(exc.args) > 1 else ""
        return code == 1062 and ("uq_date_hour" in message or "booking_slots" in message)
    return False


@contextmanager
def transaction(serialize=True):
    """Transactional unit of work.

    With ``serialize=True`` (default), an exclusive row lock on the admin row
    serializes all writes to the single snooker table. Combined with the
    UNIQUE(date, hour) constraint on ``booking_slots``, this guarantees that
    two simultaneous customers can never reserve the same hour.
    """
    conn = get_db()
    if serialize:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM admin ORDER BY id ASC LIMIT 1 FOR UPDATE")
    try:
        yield conn
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if _is_duplicate_slot_error(exc):
            raise DuplicateSlotError("That time slot was just booked by another customer.") from exc
        if isinstance(exc, pymysql.err.IntegrityError):
            raise DatabaseError("The submitted data conflicts with an existing record.") from exc
        raise


def run_schema(conn):
    """Execute schema.sql's CREATE TABLE statements against the connected database.

    CREATE DATABASE / USE statements are skipped so this works with managed MySQL
    services (Railway, PlanetScale, Aiven) where the database name is assigned.
    """
    from pathlib import Path
    from config import BASE_DIR

    sql = (BASE_DIR / "schema.sql").read_text(encoding="utf-8")
    sql = "\n".join(ln for ln in sql.splitlines() if not ln.lstrip().startswith("--"))
    with conn.cursor() as cur:
        for statement in sql.split(";"):
            clean = statement.strip()
            upper = clean.upper()
            if not clean or upper.startswith("CREATE DATABASE") or upper.startswith("USE "):
                continue
            cur.execute(clean)
    conn.commit()


def ensure_owner(conn, username: str, password: str, full_name: str = "Club Owner"):
    """Create the first owner account if no admin exists (used on first deploy)."""
    from security import hash_password

    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM admin")
        if cur.fetchone()["n"] > 0:
            return False
        if not username or not password:
            return False
        cur.execute(
            """INSERT INTO admin (username, full_name, password_hash, role, is_active)
               VALUES (%s, %s, %s, 'owner', 1)""",
            (username, full_name, hash_password(password)),
        )
    conn.commit()
    return True


def init_app(app):
    app.teardown_appcontext(close_db)
