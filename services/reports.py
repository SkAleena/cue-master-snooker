"""Dashboard aggregates, PDF/Excel report exports and MySQL database backup."""

import io
import shutil
import subprocess
from datetime import date, datetime, timedelta

from flask import current_app
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import db
from security import pretty_mobile
from services.slots import hour_label, slot_label
from services.timeutil import club_today


def period_bounds(period: str, ref: date) -> tuple[date, date, str]:
    if period == "day":
        return ref, ref, ref.strftime("%d %B %Y")
    if period == "week":
        start = ref - timedelta(days=ref.weekday())
        end = start + timedelta(days=6)
        return start, end, f"{start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')}"
    if period == "month":
        start = ref.replace(day=1)
        if ref.month == 12:
            end = date(ref.year + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(ref.year, ref.month + 1, 1) - timedelta(days=1)
        return start, end, start.strftime("%B %Y")
    raise ValueError("Invalid report period")


def get_report_data(period: str, ref: date) -> dict:
    start, end, label = period_bounds(period, ref)
    rows = db.query_all(
        """SELECT b.booking_ref, b.booking_date, b.start_hour, b.end_hour, b.duration_hours,
                  b.total_amount, b.status, b.source, c.full_name, c.mobile,
                  p.status AS payment_status, p.method AS payment_method, p.paid_at
           FROM bookings b
           JOIN customers c ON c.id = b.customer_id
           LEFT JOIN payments p ON p.booking_id = b.id
           WHERE b.booking_date >= %s AND b.booking_date <= %s
           ORDER BY b.booking_date, b.start_hour""",
        (start, end),
    )
    # Player names grouped per booking
    players = {}
    if rows:
        refs = [r["booking_ref"] for r in rows]
        ph = ",".join(["%s"] * len(refs))
        for pr in db.query_all(
            f"""SELECT b.booking_ref, pl.player_name FROM players pl
                JOIN bookings b ON b.id = pl.booking_id
                WHERE b.booking_ref IN ({ph}) ORDER BY pl.player_order""",
            refs,
        ):
            players.setdefault(pr["booking_ref"], []).append(pr["player_name"])

    confirmed = [r for r in rows if r["status"] != "CANCELLED"]
    cancelled = [r for r in rows if r["status"] == "CANCELLED"]
    paid = [r for r in rows if r["payment_status"] == "PAID"]
    unpaid = [r for r in confirmed if r["payment_status"] != "PAID"]

    # Payments actually collected within the period (by paid_at)
    collected_rows = db.query_all(
        """SELECT p.amount, p.method, p.paid_at, b.booking_date
           FROM payments p JOIN bookings b ON b.id = p.booking_id
           WHERE p.status = 'PAID' AND DATE(p.paid_at) >= %s AND DATE(p.paid_at) <= %s""",
        (start, end),
    )
    methods = {}
    for r in collected_rows:
        m = r["method"] or "OTHER"
        methods[m] = methods.get(m, 0) + int(r["amount"])

    daily = {}
    cur = start
    while cur <= end:
        daily[cur.isoformat()] = {"bookings": 0, "cancelled": 0, "expected": 0, "collected": 0}
        cur += timedelta(days=1)
    for r in rows:
        key = r["booking_date"].isoformat() if hasattr(r["booking_date"], "isoformat") else str(r["booking_date"])
        d = daily.setdefault(key, {"bookings": 0, "cancelled": 0, "expected": 0, "collected": 0})
        if r["status"] == "CANCELLED":
            d["cancelled"] += 1
        else:
            d["bookings"] += 1
            d["expected"] += int(r["total_amount"])
    for r in collected_rows:
        key = r["paid_at"].date().isoformat() if isinstance(r["paid_at"], datetime) else str(r["paid_at"])[:10]
        if key in daily:
            daily[key]["collected"] += int(r["amount"])

    for r in rows:
        r["players"] = players.get(r["booking_ref"], [])
        r["slot"] = slot_label(int(r["start_hour"]))

    return {
        "period": period,
        "label": label,
        "start": start,
        "end": end,
        "rows": rows,
        "daily": daily,
        "methods": methods,
        "summary": {
            "total_bookings": len(confirmed),
            "cancelled_bookings": len(cancelled),
            "completed_bookings": sum(1 for r in confirmed if r["status"] == "COMPLETED"),
            "total_hours": sum(int(r["duration_hours"]) for r in confirmed),
            "expected_collection": sum(int(r["total_amount"]) for r in confirmed),
            "actual_collected": sum(int(r["amount"]) for r in collected_rows),
            "outstanding": sum(int(r["total_amount"]) for r in unpaid),
            "paid_count": len(paid),
        },
    }


def revenue_stats() -> dict:
    today = club_today()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    stats = {}
    for key, start in (("today", today), ("week", week_start), ("month", month_start)):
        row = db.query_one(
            """SELECT COALESCE(SUM(amount), 0) AS collected, COUNT(*) AS count
               FROM payments WHERE status = 'PAID' AND DATE(paid_at) >= %s AND DATE(paid_at) <= %s""",
            (start, today),
        )
        stats[key] = int(row["collected"])
        exp = db.query_one(
            """SELECT COALESCE(SUM(total_amount), 0) AS expected FROM bookings
               WHERE status IN ('CONFIRMED', 'COMPLETED') AND booking_date >= %s AND booking_date <= %s""",
            (start, today),
        )
        stats[key + "_expected"] = int(exp["expected"])
    return stats


def overview_data() -> dict:
    today = club_today()
    month_start = today.replace(day=1)
    month_end = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    today_bookings = db.query_all(
        """SELECT b.*, c.full_name, c.mobile, p.status AS payment_status
           FROM bookings b JOIN customers c ON c.id = b.customer_id
           LEFT JOIN payments p ON p.booking_id = b.id
           WHERE b.booking_date = %s ORDER BY b.start_hour""",
        (today,),
    )
    upcoming = db.query_all(
        """SELECT b.*, c.full_name, c.mobile FROM bookings b
           JOIN customers c ON c.id = b.customer_id
           WHERE b.booking_date > %s AND b.status = 'CONFIRMED'
           ORDER BY b.booking_date, b.start_hour LIMIT 6""",
        (today,),
    )
    expected_today = db.query_one(
        """SELECT COALESCE(SUM(total_amount), 0) AS n, COUNT(*) AS cnt FROM bookings
           WHERE booking_date = %s AND status IN ('CONFIRMED', 'COMPLETED')""",
        (today,),
    )
    collected_today = db.query_one(
        """SELECT COALESCE(SUM(amount), 0) AS n FROM payments
           WHERE status = 'PAID' AND DATE(paid_at) = %s""",
        (today,),
    )
    monthly_earnings = db.query_one(
        """SELECT COALESCE(SUM(amount), 0) AS n FROM payments
           WHERE status = 'PAID' AND DATE(paid_at) >= %s AND DATE(paid_at) <= %s""",
        (month_start, month_end),
    )
    pending_reminders = db.query_one(
        "SELECT COUNT(*) AS n FROM slot_reminders WHERE status = 'PENDING' AND booking_date >= %s",
        (today,),
    )
    logs = db.query_all(
        "SELECT * FROM notification_logs ORDER BY created_at DESC, id DESC LIMIT 6"
    )
    from services.slots import get_day_status

    return {
        "today": today,
        "today_bookings": today_bookings,
        "today_count": len([b for b in today_bookings if b["status"] != "CANCELLED"]),
        "upcoming": upcoming,
        "upcoming_count": db.query_one(
            "SELECT COUNT(*) AS n FROM bookings WHERE booking_date > %s AND status = 'CONFIRMED'", (today,)
        )["n"],
        "day_status": get_day_status(today),
        "expected_today": int(expected_today["n"]),
        "collected_today": int(collected_today["n"]),
        "monthly_earnings": int(monthly_earnings["n"]),
        "pending_reminders": int(pending_reminders["n"]),
        "recent_logs": logs,
        "revenue": revenue_stats(),
    }


def export_excel(report: dict) -> bytes:
    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="0B3629")
    header_font = Font(color="F6DFA0", bold=True)
    title_font = Font(color="0B3629", bold=True, size=14)

    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"{current_app.config['CLUB_NAME']} - {report['period'].title()} Report"
    ws["A1"].font = title_font
    ws["A2"] = "Period"
    ws["B2"] = report["label"]
    ws["A4"], ws["B4"] = "Metric", "Value"
    for col in ("A4", "B4"):
        ws[col].fill = header_fill
        ws[col].font = header_font
    labels = [
        ("Total Bookings", "total_bookings"), ("Completed Bookings", "completed_bookings"),
        ("Cancelled Bookings", "cancelled_bookings"), ("Total Hours Booked", "total_hours"),
        ("Expected Collection (INR)", "expected_collection"), ("Actual Collected in Period (INR)", "actual_collected"),
        ("Outstanding Amount (INR)", "outstanding"), ("Paid Bookings", "paid_count"),
    ]
    for i, (label, key) in enumerate(labels, start=5):
        ws.cell(i, 1, label)
        ws.cell(i, 2, report["summary"][key])
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 30

    ws2 = wb.create_sheet("Bookings")
    headers = ["Booking ID", "Date", "Slot", "Hours", "Main Customer", "Mobile", "Players",
               "Amount (INR)", "Status", "Payment", "Method", "Paid At", "Source"]
    ws2.append(headers)
    for c in ws2[1]:
        c.fill = header_fill
        c.font = header_font
    for r in report["rows"]:
        ws2.append([
            r["booking_ref"], str(r["booking_date"]), r["slot"], r["duration_hours"],
            r["full_name"], pretty_mobile(r["mobile"]), ", ".join(r["players"]),
            r["total_amount"], r["status"], r["payment_status"], r["payment_method"] or "",
            str(r["paid_at"] or ""), r["source"],
        ])
    widths = [24, 13, 24, 8, 24, 18, 38, 14, 13, 12, 10, 20, 10]
    for idx, w in enumerate(widths, start=1):
        ws2.column_dimensions[chr(64 + idx)].width = w
    ws2.freeze_panes = "A2"

    ws3 = wb.create_sheet("Daily Breakdown")
    ws3.append(["Date", "Bookings", "Cancelled", "Expected (INR)", "Collected (INR)"])
    for c in ws3[1]:
        c.fill = header_fill
        c.font = header_font
    for key, val in sorted(report["daily"].items()):
        ws3.append([key, val["bookings"], val["cancelled"], val["expected"], val["collected"]])
    for idx, w in enumerate([16, 12, 12, 18, 18], start=1):
        ws3.column_dimensions[chr(64 + idx)].width = w

    ws4 = wb.create_sheet("Payment Methods")
    ws4.append(["Method", "Collected (INR)"])
    for c in ws4[1]:
        c.fill = header_fill
        c.font = header_font
    for method, amount in sorted(report["methods"].items()):
        ws4.append([method, amount])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_pdf(report: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm)
    styles = getSampleStyleSheet()
    title = ParagraphStyle("TitleGold", parent=styles["Title"], textColor=colors.HexColor("#0B3629"), fontSize=18)
    normal = ParagraphStyle("BodySmall", parent=styles["Normal"], fontSize=8, leading=10)
    story = [
        Paragraph(f"{current_app.config['CLUB_NAME']}", title),
        Paragraph(f"{report['period'].title()} Report &nbsp;|&nbsp; {report['label']} &nbsp;|&nbsp; Generated {datetime.now().strftime('%d %b %Y %I:%M %p')}", normal),
        Spacer(1, 8),
    ]
    s = report["summary"]
    summary_rows = [
        ["Total Bookings", s["total_bookings"], "Completed", s["completed_bookings"]],
        ["Cancelled", s["cancelled_bookings"], "Total Hours", s["total_hours"]],
        ["Expected Collection", f"INR {s['expected_collection']:,}", "Actual Collected", f"INR {s['actual_collected']:,}"],
        ["Outstanding", f"INR {s['outstanding']:,}", "Paid Bookings", s["paid_count"]],
    ]
    t1 = Table(summary_rows, colWidths=[55 * mm, 45 * mm, 55 * mm, 45 * mm])
    t1.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E7F2EC")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#E7F2EC")),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#07241B")),
        ("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#BFD3C8")),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story += [t1, Spacer(1, 10), Paragraph("<b>Booking Details</b>", normal), Spacer(1, 4)]

    data = [["Booking ID", "Date", "Slot", "Customer", "Players", "Amt", "Booking", "Payment"]]
    for r in report["rows"]:
        data.append([
            r["booking_ref"], str(r["booking_date"]), r["slot"], r["full_name"],
            ", ".join(r["players"]), f"{r['total_amount']:,}", r["status"], r["payment_status"],
        ])
    if len(data) == 1:
        data.append(["—", "No bookings in this period", "", "", "", "", "", ""])
    t2 = Table(data, colWidths=[36 * mm, 22 * mm, 40 * mm, 34 * mm, 60 * mm, 18 * mm, 24 * mm, 22 * mm], repeatRows=1)
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B3629")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#F6DFA0")),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#C9D6CF")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F8F5")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(t2)
    doc.build(story)
    return buf.getvalue()


def create_mysql_backup() -> tuple[str, bytes]:
    """Dump the MySQL database using mysqldump, with a pure-Python fallback."""
    cfg = current_app.config
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"cue_master_backup_{timestamp}.sql"
    mysqldump = cfg["MYSQLDUMP_PATH"] or shutil.which("mysqldump")
    if mysqldump:
        cmd = [
            mysqldump,
            f"--host={cfg['DB_HOST']}",
            f"--port={cfg['DB_PORT']}",
            f"--user={cfg['DB_USER']}",
            f"--default-character-set=utf8mb4",
            "--single-transaction",
            "--routines",
            "--triggers",
            cfg["DB_NAME"],
        ]
        env = None
        if cfg["DB_PASSWORD"]:
            import os

            env = os.environ.copy()
            env["MYSQL_PWD"] = cfg["DB_PASSWORD"]
        try:
            result = subprocess.run(cmd, capture_output=True, check=True, env=env, timeout=120)
            return filename, result.stdout
        except (subprocess.SubprocessError, OSError) as exc:
            current_app.logger.warning("mysqldump failed (%s); using Python dump fallback", exc)

    # Pure-Python logical dump fallback (works even without mysqldump installed)
    conn = db.connect()
    try:
        lines = [f"-- Cue Master Snooker Academy MySQL backup {datetime.now().isoformat()}",
                 f"-- Database: {cfg['DB_NAME']}", "SET NAMES utf8mb4;", "SET FOREIGN_KEY_CHECKS=0;", ""]
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES")
            tables = [list(row.values())[0] for row in cur.fetchall()]
            for table in tables:
                cur.execute(f"SHOW CREATE TABLE `{table}`")
                ddl = list(cur.fetchone().values())[1]
                lines.append(f"DROP TABLE IF EXISTS `{table}`;")
                lines.append(ddl + ";")
                cur.execute(f"SELECT * FROM `{table}`")
                rows = cur.fetchall()
                cols = list(rows[0].keys()) if rows else []
                if cols:
                    col_sql = ", ".join(f"`{c}`" for c in cols)
                    for row in rows:
                        vals = []
                        for c in cols:
                            v = row[c]
                            if v is None:
                                vals.append("NULL")
                            elif isinstance(v, (datetime, date)):
                                vals.append("'" + v.strftime("%Y-%m-%d %H:%M:%S" if isinstance(v, datetime) else "%Y-%m-%d") + "'")
                            elif isinstance(v, (int, float)):
                                vals.append(str(v))
                            elif isinstance(v, bytes):
                                vals.append("0x" + v.hex())
                            else:
                                vals.append("'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'")
                        lines.append(f"INSERT INTO `{table}` ({col_sql}) VALUES ({', '.join(vals)});")
                lines.append("")
        lines.append("SET FOREIGN_KEY_CHECKS=1;")
        return filename, ("\n".join(lines)).encode("utf-8")
    finally:
        conn.close()
