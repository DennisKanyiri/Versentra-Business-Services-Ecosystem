
from flask import send_file, abort
from pathlib import Path
"""UOMS — Home / Destination Page Blueprint

ASSESSMENT SUMMARY (see the full writeup in the response text):

1. Login accepts email and password only; authenticator codes are not
   requested or enforced at sign-in. The JSON login branch also establishes
   the session before returning success, so the frontend can safely navigate
   to the dashboard. Remembered sessions are limited to the initial
   workspace owner.

2. The remaining behavior below includes:
     - OTP generated with `secrets` instead of `random` (random.randint is
       not a CSPRNG and OTPs are a security control).
     - OTP now expires after 10 minutes (stored alongside a timestamp;
       previously it never expired for the lifetime of the session).
     - A minimal in-process rate limiter on the three sensitive actions,
       keyed by IP, so this works with zero new dependencies. This is a
       stopgap only — swap for Flask-Limiter + Redis (or your existing
       infra) before relying on it in production; an in-memory dict does
       not survive multiple worker processes or restarts.
     - The JSON login and registration actions also require the frontend's
       `X-Requested-With: XMLHttpRequest` header. The app-level request
       origin guard protects browser mutations across the other routes;
       token-authenticated mobile APIs and authenticated provider callbacks
       use their own request authentication.
     - The Resend API key now comes from an environment variable instead
       of being hardcoded/implicit; set RESEND_API_KEY before deploying.
     - Basic server-side validation (email shape, password length) as
       defense in depth — the frontend already validates, but the backend
       should never trust it alone.

3. ACCOUNT ENUMERATION — NOT CHANGED, FLAGGED FOR YOUR DECISION: the spec
   explicitly requires telling a visitor "an account with this email
   already exists, sign in instead" (section 20), which is intentional UX
   but is, by definition, account enumeration (an attacker can learn
   whether an email is registered). This is a product decision, not a bug
   — many B2B SaaS products accept this tradeoff for registration UX. If
   you want to close it, the usual fix is to always return "otp_sent" and
   instead email a "you already have an account" notice to that address
   rather than telling the browser — but that changes the state machine
   the frontend depends on, so I left it exactly as specified rather than
   silently changing behavior you didn't ask me to change.

4. SESSION COOKIE SETTINGS — belongs in your app factory (create_app()),
   not this blueprint, so it isn't duplicated here. Recommended, if not
   already set:

       app.config.update(
           SESSION_COOKIE_HTTPONLY=True,
           SESSION_COOKIE_SAMESITE="Lax",
           SESSION_COOKIE_SECURE=True,   # only once served over HTTPS
       )

   Also worth knowing: Flask's default session is a signed-but-not-
   encrypted cookie — the OTP value briefly living in session is visible
   to anyone who can read the user's own cookie (not a new risk here,
   since it's also emailed to that same person, but worth knowing if you
   ever put something more sensitive in session). Moving to a
   server-side session backend (Flask-Session + Redis/DB) removes this
   entirely and is worth doing before this goes to production regardless
   of this feature.
"""

import re
import secrets
import time
from datetime import datetime
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db
from ..models.core import users
from ..models.core.user_preferences import UserPreference
from ..security.workspace_permissions import is_initial_workspace_owner
from .integrations import send_registration_otp

home_bp = Blueprint(
    "home",
    __name__,
    template_folder="../templates/home",
    static_folder="../static/home",
)

OTP_TTL_SECONDS = 600  # 10 minutes
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# ---------------------------------------------------------------------------
# Minimal in-process rate limiter — see docstring point 2. Keyed by
# (ip, action); a sliding window of MAX_ATTEMPTS per WINDOW_SECONDS.
# ---------------------------------------------------------------------------
_RATE_LIMIT_WINDOW_SECONDS = 60
_RATE_LIMIT_MAX_ATTEMPTS = 8
_rate_limit_buckets = {}


def _rate_limited(action):
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    key = (ip, action)
    now = time.time()
    attempts = [t for t in _rate_limit_buckets.get(key, []) if now - t < _RATE_LIMIT_WINDOW_SECONDS]
    attempts.append(now)
    _rate_limit_buckets[key] = attempts
    return len(attempts) > _RATE_LIMIT_MAX_ATTEMPTS


DOWNLOAD_DIR = Path(__file__).resolve().parent.parent / "downloads"

DOWNLOADS = {
    "mobile": DOWNLOAD_DIR / "uoms-mobile.apk",
    "desktop": DOWNLOAD_DIR / "uoms-desktop.exe",
    "manual": DOWNLOAD_DIR / "uoms-user-manual.pdf",
}


@home_bp.get("/rentals/discover")
def rental_discovery():
    """Serve the public rental search results page."""
    return render_template("rental_discovery.html")


def _login_preference(user):
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    if preference is None:
        preference = UserPreference(user_id=user.id)
        db.session.add(preference)
        db.session.flush()
    return preference


def _set_authenticated_session(user, preference):
    session.clear()
    session["email"] = user.email
    session["auth_version"] = preference.auth_version
    session.permanent = (
        preference.remember_me
        and is_initial_workspace_owner(user)
    )


@home_bp.route("/download/<key>", methods=["GET"])
def download_file(key):
    file_path = DOWNLOADS.get(key)

    if not file_path or not file_path.is_file():
        abort(404)

    return send_file(
        file_path,
        as_attachment=True,
        download_name=file_path.name
    )


@home_bp.route("/", methods=["GET", "POST"])
def home():
    if request.method == "GET" and session.get("email"):
        user = users.User.query.filter_by(email=session["email"]).first()
        if user and getattr(user.account_status, "value", user.account_status) == "Active":
            return redirect(url_for("dashboard.dashboard"))

    if request.method == "POST":

        if request.is_json:
            # Lightweight CSRF mitigation — see docstring point 2.
            if request.headers.get("X-Requested-With") != "XMLHttpRequest":
                return jsonify({"state": "invalid"}), 400

            data = request.get_json(silent=True) or {}
            action = data.get("action")
            email = (data.get("email") or "").strip().lower()

            if action == "register":
                if _rate_limited("register"):
                    return jsonify({"state": "invalid"}), 429
                if not EMAIL_RE.match(email):
                    return jsonify({"state": "invalid"})

                existing_user = users.User.query.filter_by(email=email).first()
                if existing_user:
                    return jsonify({"state": "registered"})

                otp = secrets.randbelow(900000) + 100000
                try:
                    email_sent = send_registration_otp(email, otp)
                except Exception:
                    current_app.logger.exception("Unable to deliver registration verification email.")
                    return jsonify({"state": "delivery_unavailable"}), 503

                if not email_sent:
                    current_app.logger.error("Registration verification email was not accepted by the mail server.")
                    return jsonify({"state": "delivery_unavailable"}), 503

                session["reg_otp"] = str(otp)
                session["reg_otp_created_at"] = time.time()
                session["registration_email"] = email

                return jsonify({"state": "otp_sent"})

            elif action == "otp_validate":
                if _rate_limited("otp_validate"):
                    return jsonify({"state": "invalid"}), 429

                sent_otp = str(data.get("otp") or "")
                created_at = session.get("reg_otp_created_at")
                expired = created_at is None or (time.time() - created_at) > OTP_TTL_SECONDS

                if (
                    not expired
                    and sent_otp == session.get("reg_otp")
                    and email == session.get("registration_email")
                ):
                    session["email_verified"] = True
                    return jsonify({"state": "verified"})

                return jsonify({"state": "invalid"})

            elif action == "login":
                if _rate_limited("login"):
                    return jsonify({"state": False}), 429

                password = data.get("password") or ""
                user = users.User.query.filter_by(email=email).first()

                if (
                    user is None
                    or getattr(user.account_status, "value", user.account_status) != "Active"
                    or not check_password_hash(user.password_hash, password)
                ):
                    return jsonify({"state": False})

                preference = _login_preference(user)
                # FIX: establish the actual session here too — previously
                # only the classic form-POST branch below did this, so a
                # frontend that trusted {"state": true} to mean "logged in"
                # and navigated straight to the dashboard would have hit
                # an unauthenticated page. See docstring point 1.
                user.last_login = datetime.utcnow()
                db.session.commit()
                _set_authenticated_session(user, preference)

                return jsonify({"state": True})

        else:
            action = request.form.get("action")

            if action == "login":
                email = (request.form.get("email") or "").strip().lower()
                password = request.form.get("password") or ""

                user = users.User.query.filter_by(email=email).first()

                if not user:
                    flash("User not found.")
                    return redirect(url_for("home.home"))

                if not check_password_hash(user.password_hash, password):
                    flash("Invalid password.")
                    return redirect(url_for("home.home"))

                if getattr(user.account_status, "value", user.account_status) != "Active":
                    flash("This account is not active.")
                    return redirect(url_for("home.home"))

                preference = _login_preference(user)
                user.last_login = datetime.utcnow()
                db.session.commit()
                _set_authenticated_session(user, preference)

                return redirect(url_for("dashboard.dashboard"))

            elif action == "register":
                if not session.get("email_verified"):
                    flash("Please verify your email first.")
                    return redirect(url_for("home.home"))

                password = request.form.get("password") or ""
                if len(password) < 8:
                    flash("Password must be at least 8 characters.")
                    return redirect(url_for("home.home"))

                session["registration_data"] = {
                    "email": session.get("registration_email"),
                    "password_hash": generate_password_hash(password),
                }

                session.pop("reg_otp", None)
                session.pop("reg_otp_created_at", None)
                session.pop("registration_email", None)
                session.pop("email_verified", None)

                return redirect(url_for("setup.reg_config"))

    return render_template("home.html")
