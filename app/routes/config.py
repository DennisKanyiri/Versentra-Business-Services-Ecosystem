"""Central environment-backed configuration for the UOMS server.

Provider secrets are intentionally read only from the process environment. Do
not put placeholder or live provider keys in this file or in source control.
"""

import os


def _value(name, default=""):
    return os.environ.get(name, default).strip()


def load_app_config(database_uri):
    """Return Flask settings from the environment without inventing secrets."""
    environment = _value("UOMS_ENV", "development").casefold()
    if environment not in {"development", "production"}:
        raise RuntimeError("UOMS_ENV must be either development or production.")
    # DATABASE_URL is the preferred deployment setting (and Render's usual
    # PostgreSQL variable name). Accept SQLALCHEMY_DATABASE_URI as a
    # compatibility alias for deployments that already use Flask's config
    # key as their environment variable.
    database_env_uri = _value("DATABASE_URL") or _value("SQLALCHEMY_DATABASE_URI")
    configured_database_uri = database_env_uri or database_uri
    if configured_database_uri.startswith("postgres://"):
        configured_database_uri = "postgresql://" + configured_database_uri[len("postgres://"):]
    if configured_database_uri.startswith("postgresql://"):
        # Render supplies the generic PostgreSQL URL. Use psycopg v3 explicitly
        # so the app does not silently depend on the legacy psycopg2 driver.
        configured_database_uri = "postgresql+psycopg://" + configured_database_uri[len("postgresql://"):]
    if environment == "production":
        if not database_env_uri:
            raise RuntimeError(
                "DATABASE_URL (or SQLALCHEMY_DATABASE_URI) must point to the production PostgreSQL database."
            )
        if not configured_database_uri.startswith("postgresql+psycopg://"):
            raise RuntimeError(
                "The production database environment variable must use PostgreSQL."
            )
        if len(_value("UOMS_SECRET_KEY")) < 32:
            raise RuntimeError("UOMS_SECRET_KEY must contain at least 32 characters in production.")

    raw_skip_upload_setup = os.environ.get("UOMS_SKIP_UPLOAD_STORAGE_SETUP", "")
    return {
        "SQLALCHEMY_DATABASE_URI": configured_database_uri,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "UOMS_ENV": environment,
        "UOMS_SKIP_UPLOAD_STORAGE_SETUP": (
            raw_skip_upload_setup.strip().casefold() in {"1", "true", "yes", "on"}
        ),
        "UOMS_UPLOAD_ROOT": _value("UOMS_UPLOAD_ROOT"),
        "UOMS_SECRET_KEY": _value("UOMS_SECRET_KEY"),
        "UOMS_SUPPORT_ADMIN_EMAILS": _value("UOMS_SUPPORT_ADMIN_EMAILS"),
        "RESEND_API_KEY": _value("RESEND_API_KEY"),
        "RESEND_FROM_EMAIL": _value("RESEND_FROM_EMAIL"),
        "TWILIO_ACCOUNT_SID": _value("TWILIO_ACCOUNT_SID"),
        "TWILIO_AUTH_TOKEN": _value("TWILIO_AUTH_TOKEN"),
        "TWILIO_SMS_FROM": _value("TWILIO_SMS_FROM"),
        "TWILIO_MESSAGING_SERVICE_SID": _value("TWILIO_MESSAGING_SERVICE_SID"),
        "TWILIO_WHATSAPP_FROM": _value("TWILIO_WHATSAPP_FROM"),
        "PUBLIC_BASE_URL": _value("PUBLIC_BASE_URL").rstrip("/"),
        "DARAJA_ENV": _value("DARAJA_ENV", "sandbox").casefold(),
        "DARAJA_TRANSACTION_TYPE": _value("DARAJA_TRANSACTION_TYPE", "paybill").casefold(),
        "DARAJA_CONSUMER_KEY": _value("DARAJA_CONSUMER_KEY"),
        "DARAJA_CONSUMER_SECRET": _value("DARAJA_CONSUMER_SECRET"),
        "DARAJA_SHORTCODE": _value("DARAJA_SHORTCODE"),
        "DARAJA_PASSKEY": _value("DARAJA_PASSKEY"),
        "DARAJA_CALLBACK_TOKEN": _value("DARAJA_CALLBACK_TOKEN"),
        "DARAJA_CALLBACK_ALLOWED_IPS": _value("DARAJA_CALLBACK_ALLOWED_IPS"),
        "INTEGRATION_ENCRYPTION_KEY": _value("INTEGRATION_ENCRYPTION_KEY"),
        "DARAJA_CONNECT_TIMEOUT_SECONDS": _value("DARAJA_CONNECT_TIMEOUT_SECONDS", "4"),
        "DARAJA_READ_TIMEOUT_SECONDS": _value("DARAJA_READ_TIMEOUT_SECONDS", "12"),
        "DARAJA_MAX_AMOUNT": _value("DARAJA_MAX_AMOUNT", "150000"),
        "STK_DUPLICATE_WINDOW_SECONDS": _value("STK_DUPLICATE_WINDOW_SECONDS", "90"),
        "TWILIO_TIMEOUT_SECONDS": _value("TWILIO_TIMEOUT_SECONDS", "8"),
        "RESEND_TIMEOUT_SECONDS": _value("RESEND_TIMEOUT_SECONDS", "8"),
        "OPENAI_API_KEY": _value("OPENAI_API_KEY"),
        "OPENAI_MODEL": _value("OPENAI_MODEL"),
        "OPENAI_TIMEOUT_SECONDS": _value("OPENAI_TIMEOUT_SECONDS", "20"),
        "CHATBOT_RATE_LIMIT": _value("CHATBOT_RATE_LIMIT", "20"),
        "CHATBOT_RATE_WINDOW_SECONDS": _value("CHATBOT_RATE_WINDOW_SECONDS", "600"),
    }


def is_production():
    return _value("UOMS_ENV", "development").casefold() == "production"
