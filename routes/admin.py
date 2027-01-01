"""Owner authentication and full administrative dashboard."""

import io
import re
from datetime import datetime

from flask import (Blueprint, Response, current_app, flash, jsonify, redirect, render_template,
                   request, send_file, session, url_for)

import db
from security import (check_login_rate_limit, clear_login_failures, hash_password,
                      owner_required, parse_date, record_login_failure, validate_csrf,
                      verify_password)
from services import bookings, notifications, reports, slots
from services.timeutil import club_today

bp = Blueprint("admin", __name__, url_prefix="/owner")


def _safe_next(target: str) -> str:
    if target and target.startswith("/owner/") and not target.startswith("//"):
        return target
    return url_for("admin.dashboard")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin_id"):
        return redirect(url_for("admin.dashboard"))
    error = None
    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        allowed, wait = check_login_rate_limit(ip)
        if not allowed:
            error = f"Too many failed attempts. Please wait {wait} seconds and try again."
        else:
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            remember = request.form.get("remember") in ("1", "on", "true", "yes")
            admin = db.query_one("SELECT * FROM admin WHERE username = %s AND is_active = 1", (username,))
            if admin and verify_password(admin["password_hash"], password):
                clear_login_failures(ip)
                session.clear()
                session["admin_id"] = admin["id"]
                session["admin_username"] = admin["username"]
                session["admin_name"] = admin["full_name"]
                session["admin_role"] = admin["role"]
                if remember:
                    session.permanent = True
                db.execute("UPDATE admin SET last_login_at = %s WHERE id = %s", (datetime.now(), admin["id"]))
                db.get_db().commit()
                return redirect(_safe_next(request.form.get("next", "")))
            record_login_failure(ip)
            error = "Invalid username or password."
    return render_template("login.html", error=error, next=request.args.get("next", "")), (401 if error else 200)


@bp.route("/logout", methods=["POST"])
@owner_required
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("admin.login"))


@bp.route("/dashboard")
@owner_required
def dashboard():
    data = reports.overview_data()
    return render_template("dashboard/overview.html", data=data, active_page="overview")


@bp.route("/bookings")
@owner_required
def bookings_list():
    filters = {
        "q": request.args.get("q", "").strip(),
        "date": request.args.get("date", "").strip(),
        "status": request.args.get("status", "").strip(),
        "payment_status": request.args.get("payment_status", "").strip(),
    }
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    limit = 30
    rows, total = bookings.search_bookings(filters, limit=limit, offset=(page - 1) * limit)
    return render_template("dashboard/bookings.html", bookings=rows, filters=filters,
                           total=total, page=page, pages=max(1, (total + limit - 1) // limit),
                           active_page="bookings")


@bp.route("/bookings/new", methods=["GET", "POST"])
@owner_required
def booking_create():
    if request.method == "POST":
        try:
            booking = bookings.create_booking(
                {
                    "booking_date": request.form.get("booking_date"),
                    "hours": request.form.getlist("hours"),
                    "full_name": request.form.get("full_name"),
                    "mobile": request.form.get("mobile"),
                    "players": request.form.getlist("player_names"),
                    "whatsapp_consent": request.form.get("whatsapp_consent") in ("1", "on"),
                    "notes": request.form.get("notes", ""),
                },
                source="walkin",
                admin_id=session["admin_id"],
                max_players=current_app.config["MAX_PLAYERS"],
            )
        except (bookings.BookingError, ValueError) as exc:
            db.get_db().rollback()
            flash(str(exc), "danger")
            return render_template("dashboard/booking_form.html", mode="create", editing=None,
                                   selected_date=parse_date(request.form.get("booking_date", "")) or club_today(),
                                   form_values=request.form, active_page="bookings"), 400
        flash(f"Manual booking {booking['booking_ref']} created.", "success")
        return redirect(url_for("admin.bookings_list"))
    return render_template("dashboard/booking_form.html", mode="create", editing=None,
                           selected_date=club_today(), form_values=None, active_page="bookings")


@bp.route("/bookings/<int:booking_id>/edit", methods=["GET", "POST"])
@owner_required
def booking_edit(booking_id):
    existing = bookings.get_booking_by_id(booking_id)
    if not existing:
        flash("Booking not found.", "danger")
        return redirect(url_for("admin.bookings_list"))
    if request.method == "POST":
        try:
            bookings.update_booking(booking_id, {
                "full_name": request.form.get("full_name"),
                "mobile": request.form.get("mobile"),
                "players": request.form.getlist("player_names"),
                "booking_date": request.form.get("booking_date"),
                "hours": request.form.getlist("hours"),
                "whatsapp_consent": request.form.get("whatsapp_consent") in ("1", "on"),
                "notes": request.form.get("notes", ""),
            }, admin_id=session["admin_id"])
            flash(f"Booking {existing['booking_ref']} updated.", "success")
            return redirect(url_for("admin.bookings_list"))
        except (bookings.BookingError, ValueError) as exc:
            db.get_db().rollback()
            flash(str(exc), "danger")
    return render_template("dashboard/booking_form.html", mode="edit", editing=existing,
                           selected_date=existing["booking_date"], form_values=request.form if request.method == "POST" else None,
                           active_page="bookings")


@bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@owner_required
def booking_cancel(booking_id):
    existing = bookings.get_booking_by_id(booking_id)
    if not existing:
        flash("Booking not found.", "danger")
        return redirect(url_for("admin.bookings_list"))
    try:
        cancelled = bookings.cancel_booking(existing["booking_ref"], is_owner=True,
                                            admin_id=session["admin_id"],
                                            reason=request.form.get("reason", "Cancelled by owner"))
        msg = f"Booking {cancelled['booking_ref']} cancelled and slot released."
        if cancelled.get("reminders_sent"):
            msg += f" {cancelled['reminders_sent']} waiting customer(s) notified on WhatsApp."
        flash(msg, "warning")
    except bookings.BookingError as exc:
        db.get_db().rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.bookings_list"))


@bp.route("/bookings/<int:booking_id>/payment", methods=["POST"])
@owner_required
def booking_payment(booking_id):
    try:
        bookings.set_payment_status(
            booking_id,
            request.form.get("status", "").upper(),
            request.form.get("method") or None,
            notes=request.form.get("notes", ""),
            admin_id=session["admin_id"],
        )
        flash("Payment status updated.", "success")
    except (bookings.BookingError, ValueError) as exc:
        db.get_db().rollback()
        flash(str(exc), "danger")
    return redirect(request.form.get("return_to") or url_for("admin.payments"))


@bp.route("/slots")
@owner_required
def slots_manage():
    day = parse_date(request.args.get("date", "")) or club_today()
    status = slots.get_day_status(day)
    blocked_rows = db.query_all(
        "SELECT * FROM blocked_slots WHERE booking_date = %s ORDER BY hour", (day,)
    )
    return render_template("dashboard/slots.html", day=day, status=status,
                           blocked_rows=blocked_rows, active_page="slots")


@bp.route("/slots/block", methods=["POST"])
@owner_required
def slot_block():
    day = parse_date(request.form.get("date", ""))
    hour = request.form.get("hour", "")
    reason = (request.form.get("reason") or "").strip()[:255] or "Blocked by owner"
    if not day:
        flash("Please choose a valid date.", "danger")
        return redirect(url_for("admin.slots_manage"))
    try:
        if hour == "ALL":
            db.execute(
                """INSERT INTO blocked_slots (booking_date, hour, reason, created_by)
                   VALUES (%s, NULL, %s, %s)
                   ON DUPLICATE KEY UPDATE reason = VALUES(reason)""",
                (day, reason, session["admin_id"]),
            )
            flash(f"Club closed for {day}.", "warning")
        elif hour.isdigit() and int(hour) in slots.ALL_HOURS:
            # Refuse to block an already-booked slot without cancelling it first.
            if slots.has_booked_slots(db.get_db(), day, [int(hour)]):
                flash("That hour already has a confirmed booking. Cancel it first.", "danger")
            else:
                db.execute(
                    """INSERT INTO blocked_slots (booking_date, hour, reason, created_by)
                       VALUES (%s, %s, %s, %s)
                       ON DUPLICATE KEY UPDATE reason = VALUES(reason)""",
                    (day, int(hour), reason, session["admin_id"]),
                )
                flash(f"Slot {slots.slot_label(int(hour))} blocked.", "warning")
        else:
            flash("Invalid slot selection.", "danger")
        db.get_db().commit()
    except Exception as exc:
        db.get_db().rollback()
        flash(f"Could not block slot: {exc}", "danger")
    return redirect(url_for("admin.slots_manage", date=day.isoformat()))


@bp.route("/slots/unblock", methods=["POST"])
@owner_required
def slot_unblock():
    block_id = request.form.get("block_id", "")
    day = parse_date(request.form.get("date", ""))
    try:
        if block_id.isdigit():
            db.execute("DELETE FROM blocked_slots WHERE id = %s", (int(block_id),))
        elif day and request.form.get("hour") == "ALL":
            db.execute("DELETE FROM blocked_slots WHERE booking_date = %s AND hour IS NULL", (day,))
        elif day and request.form.get("hour", "").isdigit():
            db.execute("DELETE FROM blocked_slots WHERE booking_date = %s AND hour = %s",
                       (day, int(request.form["hour"])))
        else:
            flash("Nothing selected to unblock.", "warning")
            return redirect(url_for("admin.slots_manage", date=day.isoformat() if day else ""))
        db.get_db().commit()
        flash("Slot block removed.", "success")
    except Exception as exc:
        db.get_db().rollback()
        flash(f"Could not unblock: {exc}", "danger")
    return redirect(url_for("admin.slots_manage", date=day.isoformat() if day else ""))


@bp.route("/payments")
@owner_required
def payments():
    filters = {
        "q": request.args.get("q", "").strip(),
        "date": request.args.get("date", "").strip(),
        "payment_status": request.args.get("payment_status", "").strip(),
    }
    rows, total = bookings.search_bookings(filters, limit=100, offset=0)
    return render_template("dashboard/payments.html", rows=rows, filters=filters,
                           total=total, stats=reports.revenue_stats(), active_page="payments")


@bp.route("/reports")
@owner_required
def reports_view():
    period = request.args.get("period", "day")
    if period not in ("day", "week", "month"):
        period = "day"
    ref = parse_date(request.args.get("ref", "")) or club_today()
    data = reports.get_report_data(period, ref)
    return render_template("dashboard/reports.html", report=data, active_page="reports")


@bp.route("/reports/export/<fmt>")
@owner_required
def reports_export(fmt):
    period = request.args.get("period", "day")
    if period not in ("day", "week", "month"):
        period = "day"
    ref = parse_date(request.args.get("ref", "")) or club_today()
    data = reports.get_report_data(period, ref)
    prefix = f"cue_master_{period}_report_{ref.isoformat()}"
    if fmt == "excel":
        content = reports.export_excel(data)
        return send_file(io.BytesIO(content), as_attachment=True,
                         download_name=prefix + ".xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if fmt == "pdf":
        content = reports.export_pdf(data)
        return send_file(io.BytesIO(content), as_attachment=True,
                         download_name=prefix + ".pdf", mimetype="application/pdf")
    flash("Unsupported export format.", "danger")
    return redirect(url_for("admin.reports_view"))


@bp.route("/reminders")
@owner_required
def reminders():
    rows = db.query_all(
        """SELECT s.*, (SELECT COUNT(*) FROM notification_logs n WHERE n.reminder_id = s.id) AS log_count
           FROM slot_reminders s ORDER BY FIELD(s.status, 'PENDING', 'NOTIFIED', 'EXPIRED', 'CANCELLED'),
           s.booking_date DESC, s.created_at DESC LIMIT 200"""
    )
    logs = db.query_all("SELECT * FROM notification_logs ORDER BY created_at DESC, id DESC LIMIT 100")
    return render_template("dashboard/reminders.html", reminders=rows, logs=logs,
                           dev_mode=not notifications.is_live_mode(), active_page="reminders")


@bp.route("/reminders/<int:reminder_id>/status", methods=["POST"])
@owner_required
def reminder_status(reminder_id):
    status = request.form.get("status")
    if status in ("CANCELLED", "EXPIRED", "PENDING"):
        db.execute("UPDATE slot_reminders SET status = %s WHERE id = %s", (status, reminder_id))
        db.get_db().commit()
        flash("Reminder updated.", "success")
    return redirect(url_for("admin.reminders"))


@bp.route("/settings", methods=["GET", "POST"])
@owner_required
def settings():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "password":
            admin = db.query_one("SELECT * FROM admin WHERE id = %s", (session["admin_id"],))
            current = request.form.get("current_password", "")
            new = request.form.get("new_password", "")
            confirm = request.form.get("confirm_password", "")
            if not admin or not verify_password(admin["password_hash"], current):
                flash("Current password is incorrect.", "danger")
            elif len(new) < 10 or new != confirm:
                flash("New password must be at least 10 characters and match confirmation.", "danger")
            else:
                db.execute("UPDATE admin SET password_hash = %s WHERE id = %s",
                           (hash_password(new), session["admin_id"]))
                db.get_db().commit()
                flash("Owner password updated.", "success")
        return redirect(url_for("admin.settings"))
    return render_template("dashboard/settings.html", active_page="settings",
                           whatsapp_live=notifications.is_live_mode())


@bp.route("/push/subscriptions")
@owner_required
def push_subscriptions():
    from services import push as push_svc

    subs = push_svc.list_subscriptions(session["admin_id"])
    return render_template("dashboard/push_subscriptions.html",
                           subscriptions=subs,
                           push_enabled=push_svc.is_enabled(),
                           vapid_available=push_svc.vapid_available(),
                           vapid_public_key=current_app.config.get("VAPID_PUBLIC_KEY", ""),
                           active_page="push")


@bp.route("/push/subscribe", methods=["POST"])
@owner_required
def push_subscribe():
    from services import push as push_svc

    data = request.get_json(silent=True) or {}
    endpoint = data.get("endpoint")
    p256dh = data.get("p256dh")
    auth = data.get("auth")
    device_name = data.get("deviceName") or "Device"
    user_agent = request.headers.get("User-Agent")
    if not endpoint or not p256dh or not auth:
        return jsonify(error="Missing subscription fields."), 400
    try:
        push_svc.save_subscription(session["admin_id"], endpoint, p256dh, auth,
                                   device_name, user_agent)
        return jsonify(message="Subscription saved."), 201
    except Exception as exc:
        db.get_db().rollback()
        return jsonify(error=str(exc)), 500


@bp.route("/push/unsubscribe/<int:sub_id>", methods=["POST"])
@owner_required
def push_unsubscribe(sub_id):
    from services import push as push_svc

    push_svc.remove_subscription(session["admin_id"], sub_id)
    flash("Push subscription removed.", "success")
    return redirect(url_for("admin.settings"))


@bp.route("/push/test", methods=["GET", "POST"])
@owner_required
def push_test():
    from services import push as push_svc

    if not push_svc.is_enabled():
        flash("Push notifications are not enabled. Set PUSH_ENABLED=1 and VAPID keys in .env.", "danger")
        return redirect(url_for("admin.settings"))
    if not push_svc.vapid_available():
        flash("VAPID keys are not configured. Add VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY to .env.", "danger")
        return redirect(url_for("admin.settings"))
    try:
        ok = push_svc.send_test_push(session["admin_id"])
        if ok:
            flash("Test push notification sent to all registered devices.", "success")
        else:
            flash("No active push subscriptions found. Subscribe first.", "warning")
    except Exception as exc:
        db.get_db().rollback()
        flash(f"Push test failed: {exc}", "danger")
    return redirect(url_for("admin.settings"))


@bp.route("/backup")
@owner_required
def backup_download():
    filename, content = reports.create_mysql_backup()
    backup_dir = current_app.config["BACKUP_DIR"]
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / filename).write_bytes(content)
    return send_file(io.BytesIO(content), as_attachment=True, download_name=filename,
                     mimetype="application/sql")
