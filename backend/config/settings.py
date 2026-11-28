import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env(path: Path) -> None:
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


_load_env(BASE_DIR / ".env")
env = os.environ.get

DEBUG = env("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = env("DJANGO_SECRET_KEY") or ("dev-insecure-key-change-me-0123456789abcdefghijklmnop" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be set in production.")
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "drf_spectacular",
    "apps.tenancy",
    "apps.accounts",
    "apps.academics",
    "apps.timetables",
    "apps.substitutions",
    "apps.notifications",
    "apps.ai",
    "apps.reports",
]

MIDDLEWARE = [
    "config.health.HealthCheckMiddleware",  # answers load-balancer probes before host/HTTPS checks
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"

def _database_from_url(url: str) -> dict:
    """postgresql://user:password@host:port/name?sslmode=require (Render, Neon, Supabase, Railway...)."""
    from urllib.parse import parse_qs, unquote, urlparse

    u = urlparse(url)
    return {"NAME": unquote(u.path.lstrip("/")), "USER": unquote(u.username or ""), "PASSWORD": unquote(u.password or ""),
            "HOST": u.hostname or "", "PORT": str(u.port or 5432), "OPTIONS": {k: v[0] for k, v in parse_qs(u.query).items()}}


_db = _database_from_url(env("DATABASE_URL")) if env("DATABASE_URL") else {
    "NAME": env("DB_NAME", "timetable"), "USER": env("DB_USER", "tt_app"), "PASSWORD": env("DB_PASSWORD", ""),
    "HOST": env("DB_HOST", "127.0.0.1"), "PORT": env("DB_PORT", "5432"), "OPTIONS": {}}
DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "CONN_MAX_AGE": 60, "CONN_HEALTH_CHECKS": True, **_db}}
# SELECT-only connection used exclusively by the AI chatbot tools. The role is created by `manage.py setup_readonly_role`
# (run at startup), scripts/dev_setup.sh or deploy/postgres/init-roles.sh; grants + row-level security by apps.ai.
DATABASES["readonly"] = {
    **DATABASES["default"],
    "USER": env("READONLY_DB_USER", "tt_readonly"),
    "PASSWORD": env("READONLY_DB_PASSWORD", ""),
    "CONN_MAX_AGE": 0,
    "OPTIONS": {**_db["OPTIONS"], "options": "-c default_transaction_read_only=on -c statement_timeout=5000"},
    "TEST": {"MIRROR": "default"},
}

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
CONTENT_SECURITY_POLICY = env("CONTENT_SECURITY_POLICY", "; ".join([
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com", "img-src 'self' data: blob:", "connect-src 'self'",
    "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'", "object-src 'none'"]))
FRONTEND_DIST = Path(env("FRONTEND_DIST", str(BASE_DIR / "frontend_dist")))
STATICFILES_DIRS = [FRONTEND_DIST] if FRONTEND_DIST.exists() else []
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage" if not DEBUG
                            else "django.contrib.staticfiles.storage.StaticFilesStorage"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.TenantJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.tenancy.pagination.Pagination",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],  # applies to views with throttle_scope
    "DEFAULT_THROTTLE_RATES": {
        "auth": env("AUTH_THROTTLE", "120/min"),  # per IP: sign-in and sign-up (campuses often share one IP)
        "login": env("LOGIN_THROTTLE", "10/min"),  # per account: failed/successful sign-in attempts
        "refresh": env("REFRESH_THROTTLE", "600/min"),  # per IP: silent token refresh on page loads
        "ai": env("AI_THROTTLE", "20/min"),  # per user
    },
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "USER_ID_FIELD": "id",
}
REFRESH_COOKIE = {"name": "tt_refresh", "path": "/api/v1/auth/", "secure": not DEBUG, "samesite": "Strict"}
SILENCED_SYSTEM_CHECKS = ["drf_spectacular.W001", "drf_spectacular.W002"]  # schema hints for plain APIViews
SPECTACULAR_SETTINGS = {"TITLE": "Institution Timetable Engine API", "VERSION": "1.0.0"}

REDIS_URL = env("REDIS_URL", "redis://127.0.0.1:6379/0")
# Rate limits must be shared by all gunicorn workers, so production uses Redis; development/tests use local memory.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
          if env("USE_REDIS_CACHE", "0" if DEBUG else "1") == "1"
          else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = None
CELERY_TASK_ALWAYS_EAGER = env("CELERY_TASK_ALWAYS_EAGER", "0") == "1"
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
AI_PROVIDER = env("AI_PROVIDER", "")  # openai | groq | gemini | "" (disabled)
AI_API_KEY = env("AI_API_KEY", "")
AI_MODEL = env("AI_MODEL", "")
AI_BASE_URL = env("AI_BASE_URL", "")
AI_TIMEOUT = int(env("AI_TIMEOUT", "30"))
SOLVER_WORKERS = int(env("SOLVER_WORKERS", str(min(8, os.cpu_count() or 1))))
SOLVER_MAX_SECONDS = int(env("SOLVER_MAX_SECONDS", "600"))

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env("DJANGO_SSL_REDIRECT", "1") == "1"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env("DJANGO_HSTS_SUBDOMAINS", "0") == "1"
    SECURE_HSTS_PRELOAD = env("DJANGO_HSTS_PRELOAD", "0") == "1"
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {"django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}
