# Deploying Cue Master Snooker Academy on Railway

Railway runs your **Flask app + MySQL database** together and gives you a public
`https://...railway.app` link you can share with every customer.

The app is already configured for Railway:
- `config.py` automatically reads Railway's `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` (or `MYSQL_URL` / `DATABASE_URL`).
- `AUTO_INIT_DB` is enabled automatically on Railway (`RAILWAY_ENVIRONMENT` is set), so on first boot the app creates all 9 tables from `schema.sql` and the first owner account from `OWNER_USERNAME` / `OWNER_PASSWORD`.
- `Dockerfile` + `Procfile` start the app with Gunicorn on Railway's `$PORT` (Docker build avoids Railpack/mise builder issues).
- Your logo file (`static/images/logo.jpeg`) is served straight from the repo — make sure it is included when you push.

---

## Method A — Deploy from GitHub (recommended)

1. **Create a GitHub repo** for this folder.
   - Make sure `.env` is **not** committed (it's in `.gitignore`).
   - Make sure `static/images/logo.jpeg` (or your `club_logo.png`) **is** committed.
   - Push the folder to GitHub.

2. **Create a Railway project**
   - Go to <https://railway.app> → **New Project** → **Deploy from GitHub repo** → select your repo.

3. **Add MySQL**
   - In the project click **+ New** → **Database** → **Add MySQL**.
   - Click the MySQL service → **Variables** → enable **Share variables with app service** (or copy the `MYSQL_*` variables into your web service's Variables tab).

4. **Set the app environment variables**
   Click the web service → **Variables** → **Raw Editor** and add:

   ```ini
   SECRET_KEY=generate-a-long-random-string
   FLASK_ENV=production
   FLASK_DEBUG=0
   OWNER_USERNAME=owner
   OWNER_PASSWORD=choose-a-strong-owner-password
   OWNER_FULL_NAME=Club Owner
   CLUB_NAME=Cue Master Snooker Academy
   CLUB_PHONE=+91 91755 55917
   CLUB_ADDRESS=Your full club address
   CLUB_HOURS=10:00 AM - 10:00 PM
   CLUB_TAGLINE=Learn.Practice.Excel
   OWNER_NAME=
   OWNER_PHONE=
   OWNER_EMAIL=
   HOURLY_RATE_INR=300
   WHATSAPP_ENABLED=0
   PUSH_ENABLED=1
   VAPID_PUBLIC_KEY=<from-py_vapid>
   VAPID_PRIVATE_KEY=<from-py_vapid>
   VAPID_SUBJECT=mailto:owner@yourdomain.com
   AUTO_INIT_DB=1
   BASE_URL=https://your-project.up.railway.app
   ```

   - `SECRET_KEY`: generate with `python -c "import secrets; print(secrets.token_hex(32))"`.
   - Set `BASE_URL` after Railway gives you the public domain (Settings → Networking → Generate Domain). You can set it afterwards and redeploy.
   - If you ever enable WhatsApp later, add `WHATSAPP_ENABLED=1` plus your Meta credentials.

5. **Deploy**
   - Railway builds automatically (`pip install -r requirements.txt`) and runs `gunicorn 'app:create_app()' ...`.
   - First boot runs `schema.sql` and creates the owner account. Check **Deployments → Logs** for `Created initial owner account from environment variables.`

6. **Get your shareable link**
   - Web service → **Settings → Networking → Generate Domain** → `https://your-app.up.railway.app`.
   - Share that link with all customers.

7. **Log in as owner**
   - `https://your-app.up.railway.app/owner/login`
   - Username = `OWNER_USERNAME`, Password = `OWNER_PASSWORD` from step 4.

---

## Method B — Deploy without GitHub (Railway CLI from your PC)

**One-click option:** double-click **`deploy_railway.bat`** in this folder (or run it in Command Prompt). It installs the Railway CLI if needed, logs in, creates the project + MySQL, asks for your owner password, sets all variables, deploys and prints your shareable link.

Or run the commands manually:

```bat
npm install -g @railway/cli
railway login
cd C:\Users\LIYAKAT\cue_master_snooker_academy
railway init
railway add --database mysql
railway variables set SECRET_KEY="your-random-secret" FLASK_ENV=production FLASK_DEBUG=0 OWNER_USERNAME=owner OWNER_PASSWORD="your-strong-password" CLUB_TAGLINE="Learn.Practice.Excel" AUTO_INIT_DB=1
railway up
railway domain
```

Then open the printed `https://...railway.app` domain and set `BASE_URL` to it:

```bat
railway variables set BASE_URL="https://your-app.up.railway.app"
```

---

## Notes & Troubleshooting

- **Tables not created / "Unknown database"**: verify `MYSQL_*` variables are shared with the web service and `AUTO_INIT_DB=1`, then redeploy. Check deployment logs for Python/MySQL errors.
- **Can't log in**: check `OWNER_USERNAME` / `OWNER_PASSWORD` in Railway Variables. On first boot only, the owner is created if the `admin` table is empty. To reset a forgotten password, run a one-off Railway shell:
  ```bat
  railway run python -c "from db import connect; from security import hash_password; c=connect(); cur=c.cursor(); cur.execute('UPDATE admin SET password_hash=%s WHERE username=%s', (hash_password('NewStrongPassword123!'), 'owner')); c.commit(); c.close()"
  ```
- **Logo not showing**: ensure `logo.jpeg` / `club_logo.png` is present inside `static/images/` in the deployed repo, then redeploy.
- **Backups**: Dashboard → Settings & Backup → Download MySQL Backup works (uses the pure-Python SQL dump fallback since Railway has no `mysqldump`). Save the downloaded `.sql` file to your PC — Railway's local disk is not permanent.
- **Cost**: Railway has no permanently free plan; a small Hobby + MySQL setup is typically a few dollars per month. For a completely free host with Flask + MySQL, consider **PythonAnywhere** instead.

---

## Local development still works

`AUTO_INIT_DB` defaults to `0` locally (unless `RAILWAY_ENVIRONMENT` is set), so your local `run.bat` and `python setup_db.py` workflow is unchanged.
