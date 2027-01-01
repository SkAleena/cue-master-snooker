# Cue Master Snooker Academy

A complete, production-structured **online snooker table booking platform** built with **Flask + MySQL**.
One full-size table, 12 one-hour slots (10:00 AM – 10:00 PM), fixed **₹300 per hour**, payment collected at the club, with live availability, double-booking protection, private cancellation links, WhatsApp waitlist alerts, and a full owner dashboard with reports.

---

## Features at a Glance

| Area | What's included |
|---|---|
| **Public website** | Luxury emerald/black/gold theme, responsive hero with CSS snooker table & cue, editable club tagline, timing & pricing, "Visit Us" owner/contact details, placeholder logo ready to replace |
| **Customer booking** | Date calendar, live 12-slot availability, multi-hour consecutive selection, choose number of players then enter each player's name (no mobile number required), live summary, unique booking ID (`CMS-YYYYMMDD-XXXXXX`), no account needed |
| **Double-booking safety** | InnoDB transaction with `SELECT ... FOR UPDATE` row lock **plus** `UNIQUE (booking_date, hour)` on `booking_slots` — impossible to double-book even under simultaneous requests |
| **Passed-time protection** | On today's date, hours that have already started are marked `PASSED` and cannot be booked (server-side enforced) |
| **WhatsApp (kept aside)** | Disabled by default (`WHATSAPP_ENABLED=0`); no consent checkbox or reminder prompts appear. The full confirmation, cancellation and FIFO waitlist code is ready to switch on later via `.env` (see §6) |
| **Customer cancellation** | Private HMAC/SHA-256 token link emailed/shown on confirmation, confirms before cancelling, only before the slot starts, releases slot, notifies waiting customers and owner |
| **Owner dashboard** | Secure login, overview stats, booking CRUD + walk-in bookings + search/filter, slot & full-day blocking, payment management, daily/weekly/monthly reports, PDF & Excel export, notification log, logo upload, MySQL backup |
| **Security** | Scrypt password hashing, CSRF on all unsafe requests, parameterized SQL, login rate limiting, secure cancellation tokens, session rotation on login, env-based secrets |

---

## 1. Requirements

- **Python 3.10+** (tested on Python 3.15)
- **MySQL 8.0+** (tested on MySQL 8.4) running locally or on a server
- `mysqldump` on PATH for SQL backups (optional — a pure-Python dump fallback is included)
- Internet access for Google Fonts / Lucide icons (both have graceful local fallbacks)

---

## 2. Install dependencies

```bat
cd cue_master_snooker_academy
python -m pip install -r requirements.txt
```

Packages: `Flask`, `PyMySQL`, `python-dotenv`, `Werkzeug`, `requests`, `openpyxl`, `reportlab`, `tzdata`.

---

## 3. Configure MySQL & create the database

### Option A — Recommended: interactive setup (creates DB, user, tables, owner account, `.env`)

```bat
python setup_db.py
```

You will be asked for:
1. MySQL admin host / port / user / **password** (entered invisibly via `getpass`, never stored in source code).
2. Application database name (default `cue_master_snooker`) and a dedicated least-privilege database user + password.
3. Owner login username, display name and password (minimum 10 characters).

The script:
- creates the database and dedicated MySQL user,
- runs `schema.sql` (all 9 InnoDB tables with foreign keys, CHECK constraints and indexes),
- creates the owner account with a **scrypt password hash**,
- writes `.env` with a random `SECRET_KEY` and your settings (`.env` is gitignored).

To also load **fictional sample data** for exploring the dashboard:

```bat
python setup_db.py --seed
```

To remove all fictional sample data later:

```bat
python setup_db.py --clear-demo
```

### Option B — Manual MySQL setup

```sql
mysql -u root -p < schema.sql
```

Create a dedicated user:

```sql
CREATE USER 'cue_master'@'localhost' IDENTIFIED BY 'strong-password';
GRANT SELECT, INSERT, UPDATE, DELETE ON cue_master_snooker.* TO 'cue_master'@'localhost';
FLUSH PRIVILEGES;
```

Copy `.env.example` to `.env`, set `DB_USER`, `DB_PASSWORD`, `SECRET_KEY`, and `OWNER_PASSWORD`, then create the first owner:

```bat
python -c "from db import connect; from security import hash_password; c=connect(); cur=c.cursor(); cur.execute('INSERT INTO admin (username, full_name, password_hash, role) VALUES (%s,%s,%s,\"owner\")', ('owner','Club Owner',hash_password('YourStrongPassword123!'))); c.commit(); c.close()"
```

> **There is no default owner password.** Set your own during setup.

---

## 4. Run the application

```bat
run.bat
```

or:

```bat
python app.py
```

Open **http://127.0.0.1:5000**

- Public website: `http://127.0.0.1:5000/`
- Book a table: `http://127.0.0.1:5000/booking`
- Owner login: `http://127.0.0.1:5000/owner/login`

To make the site reachable on your local network, set `HOST=0.0.0.0` and `BASE_URL=http://<your-ip>:5000` in `.env` (needed for absolute WhatsApp links). In production, set `FLASK_ENV=production` (enables Secure cookies) and run behind a WSGI server such as Waitress or Gunicorn with HTTPS.

---

## 5. Replacing the logo, slogan & owner details

The public site has just three sections: **Home**, **Book a Table**, and **Visit Us**.

- **Your logo:** copy your image into `static/images/` named `logo.jpeg` / `logo.jpg` / `logo.png` / `club_logo.png` / `club_logo.jpg` (PNG, JPG, JPEG or WEBP) and restart the app. Until then, a simple "CM" crest is shown — no placeholder image file is bundled. (There is no upload control in Settings.)
- **Your club slogan (hero headline):** set `CLUB_TAGLINE` in `.env` (default `learn.practice.excel`) and restart. Use `|` to split into two lines; the second line is gold italic. The headline itself is in `templates/index.html` (`<h1>{{ tagline_lines[0] }} <em>{{ tagline_lines[1] }}</em></h1>`).
- **Owner & contact details in "Visit Us":** edit `OWNER_NAME`, `OWNER_PHONE`, `OWNER_EMAIL`, `CLUB_PHONE`, `CLUB_EMAIL`, `CLUB_ADDRESS`, `CLUB_HOURS`, `CLUB_NAME` and `HOURLY_RATE_INR` in `.env` and restart the app.
- **Club name in header:** the header shows "Cue Master / Snooker Academy" in `templates/base.html` — change those two `<span>` lines if your club uses a different brand name.

---

## 6. WhatsApp notifications

### Currently disabled (kept aside)

`WHATSAPP_ENABLED=0` in `.env` switches off all WhatsApp sending and hides the consent checkbox / "Notify Me When Available" prompts from the public site. No WhatsApp messages are generated or logged. The booking, cancellation and dashboard features work completely without it.

To re-enable later, set `WHATSAPP_ENABLED=1` in `.env` (with `WHATSAPP_MODE=development` for simulation or `live` with API credentials below) and restart.

### Enabling live WhatsApp Business Cloud API

1. Create a Meta Business app with the WhatsApp product, get a **temporary/live access token** and **Phone Number ID**.
2. Register the webhook URL `https://your-domain/webhooks/whatsapp` with a verify token.
3. Set in `.env`:

```ini
WHATSAPP_MODE=live
WHATSAPP_ACCESS_TOKEN=EAAG...
WHATSAPP_PHONE_NUMBER_ID=123456789012345
WHATSAPP_API_VERSION=v21.0
WHATSAPP_VERIFY_TOKEN=your-random-verify-token
WHATSAPP_TEMPLATE_NAME=booking_confirmation
WHATSAPP_TEMPLATE_LANGUAGE=en_US
OWNER_WHATSAPP_NUMBER=91XXXXXXXXXX
BASE_URL=https://your-public-domain.com
```

4. Create and get Meta approval for a WhatsApp message template whose body has one variable (`{{1}}`), then put its name in `WHATSAPP_TEMPLATE_NAME`. Without a template, Meta only delivers free-form text inside an already-open 24-hour service conversation.
5. Restart the app. Dashboard shows `WhatsApp: LIVE`. Immediately after a customer books on the website, their mobile receives *"Congratulations! Your slot is booked"* with booking ID, date, time, players, duration, amount and cancellation link. Delivery statuses from Meta update `notification_logs` automatically via `/webhooks/whatsapp`.

### Consent & fairness rules

- Customers opt in via an unchecked checkbox for booking WhatsApp messages; consent is recorded on `customers` with `consent_at`.
- Waitlist reminders require explicit consent and are stored in `slot_reminders` with status `PENDING → NOTIFIED / EXPIRED / CANCELLED`.
- When a booking is cancelled, released hours are matched to `PENDING` reminders in **FIFO order** (`created_at, id`), each receives a WhatsApp message containing a direct booking link. **No slot is reserved for waitlisted customers** — first to book wins.
- The cancelling customer's own pending reminders for the released slot are removed.

---

## 7. Database schema

`schema.sql` defines 9 InnoDB tables:

| Table | Purpose |
|---|---|
| `admin` | Owner/staff accounts, scrypt password hash, login tracking |
| `customers` | Main customer name, normalized unique mobile, WhatsApp consent |
| `bookings` | Booking ref, date, start/end hour, duration, amount, status, source, `cancel_token_hash` |
| `booking_slots` | **One row per booked hour**, `UNIQUE (booking_date, hour)` — the hard double-booking guard |
| `players` | Individual names of all players in each booking |
| `slot_reminders` | "Notify Me When Available" waitlist with consent & notification status |
| `payments` | One record per booking (`UNPAID` by default), amount, method, `paid_at` |
| `blocked_slots` | Owner blocks an individual hour or entire date (generated `block_key` enforces uniqueness) |
| `notification_logs` | Full audit trail of WhatsApp / simulated notifications & delivery errors |

---

## 8. Project structure

```
cue_master_snooker_academy/
├── app.py                   # Flask app factory, error handlers, CLI commands
├── config.py                # Environment-driven configuration
├── db.py                    # MySQL connections, transaction + row-lock helper
├── schema.sql               # Complete MySQL schema
├── setup_db.py              # Interactive database/user/owner setup
├── seed.py                  # Fictional development data (--seed / --clear-demo)
├── requirements.txt
├── .env.example             # Copy to .env (never commit .env)
├── run.bat                  # One-click startup on Windows
├── run_tests.bat            # Runs integration test suite (CMS_TEST_DB=1)
├── security.py              # CSRF, hashing, tokens, rate limiting, validation
├── services/
│   ├── slots.py             # 12 hourly slots & daily/monthly availability
│   ├── bookings.py          # Atomic booking, edit, cancel, search, payments
│   ├── notifications.py     # WhatsApp Cloud API + dev simulation + reminders
│   ├── reports.py           # Aggregates, PDF/Excel exports, SQL backup
│   └── timeutil.py          # Club timezone (Asia/Kolkata default)
├── routes/
│   ├── public.py            # Home, booking API/pages, reminders, cancellation
│   ├── admin.py             # Owner login & all dashboard routes
│   └── webhooks.py          # WhatsApp verification & delivery status
├── templates/               # Public, auth, error and dashboard Jinja templates
├── static/
│   ├── css/style.css, dashboard.css
│   ├── js/main.js, booking.js, admin.js
│   └── images/                # place club_logo.png or club_logo.jpg here
└── tests/                   # Integration + concurrency tests
```

---

## 9. Running the tests

Tests write to a **real MySQL database** and are gated behind `CMS_TEST_DB=1` to protect live data.

```bat
run_tests.bat
```

or:

```bat
set CMS_TEST_DB=1
python -m unittest discover -s tests -v
```

The suite verifies: homepage & booking page, 12 slots, CSRF protection, booking creation, conflict rejection, private cancellation tokens, waitlist reminder FIFO dispatch and notification logs, owner authentication & dashboard pages, manual bookings, edits, payments, slot blocking/day closure, PDF/Excel exports, SQL backup, and **4 simultaneous threads competing for the same slot (exactly 1 succeeds)**.

Use a dedicated test database via `.env` when running tests (for example `DB_NAME=cue_master_test`, created with `CREATE DATABASE cue_master_test;` and `mysql -u root -p cue_master_test < schema.sql`).

---

## 10. Backups

Owner Dashboard → **Settings & Backup** → **Download MySQL Backup (.sql)** downloads a timestamped SQL dump and also stores a copy in `backups/`. Uses `mysqldump --single-transaction` when available, otherwise a pure-Python logical dump of all tables.

Restore with:

```bat
mysql -u root -p cue_master_snooker < backups\cue_master_backup_YYYYMMDD_HHMMSS.sql
```

---

## 11. Browser Push Notifications (Owner)

Cue Master can send real-time browser push notifications to the owner's devices
when a customer books, cancels, or modifies a table. WhatsApp is not used.

### Enable push notifications

1. Generate VAPID keys (required by the Web Push standard):
   ```bat
   python -c "from py_vapid import Vapid; v=Vapid(); print('PUBLIC_KEY=' + v.public_key); print('PRIVATE_KEY=' + v.private_key)"
   ```
2. Add to `.env`:
   ```ini
   PUSH_ENABLED=1
   VAPID_PUBLIC_KEY=<your-public-key>
   VAPID_PRIVATE_KEY=<your-private-key>
   VAPID_SUBJECT=mailto:you@yourdomain.com
   ```
3. Restart the app.
4. Open **Owner Dashboard → Push Notifications**.
5. Click **Enable Notifications on This Device** and grant browser permission.
6. Use **Send Test** to verify delivery.

### What triggers notifications

| Event | Notification sent to owner |
|---|---|
| Customer books online | ✅ New Table Booking |
| Customer cancels online | ✅ Booking Cancelled |
| Owner edits a booking | ✅ Booking Modified |
| Test button | ✅ Test message |

Notifications work even when the website tab is closed (subject to browser/OS
support) because they use the W3C Push API with a service worker.

### Managing devices

- **Push Notifications** page lists every registered device.
- Click **Remove** to stop notifications on a device.
- Register multiple devices by repeating step 5 on each browser/device.

### Important

- Push requires **HTTPS** in production (service workers need a secure context).
- `VAPID_PRIVATE_KEY` must never be exposed in frontend code — it is only used
  by the Flask backend.
- Expired/inactive subscriptions are cleaned up automatically on failed delivery.

---

## 12. Security notes

- Passwords hashed with `werkzeug` **scrypt**; never stored in plain text.
- Private cancellation tokens are 256-bit random values; only their SHA-256 hash is stored in the DB.
- CSRF token required on every POST (form field `csrf_token` or header `X-CSRFToken`).
- All SQL uses parameterized queries; user input is validated server-side (names, mobile numbers, dates, hours, player counts).
- Login rate limiting (6 attempts / 5 minutes per IP) and session rotation on successful login.
- Every booking/cancellation/edit runs in an InnoDB transaction with an exclusive lock and a `UNIQUE(date, hour)` constraint.
- Secrets and WhatsApp credentials live exclusively in `.env` (gitignored).
- Set `FLASK_ENV=production` behind HTTPS for production deployments.

---

## 12. Deploying online (Railway)

See **`DEPLOY_RAILWAY.md`** for the complete step-by-step Railway guide (Flask + MySQL, auto table/owner creation, public shareable link, Gunicorn config in `railway.json` / `Procfile`). Railway variables `MYSQL_*` / `MYSQL_URL` are read automatically; `AUTO_INIT_DB=1` creates the schema and first owner on first boot.

For same-Wi-Fi sharing without hosting, add `HOST=0.0.0.0` to `.env`, restart, and share `http://<your-pc-ip>:5000`.

For **Vercel + GitHub** deployment (with an external MySQL such as TiDB Cloud, PlanetScale or Railway MySQL), see **`DEPLOY_VERCEL.md`** — `api/index.py`, `vercel.json` and `MYSQL_URL` / `DATABASE_URL` support are included.

---

## 13. Troubleshooting

| Symptom | Fix |
|---|---|
| `Access denied for user 'root'` in `setup_db.py` | Enter your actual MySQL administrator password when prompted |
| `Can't connect to MySQL server on '127.0.0.1'` | Start the MySQL service (`services.msc` → MySQL84 → Start) and verify `DB_PORT` in `.env` |
| `Unknown database 'cue_master_snooker'` | Run `python setup_db.py` or execute `schema.sql` |
| `No module named flask` | Run `python -m pip install -r requirements.txt` |
| WhatsApp messages not arriving | Check `WHATSAPP_MODE=live`, token, Phone Number ID, and approved message template/permissions; check `notification_logs` for `FAILED` and `error_message` |
| Cancellation link says invalid | Use the exact private link from the confirmation message/page; tokens are unique per booking |
| Player names look wrong after refresh | Ensure each player field is filled; only the main customer's name is mandatory, others are required when selected |

---

© 2026 **Cue Master Snooker Academy** — commercial booking platform. Fictional sample data only in development seeds.
