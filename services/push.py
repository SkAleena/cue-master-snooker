"""Web Push notification service using the Push API + VAPID authentication.

Subscription data is stored in MySQL (push_subscriptions table) and messages are
delivered via the pywebpush library.  VAPID keys must be generated once and set
in .env (see README for generation command).
"""

import json
import logging
from typing import Optional

from flask import current_app

try:
    from pywebpush import WebPushException, webpush
except ImportError:  # pragma: no cover - pywebpush is optional at import time
    WebPushException = Exception  # type: ignore

    def webpush(*args, **kwargs):  # type: ignore[no-redef]
        raise RuntimeError("pywebpush is not installed")

from db import execute, query_all, query_one

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    """Push notifications must be explicitly enabled in .env."""
    return bool(current_app.config.get("PUSH_ENABLED", False)) if current_app else False


def vapid_available() -> bool:
    """True when VAPID public/private keys are configured."""
    cfg = current_app.config if current_app else None
    if not cfg:
        return False
    return bool(cfg.get("VAPID_PUBLIC_KEY")) and bool(cfg.get("VAPID_PRIVATE_KEY"))


def save_subscription(admin_id: int, endpoint: str, p256dh: str, auth: str,
                      device_name: Optional[str] = None,
                      user_agent: Optional[str] = None) -> int:
    """Upsert a push subscription for the given admin. Returns the row id."""
    with current_app.app_context():
        # Deactivate any existing subscription with same endpoint for this admin.
        execute(
            "UPDATE push_subscriptions SET is_active = 0 WHERE admin_id = %s AND endpoint = %s",
            (admin_id, endpoint),
        )
        from db import get_db
        get_db().commit()

        with current_app.app_context():
            new_id = execute(
                """INSERT INTO push_subscriptions
                   (admin_id, endpoint, p256dh, auth, device_name, user_agent)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (admin_id, endpoint, p256dh, auth, device_name, user_agent),
            )
            get_db().commit()
            return new_id


def remove_subscription(admin_id: int, subscription_id: int) -> bool:
    """Mark a subscription inactive."""
    with current_app.app_context():
        execute(
            "UPDATE push_subscriptions SET is_active = 0 WHERE id = %s AND admin_id = %s",
            (subscription_id, admin_id),
        )
        from db import get_db
        get_db().commit()
        return True


def list_subscriptions(admin_id: int) -> list[dict]:
    """Return active push subscriptions for an admin."""
    with current_app.app_context():
        rows = query_all(
            """SELECT id, endpoint, p256dh, auth, device_name, user_agent,
                      created_at, updated_at
               FROM push_subscriptions
               WHERE admin_id = %s AND is_active = 1
               ORDER BY created_at DESC""",
            (admin_id,),
        )
        return rows


def _vapid_claims() -> dict:
    return {"sub": current_app.config["VAPID_SUBJECT"]}


def send_to_subscription(subscription: dict, payload: dict) -> bool:
    """Send one push message to a single subscription endpoint."""
    if not vapid_available():
        logger.warning("VAPID keys not configured; cannot send push.")
        return False

    subscription_info = {
        "endpoint": subscription["endpoint"],
        "keys": {
            "p256dh": subscription["p256dh"],
            "auth": subscription["auth"],
        },
    }

    try:
        webpush(
            subscription_info,
            data=json.dumps(payload),
            vapid_private_key=current_app.config["VAPID_PRIVATE_KEY"],
            vapid_public_key=current_app.config["VAPID_PUBLIC_KEY"],
            vapid_claims=_vapid_claims(),
            ttl=86400,
        )
        return True
    except WebPushException as exc:
        logger.warning("Push failed for %s: %s", subscription["endpoint"][:60], exc)
        # 410 Gone = subscription expired; mark inactive.
        if exc.response and exc.response.status_code in (410, 404):
            from db import execute as _exec, get_db as _get_db

            _exec(
                "UPDATE push_subscriptions SET is_active = 0 WHERE endpoint = %s",
                (subscription["endpoint"],),
            )
            _get_db().commit()
        return False
    except Exception as exc:  # pragma: no cover - network / unexpected
        logger.exception("Unexpected push error: %s", exc)
        return False


def send_to_all_admin(admin_id: int, payload: dict) -> int:
    """Send a push message to all active subscriptions of an admin.

    Returns the number of successful deliveries.
    """
    if not vapid_available():
        return 0
    subs = list_subscriptions(admin_id)
    sent = 0
    for sub in subs:
        if send_to_subscription(sub, payload):
            sent += 1
    return sent


def _booking_payload(booking: dict, notification_type: str,
                     title: str, body: str, url: str) -> dict:
    return {
        "type": notification_type,
        "title": title,
        "body": body,
        "url": url,
        "booking_ref": booking.get("booking_ref"),
        "booking_date": str(booking.get("booking_date", "")),
        "start_hour": booking.get("start_hour"),
        "end_hour": booking.get("end_hour"),
        "customer": booking.get("full_name"),
        "players": booking.get("player_names", []),
        "amount": booking.get("total_amount"),
        "payment_status": booking.get("payment_status", "UNPAID"),
        "timestamp": __import__("datetime").datetime.now().isoformat(),
    }


def notify_owner_booking(booking: dict) -> int:
    """Notify owner about a new booking via push."""
    if not is_enabled():
        return 0
    cfg = current_app.config
    date_str = booking["booking_date"].strftime("%a, %d %b") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    time_str = f"{booking['start_hour']}:00 – {booking['end_hour'] - 1}:00 {'' if booking['start_hour'] < 12 else 'PM'}"
    # Build simple 12-hour labels
    def _label(h):
        suf = "AM" if h < 12 else "PM"
        hh = h % 12 or 12
        return f"{hh}:00 {suf}"
    time_str = f"{_label(int(booking['start_hour']))} – {_label(int(booking['end_hour']) - 1)}"
    players = ", ".join(booking.get("player_names", []))
    payload = _booking_payload(
        booking,
        "PUSH_BOOKING",
        f"🎱 {cfg['CLUB_NAME']}",
        f"New Table Booking\nCustomer: {booking['full_name']}\nID: {booking['booking_ref']}\n"
        f"Date: {date_str}\nTime: {time_str}\nPlayers: {players}\nAmount: ₹{booking['total_amount']:,} (Pay at club)",
        f"{cfg['BASE_URL']}/owner/bookings",
    )
    return send_to_all_admin(int(booking.get("created_by") or 1), payload)


def notify_owner_cancellation(booking: dict) -> int:
    """Notify owner about a cancelled booking via push."""
    if not is_enabled():
        return 0
    cfg = current_app.config
    date_str = booking["booking_date"].strftime("%a, %d %b") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    def _label(h):
        suf = "AM" if h < 12 else "PM"
        hh = h % 12 or 12
        return f"{hh}:00 {suf}"
    time_str = f"{_label(int(booking['start_hour']))} – {_label(int(booking['end_hour']) - 1)}"
    payload = _booking_payload(
        booking,
        "PUSH_CANCELLATION",
        f"🎱 {cfg['CLUB_NAME']}",
        f"Booking Cancelled\nCustomer: {booking['full_name']}\nID: {booking['booking_ref']}\n"
        f"Date: {date_str}\nTime: {time_str}\nReason: {booking.get('cancellation_reason') or 'Not specified'}",
        f"{cfg['BASE_URL']}/owner/bookings",
    )
    return send_to_all_admin(int(booking.get("created_by") or 1), payload)


def notify_owner_modification(booking: dict, old_details: str = "") -> int:
    """Notify owner about a modified booking via push."""
    if not is_enabled():
        return 0
    cfg = current_app.config
    date_str = booking["booking_date"].strftime("%a, %d %b") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    def _label(h):
        suf = "AM" if h < 12 else "PM"
        hh = h % 12 or 12
        return f"{hh}:00 {suf}"
    time_str = f"{_label(int(booking['start_hour']))} – {_label(int(booking['end_hour']) - 1)}"
    players = ", ".join(booking.get("player_names", []))
    payload = _booking_payload(
        booking,
        "PUSH_MODIFICATION",
        f"🎱 {cfg['CLUB_NAME']}",
        f"Booking Modified\nCustomer: {booking['full_name']}\nID: {booking['booking_ref']}\n"
        f"Date: {date_str}\nTime: {time_str}\nPlayers: {players}\nAmount: ₹{booking['total_amount']:,}",
        f"{cfg['BASE_URL']}/owner/bookings",
    )
    return send_to_all_admin(int(booking.get("created_by") or 1), payload)


def send_test_push(admin_id: int) -> bool:
    """Send a test push notification to all of an admin's devices."""
    if not is_enabled() or not vapid_available():
        return False
    payload = {
        "type": "PUSH_TEST",
        "title": f"🎱 {current_app.config['CLUB_NAME']}",
        "body": "Push notifications are working!",
        "url": f"{current_app.config['BASE_URL']}/owner/dashboard",
        "timestamp": __import__("datetime").datetime.now().isoformat(),
    }
    return send_to_all_admin(admin_id, payload) > 0
