"""Public website, customer booking, waitlist reminders and cancellation routes."""

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, url_for

import db
from security import normalize_mobile, parse_date, valid_mobile, valid_name, verify_cancel_token
from services import bookings, notifications, slots
from services.timeutil import club_today

bp = Blueprint("public", __name__)


@bp.route("/")
def home():
    notifications.expire_old_reminders()
    return render_template("index.html")


def _booking_page_context(day=None, preselect_hour=None, form_error=None, form_values=None):
    day = day or club_today()
    if day < club_today():
        day = club_today()
    return {
        "active_page": "booking",
        "selected_date": day,
        "day_status": slots.get_day_status(day),
        "month_info": slots.get_month_availability(day.year, day.month),
        "preselect_hour": preselect_hour if preselect_hour in slots.ALL_HOURS else None,
        "calendar_year": day.year,
        "calendar_month": day.month,
        "max_players": current_app.config["MAX_PLAYERS"],
        "form_error": form_error,
        "form_values": form_values,
    }


@bp.route("/booking")
def booking_page():
    notifications.expire_old_reminders()
    day = parse_date(request.args.get("date", "")) or club_today()
    return render_template("booking.html", **_booking_page_context(
        day=day, preselect_hour=request.args.get("hour", type=int)
    ))


@bp.route("/api/slots")
def api_slots():
    day = parse_date(request.args.get("date", ""))
    if not day:
        return jsonify(error="Invalid date. Use YYYY-MM-DD."), 400
    notifications.expire_old_reminders()
    return jsonify(slots.get_day_status(day))


@bp.route("/api/calendar")
def api_calendar():
    year = request.args.get("year", type=int)
    month = request.args.get("month", type=int)
    today = club_today()
    if not year or not month or not (1 <= month <= 12) or not (today.year <= year <= today.year + 1):
        return jsonify(error="Invalid calendar month."), 400
    return jsonify(slots.get_month_availability(year, month))


@bp.route("/booking/confirm", methods=["POST"])
def confirm_booking():
    day = parse_date(request.form.get("booking_date", "")) or club_today()
    player_names = [p.strip() for p in request.form.getlist("player_names") if p.strip()]
    try:
        booking = bookings.create_booking(
            {
                "booking_date": request.form.get("booking_date"),
                "hours": request.form.getlist("hours"),
                "full_name": player_names[0] if player_names else "",
                "players": player_names,
                "whatsapp_consent": False,
            },
            source="online",
            max_players=current_app.config["MAX_PLAYERS"],
        )
    except (bookings.BookingError, ValueError) as exc:
        db.get_db().rollback()
        status = 409 if isinstance(exc, bookings.SlotUnavailableError) else 400
        return render_template("booking.html", **_booking_page_context(
            day=day, form_error=str(exc), form_values=request.form
        )), status

    notifications.notify_booking_confirmation(booking)
    return redirect(url_for("public.booking_confirmed",
                            booking_ref=booking["booking_ref"], token=booking["cancel_token"]))


@bp.route("/booking/confirmed/<booking_ref>/<token>")
def booking_confirmed(booking_ref, token):
    booking = bookings.get_booking_by_ref(booking_ref)
    if not booking or not verify_cancel_token(token, booking["cancel_token_hash"]):
        return render_template("errors/error.html", code=404, title="Booking Not Found",
                               message="This confirmation link is invalid or has expired."), 404
    return render_template("booking_confirmed.html", booking=booking, token=token)


@bp.route("/api/reminders", methods=["POST"])
def api_reminder():
    payload = request.get_json(silent=True) or {}
    day = parse_date(payload.get("date", ""))
    hour = payload.get("hour")
    name = (payload.get("name") or "").strip()
    mobile = payload.get("mobile") or ""
    consent = payload.get("whatsapp_consent") in (True, "1", "on", "true", 1)
    if not day or day < club_today():
        return jsonify(error="Please choose a valid upcoming date."), 400
    if hour not in slots.ALL_HOURS:
        return jsonify(error="Invalid time slot."), 400
    if not valid_name(name):
        return jsonify(error="Please enter your full name."), 400
    if not valid_mobile(mobile):
        return jsonify(error="Please enter a valid 10-digit WhatsApp mobile number."), 400
    if not consent:
        return jsonify(error="WhatsApp consent is required to notify you when the slot opens."), 400
    result = notifications.create_reminder(day, hour, name, normalize_mobile(mobile), consent)
    if result == "duplicate":
        return jsonify(message="You are already on the alert list for this slot."), 200
    if result == "unavailable":
        return jsonify(error="This slot is no longer booked, so no reminder is needed. Check live availability!"), 409
    return jsonify(message="You're on the list! We'll message you on WhatsApp if this slot becomes available."), 201


SW_JS = """self.addEventListener("install", (event) => {
  self.skipWaiting();
});
self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});
self.addEventListener("fetch", (event) => {
  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request))
  );
});
self.addEventListener("push", (event) => {
  const options = {
    body: "You have a new notification from Cue Master Snooker Academy.",
    icon: "/static/images/logo.jpeg",
    badge: "/static/images/logo.jpeg",
    vibrate: [100, 50, 100],
    requireInteraction: false,
    data: {},
    actions: [
      { action: "open", title: "View Bookings" },
      { action: "close", title: "Dismiss" },
    ],
  };
  if (event.data) {
    try {
      const payload = event.data.json();
      options.body = payload.body || options.body;
      options.title = payload.title || "Cue Master Snooker Academy";
      options.data = payload;
      options.requireInteraction = payload.requireInteraction || false;
      if (payload.url) {
        options.data.url = payload.url;
      }
    } catch (e) {
      options.body = event.data.text() || options.body;
    }
  }
  event.waitUntil(
    self.registration.showNotification(options.title || "Cue Master Snooker Academy", options)
  );
});
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = event.notification.data || {};
  const url = data.url || "/owner/dashboard";
  if (event.action === "close") {
    return;
  }
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if (client.url.includes(self.location.origin)) {
          client.focus();
          client.postMessage({ type: "NAVIGATE", url });
          return;
        }
      }
      return self.clients.openWindow(url);
    })
  );
});
"""

@bp.route("/service-worker.js")
def service_worker():
    """Serve the service worker from root scope so it can control all pages."""
    return SW_JS, 200, {"Content-Type": "application/javascript", "Service-Worker-Allowed": "/"}


@bp.route("/cancel/<booking_ref>/<token>", methods=["GET", "POST"])
def cancel_booking_page(booking_ref, token):
    booking = bookings.get_booking_by_ref(booking_ref)
    if not booking or not verify_cancel_token(token, booking["cancel_token_hash"]):
        return render_template("errors/error.html", code=404, title="Invalid Cancellation Link",
                               message="This private cancellation link is invalid. Please use the link from your booking confirmation."), 404
    allowed, reason = bookings.can_cancel_booking(booking)
    if request.method == "POST":
        try:
            cancelled = bookings.cancel_booking(booking_ref, raw_token=token,
                                                reason=request.form.get("reason", ""))
            return render_template("cancel.html", booking=cancelled, token=token,
                                   cancelled=True, reminders_sent=cancelled.get("reminders_sent", 0),
                                   allowed=True, reason="")
        except bookings.BookingError as exc:
            return render_template("cancel.html", booking=booking, token=token,
                                   cancelled=False, allowed=False, reason=str(exc)), 400
    return render_template("cancel.html", booking=booking, token=token,
                           cancelled=False, allowed=allowed, reason=reason)
