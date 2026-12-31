"""Interactive MySQL setup for Cue Master Snooker Academy.

Creates the database, an application user, all 9 InnoDB tables, and the first
owner account. Passwords are entered securely via getpass - never on the command
line and never stored in source code.

Examples:
    python setup_db.py                 # full interactive setup
    python setup_db.py --seed          # also insert fictional sample data
    python setup_db.py --skip-user     # DB/user already exist, just schema + owner
    python setup_db.py --clear-demo    # delete fictional sample data
"""

import argparse
import getpass
import os
import re
import sys
from datetime import date
from pathlib import Path

import pymysql
import pymysql.cursors

from config import BASE_DIR
from security import hash_password

SCHEMA_FILE = BASE_DIR / "schema.sql"


def _question(prompt, default=""):
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or default


def _create_database_and_user(root_conn, db_name, db_user, db_password, create_user=True):
    cur = root_conn.cursor()
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    if create_user and db_user != "root":
        cur.execute(f"CREATE USER IF NOT EXISTS '{db_user}'@'localhost' IDENTIFIED BY %s", (db_password,))
        cur.execute(f"CREATE USER IF NOT EXISTS '{db_user}'@'127.0.0.1' IDENTIFIED BY %s", (db_password,))
        cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE ON `{db_name}`.* TO '{db_user}'@'localhost'")
        cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE ON `{db_name}`.* TO '{db_user}'@'127.0.0.1'")
        cur.execute("FLUSH PRIVILEGES")
    cur.close()
    root_conn.commit()


def _run_schema(root_conn, db_name):
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    # Replace the hardcoded database name in schema.sql with the chosen name.
    sql = sql.replace("`cue_master_snooker`", f"`{re.sub(r'[^A-Za-z0-9_]', '', db_name)}`")
    # Remove full-line comments first (some contain semicolons), then split statements.
    sql = "\n".join(ln for ln in sql.splitlines() if not ln.lstrip().startswith("--"))
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    cur = root_conn.cursor()
    for statement in statements:
        cur.execute(statement)
    cur.close()
    root_conn.commit()


def _ensure_owner(conn, username, full_name, password):
    cur = conn.cursor(pymysql.cursors.DictCursor)
    cur.execute("SELECT id FROM admin WHERE username = %s", (username,))
    if cur.fetchone():
        print(f"Owner account '{username}' already exists.")
        return
    cur.execute(
        """INSERT INTO admin (username, full_name, password_hash, role, is_active)
           VALUES (%s, %s, %s, 'owner', 1)""",
        (username, full_name, hash_password(password)),
    )
    conn.commit()
    print(f"Created owner account '{username}' (password hashed with scrypt).")


def _write_env(db_name, db_user, db_password, db_host, db_port, owner_username, owner_password):
    env_path = BASE_DIR / ".env"
    example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
    text = example
    replacements = {
        "SECRET_KEY=replace-with-a-long-random-secret-key": f"SECRET_KEY={os.urandom(32).hex()}",
        "DB_HOST=127.0.0.1": f"DB_HOST={db_host}",
        "DB_PORT=3306": f"DB_PORT={db_port}",
        "DB_NAME=cue_master_snooker": f"DB_NAME={db_name}",
        "DB_USER=cue_master": f"DB_USER={db_user}",
        "DB_PASSWORD=replace-with-strong-db-password": f"DB_PASSWORD={db_password}",
        "OWNER_USERNAME=owner": f"OWNER_USERNAME={owner_username}",
        "OWNER_PASSWORD=change-this-strong-owner-password": f"OWNER_PASSWORD={owner_password}",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    env_path.write_text(text, encoding="utf-8")
    print(f"Wrote configuration to {env_path} (kept private by .gitignore).")


def main():
    parser = argparse.ArgumentParser(description="Set up the MySQL database for Cue Master Snooker Academy")
    parser.add_argument("--seed", action="store_true", help="Insert fictional development sample data")
    parser.add_argument("--skip-user", action="store_true", help="Do not create a MySQL user; use root directly")
    parser.add_argument("--clear-demo", action="store_true", help="Remove fictional sample data")
    args = parser.parse_args()

    if args.clear_demo:
        from seed import clear_demo_data

        clear_demo_data()
        return

    print("=" * 68)
    print("  Cue Master Snooker Academy - MySQL Database Setup")
    print("=" * 68)
    db_host = _question("MySQL host", "127.0.0.1")
    db_port = int(_question("MySQL port", "3306"))
    root_user = _question("MySQL administrator user (with CREATE USER rights)", "root")
    root_password = getpass.getpass("MySQL administrator password: ")
    db_name = _question("Application database name", "cue_master_snooker")
    db_user = _question("Application DB username", "cue_master")
    db_password = getpass.getpass("Application DB password (min 8 chars): ")
    if len(db_password) < 8:
        print("ERROR: please choose a password of at least 8 characters.", file=sys.stderr)
        sys.exit(1)
    owner_username = _question("Owner login username", "owner")
    owner_full_name = _question("Owner display name", "Club Owner")
    while True:
        owner_password = getpass.getpass("Owner dashboard password (min 10 chars): ")
        if len(owner_password) >= 10:
            break
        print("Password must be at least 10 characters.")

    print("\nConnecting to MySQL...")
    try:
        root_conn = pymysql.connect(
            host=db_host, port=db_port, user=root_user, password=root_password,
            charset="utf8mb4", autocommit=False, client_flag=0,
        )
    except pymysql.Error as exc:
        print(f"Could not connect to MySQL: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        _create_database_and_user(root_conn, db_name, db_user, db_password, create_user=not args.skip_user)
        _run_schema(root_conn, db_name)
        print(f"Database '{db_name}' and all tables are ready.")
    finally:
        root_conn.close()

    app_user = "root" if args.skip_user else db_user
    app_pass = root_password if args.skip_user else db_password
    conn = pymysql.connect(
        host=db_host, port=db_port, user=app_user, password=app_pass,
        database=db_name, charset="utf8mb4", autocommit=False,
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        _ensure_owner(conn, owner_username, owner_full_name, owner_password)
    finally:
        conn.close()

    _write_env(db_name, app_user if args.skip_user else db_user, db_password,
               db_host, db_port, owner_username, owner_password)

    if args.seed:
        from seed import seed_demo_data

        seed_demo_data()

    print("\nSetup complete! Start the website with:  python app.py")
    print("Then open: http://127.0.0.1:5000")
    print("Owner login: " + owner_username)


if __name__ == "__main__":
    main()
