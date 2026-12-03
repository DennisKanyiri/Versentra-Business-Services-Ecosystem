# UOMS production deployment notes

This guide prepares the Flask server for a reviewed Render deployment. It does
not create Render services, push code, or contain provider credentials.

## Repository contents

Use the root `.gitignore` before the first commit. It excludes the local Python
environment, SQLite files, TLS material, uploads, and generated APKs. Review the
staging list before committing; the existing local database and uploaded files
are application data and must be migrated separately if they are needed in the
production workspace.

The application does not use a dependency manifest from the local virtual
environment. Render should install `requirements.txt`.

## Render service settings

Create a Python web service and a managed PostgreSQL database. Set:

- Build command: `pip install -r requirements.txt`
- Pre-deploy command: `UOMS_SKIP_UPLOAD_STORAGE_SETUP=1 flask --app app db upgrade && UOMS_SKIP_UPLOAD_STORAGE_SETUP=1 flask --app app uoms-seed-reference-data`
- Start command: `gunicorn --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:$PORT app:app`
- Health check path: `/healthz`
- Python runtime: `.python-version`

The pre-deploy command applies reviewed, versioned schema revisions and then
seeds idempotent reference data. App workers never alter the schema during
startup. Render runs pre-deploy commands on a separate instance without access
to an attached disk, so the command skips upload-storage setup. Keep database
changes out of the build command.

### Database migration rollout

The first deployment depends on whether the PostgreSQL database is empty:

- **New empty database:** run `flask --app app db upgrade`, then
  `flask --app app uoms-seed-reference-data`.
- **Existing UOMS database created before Alembic:** take and verify a restorable
  backup first. Point `DATABASE_URL` at that exact database and run
  `flask --app app uoms-baseline-existing-db --confirm-backup` once. The flag
  explicitly confirms the backup; the command refuses empty/already-versioned
  databases, runs the legacy additive upgrades,
  compares the resulting schema with the models, and only stamps the baseline
  when the comparison is clean. Then run `flask --app app db check`.

If running that one-time baseline from a Render pre-deploy command, prefix it
with `UOMS_SKIP_UPLOAD_STORAGE_SETUP=1` because pre-deploy runs without the
persistent disk attached. The baseline command requires the explicit
`--confirm-backup` flag, applies schema compatibility helpers without reseeding
or synchronizing existing reference data, and is never run automatically by
app startup.

Do not run `flask db upgrade` against an existing, unstamped UOMS database: the
initial revision creates the schema for a new database. Do not run the baseline
command on a new empty database. If the legacy schema comparison refuses to
stamp, preserve the backup and reconcile the reported differences before
continuing.

For each future schema change, generate a revision with
`flask --app app db migrate -m "describe change"`, review every operation and
data transformation, test it on a staging copy, run `flask --app app db check`,
then apply it with `flask --app app db upgrade`. Autogeneration is a draft: it
does not safely infer how user data should be transformed. Prefer additive,
backward-compatible changes and an expand/backfill/contract sequence. Do not
remove or rewrite user data in a migration without a deliberate, reviewed data
conversion and a verified backup. The initial baseline is intentionally
irreversible; restore a backup to roll back that baseline.

For a temporary deployment test before provisioning a disk, set
`UOMS_UPLOAD_ROOT=/opt/render/project/src/instance/uoms`. This stores uploads
inside the deployed source tree, which is writable for this test but ephemeral:
uploads can disappear on redeploy or instance replacement. Do not use this path
for production data.

For production storage, attach a persistent disk mounted at `/var/data`, then
set `UOMS_UPLOAD_ROOT=/var/data/uoms`. Property images remain served through
their existing real-estate static URLs from a link into that disk; construction
files use the private `construction` directory on it. Before switching from the
temporary path, copy any test uploads to the matching directories on the disk.
Render's normal service filesystem is ephemeral, so do not leave the temporary
path in place for production data.

Use the database's internal connection string for `DATABASE_URL`. The app
converts Render's `postgresql://` URL to the installed psycopg 3 driver. A
production configuration deliberately refuses to fall back to SQLite.

The one-worker start command keeps the existing process-local OTP and chat rate
limits consistent within the instance. Before running multiple workers or
instances, replace those limits with a shared rate-limit store.

## Environment variables

Set these in Render's service Environment page, not in GitHub:

| Variable | Requirement |
| --- | --- |
| `UOMS_ENV` | Set to `production`; this enables secure session cookies and disables development OTP logging. |
| `UOMS_SECRET_KEY` | Stable random secret of at least 32 characters used to sign sessions and mobile tokens. Do not rotate casually; existing sessions and tokens will be invalidated. |
| `DATABASE_URL` | Render PostgreSQL internal connection string. The application reads this environment variable directly; `SQLALCHEMY_DATABASE_URI` is an internal Flask configuration key, not an environment-variable substitute. |
| `UOMS_UPLOAD_ROOT` | Temporary test: `/opt/render/project/src/instance/uoms`. Production: `/var/data/uoms` with a disk mounted at `/var/data`. |
| `INTEGRATION_ENCRYPTION_KEY` | Stable Fernet key used to encrypt persisted Daraja credentials and STK credential snapshots. Back it up securely; replacing it makes stored encrypted values unreadable. |
| `PUBLIC_BASE_URL` | The public HTTPS Render URL or configured custom domain, without a trailing slash. |
| `DARAJA_CALLBACK_TOKEN` | At least 32 random characters; it protects the provider callback path. |

For UOMS subscription payments, configure the **UOMS platform's own** Daraja
merchant account in these service-level variables:

- `DARAJA_ENV=production`
- `DARAJA_TRANSACTION_TYPE=paybill` or `till`
- `DARAJA_SHORTCODE`
- `DARAJA_CONSUMER_KEY`
- `DARAJA_CONSUMER_SECRET`
- `DARAJA_PASSKEY`

Workspace owners already pay from **Billing → Review Payment**. The server
quotes the selected plan and period, sends the STK prompt to the phone they
choose, and grants workspace access only after the callback and Daraja status
query confirm the matching amount and receipt. These platform charges use the
UOMS shortcode above; they are separate from each property manager's Daraja
credentials for tenant rent collection. The STK prompt now identifies this as
a UOMS workspace subscription.

Before accepting live payments, confirm the plan and add-on prices in
[`app/routes/billing.py`](./app/routes/billing.py) and verify the Daraja account
supports the chosen transaction type. Current plan rates are defined in code,
so changing prices requires a reviewed code change. The one-month trial is
restored; the temporary three-minute testing override is disabled.

OTP delivery also requires provider configuration before those flows are
usable in production:

- Email verification: `RESEND_API_KEY` and `RESEND_FROM_EMAIL` (a verified sender address/domain in Resend). The API key alone is insufficient.
- Mobile SMS and WhatsApp: the relevant `TWILIO_*` variables.
- Optional chatbot: `OPENAI_API_KEY` and `OPENAI_MODEL`.

Use `.env.example` only as a local variable-name reference. For local secret
generation, generate values on a trusted machine and paste them directly into
Render's secret fields. Never commit `.env` or paste real values into source.
Generate `UOMS_SECRET_KEY` with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Use a separate Fernet key for `INTEGRATION_ENCRYPTION_KEY`; do not reuse the
session key. Configure `PUBLIC_BASE_URL` as the final public HTTPS origin before
enabling STK payments.
`UOMS_SKIP_UPLOAD_STORAGE_SETUP=1` belongs only on the pre-deploy command shown
above; do not save it as a persistent service environment variable.

## Data migration and go-live checks

Do not point `DATABASE_URL` at the existing SQLite file: it is a different
database engine. Alembic changes the schema; it does not copy records or media
between SQLite and PostgreSQL. If existing local records are needed in
production, back up the database and media, perform an explicit one-time data
transfer, verify record counts and file links, and then baseline the populated
PostgreSQL database before routing customers to it.

Before inviting paying workspaces, verify login and OTP delivery, owner-only
billing, the exact quote and phone prompt, callback URL reachability, duplicate
receipt handling, payment history, upload persistence across a deploy, and
database backups. Do not enable real Daraja production credentials until
sandbox callbacks and reconciliation have been exercised end to end.
The `stk-reconcile` CLI command is available for retrying pending Daraja
attempts; schedule it as a Render Cron Job (for example, every five minutes)
with the same database and encryption-key environment variables. Prefix its
command with `UOMS_SKIP_UPLOAD_STORAGE_SETUP=1` because the job does not need the
web service's persistent disk.

Unsafe browser requests are checked against the exact request host using their
`Origin` header (or `Referer` fallback), and production requests must originate
from HTTPS. The token-authenticated mobile API and signed/token-protected
provider callbacks use their own authentication and bypass this browser check.
Keep any new external callback explicitly authenticated before exempting it.
The current OTP and chatbot rate limits are process-local; keep the single
worker command above until a shared limiter is added. Simulated mobile payments
are disabled in production. No full automated release test suite was present
during this preparation.
