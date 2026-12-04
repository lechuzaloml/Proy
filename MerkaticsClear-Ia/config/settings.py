import os
from pathlib import Path
from urllib.parse import urlsplit

import pymysql
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured
from subscriptions.configuracion import validar_clave_sandbox

pymysql.install_as_MySQLdb()

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured("Configura SECRET_KEY en Merkatics2Django/.env.")

DEBUG = os.getenv("DEBUG", "False").strip().lower() in {"1", "true", "yes", "on"}
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

for deployment_url in (
    os.getenv("APP_URL", "").strip(),
    os.getenv("VERCEL_URL", "").strip(),
):
    if not deployment_url:
        continue
    if "://" not in deployment_url:
        deployment_url = f"https://{deployment_url}"
    try:
        parsed_url = urlsplit(deployment_url)
    except ValueError:
        continue
    if parsed_url.hostname:
        ALLOWED_HOSTS.append(parsed_url.hostname)
        origin = f"{parsed_url.scheme}://{parsed_url.hostname}"
        if parsed_url.port:
            origin = f"{origin}:{parsed_url.port}"
        if origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(origin)

ALLOWED_HOSTS = list(dict.fromkeys(ALLOWED_HOSTS))
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(CSRF_TRUSTED_ORIGINS))

STRIPE_SECRET_KEY = validar_clave_sandbox(
    os.getenv("STRIPE_SECRET_KEY", "").strip()
)
STRIPE_PRICE_ID = os.getenv("STRIPE_PRICE_ID", "").strip()
STRIPE_PRICE_IDS = {
    plan: os.getenv(f"STRIPE_PRICE_ID_{plan.upper()}", "").strip()
    or STRIPE_PRICE_ID
    for plan in ("inicial", "pro", "avanzado")
}
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
if not STRIPE_PRICE_ID or not STRIPE_WEBHOOK_SECRET:
    raise ImproperlyConfigured(
        "Configura STRIPE_PRICE_ID y STRIPE_WEBHOOK_SECRET para Stripe Sandbox."
    )
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
CRON_SECRET = os.getenv("CRON_SECRET", "").strip()
INTEGRATIONS_ENCRYPTION_KEY = os.getenv(
    "INTEGRATIONS_ENCRYPTION_KEY", ""
).strip()

INSTALLED_APPS = [
    "django.contrib.staticfiles",
    "django.contrib.sessions",
    "django.contrib.messages",
    "core",
    "users",
    "workspaces",
    "funnels",
    "contacts",
    "subscriptions",
    "gemini_assistant",
    "integrations",
    "notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "users.middleware.UsuarioMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.csrf",
                "django.contrib.messages.context_processors.messages",
                "users.context_processors.private_navigation",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"

mysql_options = {
    "charset": "utf8mb4",
    "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
}
mysql_ssl_ca = os.getenv("MYSQL_SSL_CA", "").strip()
mysql_ssl = os.getenv("MYSQL_SSL", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
if mysql_ssl_ca:
    mysql_options["ssl"] = {"ca": mysql_ssl_ca}
elif mysql_ssl:
    mysql_options["ssl"] = {}

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.getenv("MYSQL_NAME", "").strip(),
        "USER": os.getenv("MYSQL_USER", "").strip(),
        "PASSWORD": os.getenv("MYSQL_PASSWORD", ""),
        "HOST": os.getenv("MYSQL_HOST", "").strip(),
        "PORT": os.getenv("MYSQL_PORT", "").strip(),
        "OPTIONS": mysql_options,
        "CONN_MAX_AGE": 0,
    }
}

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "core.storage.ExternalStorageRequired",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
FILE_UPLOAD_HANDLERS = [
    "django.core.files.uploadhandler.MemoryFileUploadHandler",
]

CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "no-referrer-when-downgrade"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin-allow-popups"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31_536_000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
