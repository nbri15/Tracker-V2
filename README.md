# assessment-tracker-v2

A Phase 4 Flask assessment tracker for Years 1 to 6. The app keeps the existing spreadsheet-style teacher workflows, GAP/intervention/import features, teacher-side settings, and SATs work, while adding a Year 6 mode toggle, flexible SATs columns, stronger admin setup tools, promotion/history support, and broader exports.

## Project overview

The current build supports:

- role-based admin and teacher dashboards
- spreadsheet-style result entry for Maths, Reading, SPaG, and Writing
- teacher-editable subject settings on the teacher subject pages
- GAP / QLA pages for Maths, Reading, and SPaG
- intervention suggestions and manual intervention management
- Year 6 operating in either **Usual tracker** mode or **SATs tracker** mode
- flexible SATs columns with editable name, subject, max marks, pass percentage, order, and visibility
- admin SATs visibility with whole-cohort and class-level views
- admin creation/editing/archive of classes and clearer class-to-teacher mapping
- admin creation/editing of teacher users plus password resets and class reassignment
- academic-year snapshot and promotion tooling that preserves historic class membership
- CSV imports plus class, pupil, SATs, intervention, subject, writing, and history exports

## Tech stack

- Python
- Flask
- PostgreSQL in production (hosted on Supabase); SQLite for local development
- SQLAlchemy
- Flask-Login
- Flask-WTF
- Flask-Migrate
- Bootstrap 5
- Jinja templates

## Setup instructions

### 1) Create and activate a virtual environment

#### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
```

#### Windows PowerShell

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2) Install dependencies

```bash
pip install -r requirements.txt
```

### 3) Set environment variables

#### macOS / Linux

```bash
export FLASK_APP=run.py
export APP_ENV=development
export SECRET_KEY='change-this-in-production'
```

#### Windows PowerShell

```powershell
$env:FLASK_APP = 'run.py'
$env:APP_ENV = 'development'
$env:SECRET_KEY = 'change-this-in-production'
```

### 4) Run database migrations

```bash
flask db upgrade
```

Run this after cloning and whenever a new migration is added.

### 5) Seed or refresh development data

Normal refresh:

```bash
python seed.py
```

Optional hard reset:

```bash
python seed.py --reset
```

The seed refresh is safe to rerun during development. It updates the documented default users in place, resets the expected dev passwords, relinks `teacher1` to `teacher6` to `Year 1` to `Year 6`, ensures Year 6 SATs mode defaults exist, and rebuilds sample data.

Seed or refresh the Maths Fundamentals question bank separately:

```bash
flask --app wsgi:app fundamentals seed
```

This command is safe to rerun and does not delete attempts or responses.
It refreshes all official banks: Early Number Sense, Number Bonds and Place
Value. Place Value is imported from the mastery workbook using its stable
`PV01-01` to `PV20-30` question IDs and retains its representation, mastery and
visual-rendering metadata.

### 6) Run the application

```bash
python run.py
```

The development server starts on `http://0.0.0.0:8080/`.

## Demo Mode (safe showcase mode)

Enable demo mode with:

```bash
export DEMO_MODE=true
```

When enabled, the app:

- shows a **Demo Mode** badge in the interface
- shows fake demo credentials on the login page
- supports `/demo-login` shortcuts for demo teacher/admin
- blocks destructive actions (such as delete/archive/promotion actions)

Seed fake demo data (safe to rerun and does not wipe existing data):

```bash
python seed_demo.py
```

Demo accounts:

- `demo_admin` / `demo123`
- `demo_teacher` / `demo123`

## Default local seed accounts (development only)

`seed.py` refreshes local development accounts and class links. These credentials are for local/dev use only and should never be used in production.

Each teacher is linked to the matching Year 1 to Year 6 class. The admin users page includes a **Repair default accounts** action only when `APP_ENV=development`.

## Year 6 mode toggle

Year 6 can operate in one of two modes:

- **Usual tracker**: use the normal Maths / Reading / SPaG / Writing pages like other year groups.
- **SATs tracker**: use the dedicated SATs tracker page.

Routes:

- `/teacher/sats`
- `/admin/sats`
- `/admin/classes/<class_id>/sats`

The selected Year 6 mode is stored in the database, shown on the teacher and admin SATs pages, and can be changed without affecting other year groups.

## Flexible SATs columns

When Year 6 is in SATs mode, SATs columns are loaded dynamically from the database.

Each SATs column stores:

- name
- subject
- max marks
- pass percentage
- display order
- visible / hidden status

Example columns:

- `Autumn Reading 1`
- `Autumn SPaG 1`
- `Autumn Arithmetic 1`
- `Spring Mock Reading`
- `Spring Mock SPaG`
- `Pre-SATs Arithmetic`

Teachers and admins can add new columns, hide/show them, and reorder them with display order numbers from the SATs page.

## Promotion and history workflow

Admin promotion tools live at:

- `/admin/promotion`

Workflow:

1. Use **Archive current year snapshot** to save the current pupil-to-class mapping for the selected academic year.
2. Use **Promote active pupils** to move active pupils into the next year-group class.
3. Year 6 pupils are marked inactive instead of being deleted.
4. Historical assessment data remains in place because result tables keep their academic year values.
5. Historic class placement can be reviewed on the promotion/history page or exported to CSV.

## Reporting and exports

Admin export routes now include:

- class overview CSV
- pupil overview CSV
- SATs CSV
- interventions CSV
- subject results CSV
- writing results CSV
- promotion/history CSV

Use the export buttons on the classes, SATs, and promotion pages for the most common workflows.

## Admin setup and management

Routes:

- `/admin/classes`
- `/admin/users`

Admin users can now:

- create classes
- edit class name, year group, active state, and assigned teacher
- archive classes
- create teacher users
- edit usernames
- reset passwords
- activate/deactivate logins
- assign or reassign teachers to classes
- refresh the documented default dev logins and class links safely

## CSV import / export

Admin import page:

- `/admin/imports`

Main combined import workflow:

- download the recommended combined template from the imports page
- complete one row per pupil
- required pupil columns: `first_name`, `last_name`, `gender`, `pupil_premium`, `laps`, `service_child`, `class_name`, `academic_year`
- optional subject columns: `maths_autumn_paper1`, `maths_autumn_paper2`, `maths_spring_paper1`, `maths_spring_paper2`, `maths_summer_paper1`, `maths_summer_paper2`, `reading_autumn_paper1`, `reading_autumn_paper2`, `reading_spring_paper1`, `reading_spring_paper2`, `reading_summer_paper1`, `reading_summer_paper2`, `spag_autumn_paper1`, `spag_autumn_paper2`, `spag_spring_paper1`, `spag_spring_paper2`, `spag_summer_paper1`, `spag_summer_paper2`
- optional writing columns: `writing_autumn_band`, `writing_autumn_notes`, `writing_spring_band`, `writing_spring_notes`, `writing_summer_band`, `writing_summer_notes`

Combined import behaviour:

- pupils are matched by `first_name + last_name + class_name`
- missing pupils are created automatically
- existing pupils are updated in place
- subject results are only processed when at least one score column for that subject/term is filled in
- if both score cells for a subject/term are blank, that subject result is ignored safely
- writing rows are only processed when the matching writing band column is filled in
- existing manual/protected results are not overwritten by CSV imports by default
- existing CSV results can be updated by a later CSV upload
- the import page shows counts for pupils created/updated, subject results created/updated, writing results created/updated, protected results skipped, rows skipped, and row-level validation messages

Additional supported CSV workflows:

- Reception tracker CSV import and export (from the same imports page)
- Year 6 SATs tracker CSV import and export (from the same imports page)
- CSV exports for the main overview/reporting routes listed above

## Typical development commands

### Apply migrations

```bash
flask db upgrade
```

### Refresh development data safely

```bash
python seed.py
```

### Hard reset and reseed local development data

```bash
python seed.py --reset
```

### Run the app

```bash
python run.py
```

## Manual notes after migrating

Recommended manual checks after `flask db upgrade`:

1. Sign in with your local admin account created for development.
2. Open **Users** and confirm teacher users are linked to the expected classes.
3. Open **Year 6 SATs** and confirm the tracker mode and default SATs columns look correct.
4. Open **Promotion & history** before end-of-year testing if you want a snapshot/export first.


## Deployment (Render free web service + Supabase Postgres)

The live site runs on Render's free web service with the database on Supabase's free plan
(Supabase is used only as a PostgreSQL database; no Supabase keys or client libraries are used).
It deploys using:

- web entrypoint: `gunicorn wsgi:app`
- DB connection from `DATABASE_URL`
- production mode via `APP_ENV=production`

### Render build command

```bash
pip install -r requirements.txt && flask --app wsgi:app db upgrade
```

The committed Render blueprint uses this command, so every release installs
dependencies and completes Alembic migrations before Gunicorn starts. The web
process does not create or alter tables at import/startup.

### Render start command

```bash
gunicorn wsgi:app --timeout 180
```

### Required Render environment variables

- `APP_ENV=production`
- `SECRET_KEY=<strong-random-secret>`
- `DATABASE_URL=<Supabase Postgres connection string>` (keep it in Render's environment settings, never in the repo)

Notes:
- The app uses `DATABASE_URL` when present.
- If the URL starts with `postgres://`, it is normalized to `postgresql://` automatically for SQLAlchemy compatibility.
- SQLite fallback is used only when `DATABASE_URL` is not set (local development).

### Maths Fundamentals question bank

The question bank is not seeded by a web-process restart. After the first
deployment of the Fundamentals migration, run this once from a Render Shell:

```bash
flask --app wsgi:app fundamentals seed
```

The command is idempotent: it creates missing strands, levels and questions,
updates existing questions by their stable `QuestionID`, preserves attempts and
responses, and reports created/updated/unchanged counts. Run it again only when
deploying an intentional question-bank revision.

For the Place Value release, deploy in this order:

```bash
flask --app wsgi:app db upgrade
flask --app wsgi:app fundamentals seed
gunicorn wsgi:app --timeout 180
```

Render already runs the migration in `buildCommand`. The explicit seed remains
a one-off post-migration Render Shell command and is never run during app
startup.

To apply migrations manually (for example after a failed build), run:

```bash
flask --app wsgi:app db upgrade
```

### First admin bootstrap (production-safe)

Create the initial admin user once (does not reset DB, does not seed demo data):

```bash
flask --app wsgi:app create-admin --username <admin_username>
```

You can also supply credentials with env vars for non-interactive use:

```bash
ADMIN_USERNAME=<admin_username> ADMIN_PASSWORD='<strong-password>' flask --app wsgi:app create-admin
```

Behaviour:
- command is a no-op if an admin already exists
- requires password length of at least 8
- does not run `seed.py`

### Render blueprint (out of date)

`render.yaml` still describes an older setup (paid "starter" plans and a Render-managed Postgres
database). It does **not** match the live setup (Render free + Supabase). Do not sync or apply it as a
Blueprint without updating it first, or Render could try to create a paid database and change
`DATABASE_URL`.

### Free-plan notes

- Render's free plan has no Shell, so the "run from a Render Shell" commands above need to be run from a
  computer with `DATABASE_URL` set to the live database instead. Take a backup first
  (`scripts/backup_postgres.sh`, see `docs/backup_restore.md`); Supabase's free plan has no point-in-time recovery.
- Building a brand-new empty PostgreSQL database by running every migration from the start currently fails
  (an early revision id is longer than Alembic's 32-character version column, and one early migration
  inserts integers into a boolean column). The live database is past those steps, so deploys are unaffected,
  and restoring a `pg_dump` backup does not need them.

### Local vs production

- Local development: `APP_ENV=development`, SQLite fallback, optional `seed.py` (it refuses to run against anything but a local SQLite database).
- Production: `APP_ENV=production`, Postgres via `DATABASE_URL`, secure cookies enabled, no development account bootstrap UI.

### Keeping the free hosting awake

`.github/workflows/keep-awake.yml` calls `/healthz` every 10 minutes, 7am-5pm UK time, Monday to Friday, so
Render's free web service does not sleep during the school day. It runs on weekdays in the holidays
too, which also stops the free Supabase database pausing. Set a repository **variable** (not a secret) called `SITE_URL` to the site address, e.g.
`https://your-app.onrender.com`. To test it, open the Actions tab, pick "Keep awake" and press
"Run workflow". GitHub switches scheduled jobs off after 60 days with no repository activity, so
re-enable it there if the site is ever left untouched for that long.

## Sign-in security

- Passwords set through the app (change password, admin reset, new teacher, `create-admin`) must be at least 12 characters, must not contain the username and must avoid common patterns. Three or four unrelated words work well. Existing passwords keep working until they are next changed.
- After 5 failed sign-ins for one account from one address within 15 minutes, further attempts are refused (HTTP 429) for the rest of that window. One address making 30 failed attempts in 15 minutes is also blocked. Limits can be changed with `LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS` and `LOGIN_MAX_ATTEMPTS_PER_IP`. The counters live in memory in one web process and reset on restart.
- Signed-in sessions expire after 8 hours of inactivity.
- Changing or resetting a password signs that account out on every other device.
- Usernames are matched exactly (ignoring capitals); `%` and `_` are not wildcards.
- CSV and Excel exports store text beginning with `=`, `+`, `-` or `@` as plain text, so it cannot run as a spreadsheet formula (CSV cells get a leading apostrophe).
- `DEMO_MODE` shows demo logins on the sign-in page. Keep it off in production once real pupil data is in use; the app logs a warning if it is on.
- In production, passwords that have ever appeared in this repository (old seed and setup defaults such as `admin123`, `teacher1234` and `demo123`) are refused at sign-in even if an old account still has one. Demo accounts can still use `demo123` while `DEMO_MODE` is on. The list is `PUBLISHED_PASSWORDS` in `app/security.py`. A school admin or teacher who is refused needs an administrator to reset their password.
- If the executive (owner) account itself is refused: on Render set `BOOTSTRAP_ADMIN_USERNAME` to that username and `BOOTSTRAP_ADMIN_PASSWORD` to a new private password, then redeploy. On start-up the app replaces the password only if the account's current password is one of the published ones. Sign in, then delete both variables.
- Deactivating or archiving a school signs its staff out straight away.
- School admins manage teacher accounts. Other admin accounts (reset password, rename, deactivate, delete) are managed from the executive area.
- Requests larger than 16 MB are refused before they are read (imports are limited to 5 MB).
