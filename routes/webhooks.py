"""WhatsApp Business Cloud API webhook verification & delivery-status logging."""

import hmac

from flask import Blueprint, jsonify, request

import db

bp = Blueprint("webhooks", __name__, url_prefix="/webhooks")


@bp.route("/whatsapp", methods=["GET"])
def verify():
    from flask import current_app

    token = current_app.config.get("WHATSAPP_VERIFY_TOKEN", "")
    mode = request.args.get("hub.mode", "")
    challenge = request.args.get("hub.challenge", "")
    verify_token = request.args.get("hub.verify_token", "")
    if mode == "subscribe" and token and hmac.compare_digest(verify_token, token):
        return challenge, 200
    return "Verification failed", 403


@bp.route("/whatsapp", methods=["POST"])
def status_updates():
    """Accept Meta delivery-status payloads; update notification_logs when an ID matches."""
    payload = request.get_json(silent=True) or {}
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for status in change.get("value", {}).get("statuses", []):
                msg_id = status.get("id")
                state = status.get("status")
                if not msg_id or not state:
                    continue
                new_status = {"delivered": "SENT", "read": "SENT", "failed": "FAILED"}.get(state)
                if new_status:
                    err = (status.get("errors") or [{}])[0].get("title") if state == "failed" else None
                    db.execute(
                        "UPDATE notification_logs SET status = %s, error_message = COALESCE(%s, error_message) WHERE provider_message_id = %s",
                        (new_status, err, msg_id),
                    )
                    db.get_db().commit()
    return jsonify(status="ok"), 200
