"""Cue Master Snooker Academy - Flask application entry point."""

import os
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template

import db
from config import BASE_DIR, Config
from security import csrf_token, enforce_csrf, pretty_mobile
from services import notifications
from services.slots import hour_label, slot_label
from services.timeutil import club_today


def create_app(config_object=None):
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_object or Config)

    if config_object is None and not Config.SECRET_KEY_FROM_ENV:
        app.logger.warning("SECRET_KEY is not set in .env; using an ephemeral key (sessions reset on restart).")

    Path(app.config["BACKUP_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["EXPORT_DIR"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    if app.config.get("AUTO_INIT_DB"):
        conn = db.connect()
        try:
            db.run_schema(conn)
            import os

            created = db.ensure_owner(
                conn,
                os.getenv("OWNER_USERNAME", "owner"),
                os.getenv("OWNER_PASSWORD", ""),
                os.getenv("OWNER_FULL_NAME", "Club Owner"),
            )
            if created:
                app.logger.info("Created initial owner account from environment variables.")
        finally:
            conn.close()

    app.before_request(enforce_csrf)

    from routes import admin, public, webhooks

    app.register_blueprint(public.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(webhooks.bp)

    @app.context_processor
    def inject_globals():
        logo = None
        for name in ("club_logo.png", "club_logo.jpg", "club_logo.jpeg", "club_logo.webp",
                     "logo.png", "logo.jpg", "logo.jpeg", "logo.webp"):
            if (app.config["UPLOAD_FOLDER"] / name).exists():
                logo = f"/static/images/{name}"
                break
        return {
            "club": {
                "name": app.config["CLUB_NAME"],
                "phone": app.config["CLUB_PHONE"],
                "email": app.config["CLUB_EMAIL"],
                "address": app.config["CLUB_ADDRESS"],
                "hours": app.config["CLUB_HOURS"],
                "rate": app.config["HOURLY_RATE_INR"],
                "owner_name": app.config["OWNER_NAME"],
                "owner_phone": app.config["OWNER_PHONE"],
                "owner_email": app.config["OWNER_EMAIL"],
                "open_hour": app.config["OPEN_HOUR"],
                "close_hour": app.config["CLOSE_HOUR"],
                "max_players": app.config["MAX_PLAYERS"],
                "whatsapp_mode": app.config["WHATSAPP_MODE"],
            },
            "logo_url": logo,
            "now": datetime.now(),
            "today": club_today(),
            "csrf_token": csrf_token,
            "slot_label": slot_label,
            "hour_label": hour_label,
            "pretty_mobile": pretty_mobile,
            "max_players": app.config["MAX_PLAYERS"],
            "tagline_lines": [
                _title_words(part)
                for part in (app.config["CLUB_TAGLINE"].split("|") + [""])[:2]
            ],
        }

    @app.errorhandler(400)
    def bad_request(error):
        if request_wants_json():
            return jsonify(error=str(error.description)), 400
        return render_template("errors/error.html", code=400, title="Bad Request",
                               message=str(error.description) or "Please refresh the page and try again."), 400

    @app.errorhandler(404)
    def not_found(error):
        if request_wants_json():
            return jsonify(error="Not found"), 404
        return render_template("errors/error.html", code=404, title="Page Not Found",
                               message="The page you are looking for does not exist."), 404

    @app.errorhandler(500)
    def server_error(error):
        app.logger.exception("Unhandled server error")
        if request_wants_json():
            return jsonify(error="An internal error occurred. Please try again."), 500
        return render_template("errors/error.html", code=500, title="Something Went Wrong",
                               message="We hit an unexpected issue. Please try again shortly."), 500

    @app.cli.command("seed-demo")
    def seed_demo_command():
        """Insert fictional development sample data."""
        from seed import seed_demo_data

        seed_demo_data()

    @app.cli.command("clear-demo")
    def clear_demo_command():
        """Remove all fictional sample data."""
        from seed import clear_demo_data

        clear_demo_data()

    return app


def _title_words(text: str) -> str:
    """Capitalize the first letter of each word (spaces or dots separate words)."""
    import re

    return re.sub(r"(^|[\s.])([a-z])", lambda m: m.group(1) + m.group(2).upper(), text.strip())


def request_wants_json():
    from flask import request

    return request.is_json or request.path.startswith("/api/") or "application/json" in request.headers.get("Accept", "")


if __name__ == "__main__":
    application = create_app()
    application.run(
        host=application.config["HOST"],
        port=application.config["PORT"],
        debug=application.config["DEBUG"],
    )
