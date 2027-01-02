"""Settings. Everything a deployment can change comes from the environment."""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from urllib.parse import unquote, urlsplit

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


def _load_env_file(path: Path) -> None:
    """Read KEY=value lines into the environment without overriding what is already set."""
    if not path.is_file():
        return
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


_load_env_file(REPO_DIR / ".env")


def _flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DATA_DIR = Path(os.environ.get("OPENOPTIMIZE_DATA_DIR") or REPO_DIR / ".cache")


def _check_engine_choices() -> None:
    """The brief builder reads its cache and provider choices from the environment
    itself (docs/decisions/0047). They are checked here, so a mistake stops the
    server when it starts and not a build part-way, after it has paid for a search."""
    from django.core.exceptions import ImproperlyConfigured

    from engine import cache, providers

    try:
        chosen = cache.backend()
    except cache.CacheUnavailable as e:
        raise ImproperlyConfigured(str(e)) from None
    if chosen == "s3" and not os.environ.get("OPENOPTIMIZE_CACHE_S3_BUCKET", "").strip():
        raise ImproperlyConfigured("The s3 cache needs OPENOPTIMIZE_CACHE_S3_BUCKET")
    for role, switch in providers.SWITCHES.items():
        if providers.choice(role) not in providers.offered(role):
            offered = ", ".join(providers.offered(role))
            raise ImproperlyConfigured(f"{switch} must be one of: {offered}")


_check_engine_choices()


def _secret_key() -> str:
    """Use the configured key, or make one once and keep it beside the other local data.

    A fresh `docker compose up` has no key yet, and a key that changed on every start
    would sign everyone out.
    """
    configured = os.environ.get("DJANGO_SECRET_KEY")
    if configured:
        return configured
    path = DATA_DIR / "secret_key"
    if path.is_file():
        return path.read_text("utf-8").strip()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(50)
    path.write_text(key, "utf-8")
    path.chmod(0o600)
    return key


def _database(url: str) -> dict:
    parts = urlsplit(url)
    if parts.scheme not in {"postgres", "postgresql"}:
        raise ValueError("DATABASE_URL must be a postgres:// address")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parts.path.lstrip("/")),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname or "",
        "PORT": str(parts.port or ""),
        "CONN_MAX_AGE": 60,
    }


SECRET_KEY = _secret_key()
# Seals share link tokens, webhook secrets and Google connections in the database
# (docs/decisions/0042, 0044, 0070).
# Changing it keeps links opening but stops them being copied again, and stops every webhook
# sealed with the old key from sending until it is made again or the old key is set back. Slack
# addresses for alerts have to be pasted again (docs/decisions/0214).
LINK_KEY = os.environ.get("OPENOPTIMIZE_LINK_KEY") or SECRET_KEY
DEBUG = _flag("DJANGO_DEBUG")
ALLOWED_HOSTS = _list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = _list("DJANGO_CSRF_TRUSTED_ORIGINS")
ADDON_CORS_ORIGINS = _list("OPENOPTIMIZE_ADDON_ORIGINS")
# The Google Docs sidebar runs in Apps Script's sandbox, whose origin differs for each
# copy of the script, and each Google Doc holds its own copy until the add-on is
# published. Turn this off to allow only the exact origins listed above.
ADDON_APPS_SCRIPT_ORIGINS = _flag("OPENOPTIMIZE_ADDON_APPS_SCRIPT", True)
# Answers the private-network preflight some browsers send before an https page, such
# as the sidebar, calls an install on localhost or a private network. Off unless asked.
ADDON_PRIVATE_NETWORK = _flag("OPENOPTIMIZE_ADDON_PRIVATE_NETWORK")
if DEBUG:
    # The Vite dev server, which passes /api through to Django.
    CSRF_TRUSTED_ORIGINS += ["http://localhost:5173", "http://127.0.0.1:5173"]
    # The Google Docs sidebar dev preview, which calls /api/shared directly over CORS.
    ADDON_CORS_ORIGINS += ["http://localhost:5174", "http://127.0.0.1:5174"]

DATABASES = {
    "default": _database(
        os.environ.get("DATABASE_URL", "postgres://openoptimize:openoptimize@localhost:5432/openoptimize")
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "accounts",
    "briefs",
    # Before publicapi: its rows are locked before webhooks (decision 0068).
    "publishing",
    "publicapi",
    "workspaces",
    "usage",
    "sites",
    "googledata",
    "crawlers",
    "reports",
    "googleindex",
    "webvitals",
    "analytics",
    "bing",
    "portfolio",
    "changes",
    "filters",
    "alerts",
    "sharing",
]

MIDDLEWARE = [
    "config.middleware.ContentSecurityPolicy",
    "config.middleware.SharedLinkCors",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "accounts.sessions.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES: list[dict] = []

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

# Off, the first owner can only be made with `manage.py create_owner` (decision 0058).
SETUP_IN_BROWSER = _flag("OPENOPTIMIZE_SETUP_IN_BROWSER", True)

# Off by default so a first run over plain http on localhost works. Turn on behind https.
_secure_cookies = _flag("OPENOPTIMIZE_SECURE_COOKIES")
SESSION_COOKIE_SECURE = _secure_cookies
CSRF_COOKIE_SECURE = _secure_cookies
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Failed sign-ins allowed per email and per address inside the window, before the
# next attempt is told to wait (docs/decisions/0014).
SIGN_IN_WINDOW_MINUTES = 15
SIGN_IN_ATTEMPTS_PER_EMAIL = 5
SIGN_IN_ATTEMPTS_PER_ADDRESS = 20
# How long an invite link and a password reset link work, unused (docs/decisions/0020).
INVITE_DAYS = 7
RESET_LINK_HOURS = 24
# How long a removed person can be restored before their membership is deleted (decision 0048).
SUSPENDED_DAYS = 90
# How long a workspace export can be downloaded before it is deleted (docs/decisions/0040).
EXPORT_HOURS = 24
# Optional mail for invite and reset links (docs/decisions/0020). With no host or no
# from address, nothing is ever sent and owners copy the links as before.
_mail_host = os.environ.get("OPENOPTIMIZE_MAIL_HOST", "").strip()
DEFAULT_FROM_EMAIL = os.environ.get("OPENOPTIMIZE_MAIL_FROM", "").strip()
MAIL_CONFIGURED = bool(_mail_host and DEFAULT_FROM_EMAIL)
_mail_tls = os.environ.get("OPENOPTIMIZE_MAIL_TLS", "").strip().lower() or "starttls"
# Checked only when mail is on, so a stray setting never stops an install without mail.
if MAIL_CONFIGURED and _mail_tls not in {"starttls", "ssl", "off"}:
    raise ValueError("OPENOPTIMIZE_MAIL_TLS must be starttls, ssl or off")
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": _mail_host,
            "port": int(os.environ.get("OPENOPTIMIZE_MAIL_PORT") or 587),
            "username": os.environ.get("OPENOPTIMIZE_MAIL_USER", ""),
            "password": os.environ.get("OPENOPTIMIZE_MAIL_PASSWORD", ""),
            "use_tls": _mail_tls == "starttls",
            "use_ssl": _mail_tls == "ssl",
            # A mail server that does not answer fails the send instead of holding the request.
            "timeout": 15,
        },
    }
    if MAIL_CONFIGURED
    else {"BACKEND": "django.core.mail.backends.dummy.EmailBackend"}
}
# A Google OAuth client, for reading Search Console (docs/decisions/0070). Without both,
# nothing offers to connect Google. Named for the install, not for Search Console, so other
# Google features can use the same client.
GOOGLE_CLIENT_ID = os.environ.get("OPENOPTIMIZE_GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("OPENOPTIMIZE_GOOGLE_CLIENT_SECRET", "").strip()
# Reverse proxies of your own in front of the app. 0 means none: the address is the
# one that connected, and X-Forwarded-For is ignored because anyone can send it.
TRUSTED_PROXIES = max(0, int(os.environ.get("OPENOPTIMIZE_TRUSTED_PROXIES") or 0))
# Where those proxies connect from. X-Forwarded-For is read only on a request whose
# peer is in one of these networks, so a request sent straight to the app's port,
# past the proxy, is counted by its own address. The default covers loopback, Docker's
# networks and private ranges, where a proxy of your own usually sits.
TRUSTED_PROXY_NETWORKS = _list(
    "OPENOPTIMIZE_TRUSTED_PROXY_NETWORKS",
    "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7",
)


def _limit(name: str, default: int) -> int:
    return max(0, int(os.environ.get(name) or default))


# Whether to ask Google for the icons of websites a brief lists (docs/decisions/0098). Off, each
# shows two letters of its name instead.
SITE_ICONS = _flag("OPENOPTIMIZE_SITE_ICONS", True)
# Whether to read Google's public list of its search updates (docs/decisions/0171).
SEARCH_UPDATES = _flag("OPENOPTIMIZE_SEARCH_UPDATES", True)

# Requests one share link may make in each window. 0 turns a limit off. See
# docs/decisions/0031.
SHARED_LIMIT_WINDOW_SECONDS = 60
SHARED_LIMITS = {
    "read": _limit("OPENOPTIMIZE_SHARED_READS_PER_LINK", 120),
    "save": _limit("OPENOPTIMIZE_SHARED_SAVES_PER_LINK", 120),
    "upload": _limit("OPENOPTIMIZE_SHARED_UPLOADS_PER_LINK", 30),
    # Each image in a draft is its own request, and a page can hold many.
    "image": _limit("OPENOPTIMIZE_SHARED_IMAGES_PER_LINK", 600),
    # A brief that is open asks for the list of site icons again while any are being looked up,
    # up to 16 times a minute.
    "icons": _limit("OPENOPTIMIZE_SHARED_ICONS_PER_LINK", 600),
    # A link to a site's figures works them out each time. Opening one takes about three.
    "figures": _limit("OPENOPTIMIZE_SHARED_FIGURES_PER_LINK", 90),
    # A report works out all its sections in one request.
    "report": _limit("OPENOPTIMIZE_SHARED_REPORTS_PER_LINK", 20),
    # The same, asked for without the link's password. Refused, but it still costs a little.
    "locked": _limit("OPENOPTIMIZE_SHARED_FIGURES_PER_LINK", 90),
}
# Requests one address may make in each window with links that do not work (unknown
# or revoked). Requests with a working link never count here, so one person at a
# shared address cannot stop everyone else there.
SHARED_MISSES_PER_ADDRESS = _limit("OPENOPTIMIZE_SHARED_MISSES_PER_ADDRESS", 60)
# Tries at a link's password in 15 minutes: from one address, and from everyone together. See
# docs/decisions/0232.
SHARED_PASSWORD_WINDOW_SECONDS = 900
SHARED_PASSWORDS_PER_ADDRESS = _limit("OPENOPTIMIZE_SHARED_PASSWORDS_PER_ADDRESS", 10)
SHARED_PASSWORDS_PER_LINK = _limit("OPENOPTIMIZE_SHARED_PASSWORDS_PER_LINK", 100)

# Batches one site may send to its crawler address in each window (docs/decisions/0185).
CRAWLER_BATCHES_PER_SITE = _limit("OPENOPTIMIZE_CRAWLER_BATCHES_PER_SITE", 120)
# Tries at connecting a site to Cloudflare in each window (docs/decisions/0240).
CLOUDFLARE_TRIES_PER_SITE = 5
# The largest log file someone may add. It is read as it arrives and never written to the disk.
CRAWLER_FILE_MAX_BYTES = max(1, int(os.environ.get("OPENOPTIMIZE_CRAWLER_FILE_MAX_MB") or 2000)) * 1_000_000
# How long each single request from a crawler is kept. The totals for each day are kept for good.
CRAWLER_REQUEST_DAYS = max(1, int(os.environ.get("OPENOPTIMIZE_CRAWLER_REQUEST_DAYS") or 90))

LANGUAGE_CODE = "en-au"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# The built frontend. Absent in development, where Vite serves it.
FRONTEND_DIR = Path(os.environ.get("OPENOPTIMIZE_FRONTEND_DIR") or REPO_DIR / "frontend" / "dist")
WHITENOISE_ROOT = FRONTEND_DIR if FRONTEND_DIR.is_dir() else None

# Largest draft the API will store, as JSON bytes.
MAX_DRAFT_BYTES = 2_000_000
# Largest image the API will store, and the most one brief's images may add up to.
# Both are the install owner's to raise: images are kept in the database.
MAX_UPLOAD_BYTES = max(1, int(os.environ.get("OPENOPTIMIZE_MAX_UPLOAD_MB") or 10)) * 1_000_000
MAX_UPLOAD_BYTES_PER_BRIEF = (
    max(1, int(os.environ.get("OPENOPTIMIZE_MAX_UPLOADS_MB_PER_BRIEF") or 250)) * 1_000_000
)
# The most history of one brief's draft that share links' own text may fill (docs/decisions/0128).
MAX_LINK_HISTORY_BYTES_PER_BRIEF = (
    max(1, int(os.environ.get("OPENOPTIMIZE_MAX_LINK_HISTORY_MB_PER_BRIEF") or 250)) * 1_000_000
)
# Briefs one workspace may have queued or building at once. Each costs a search.
MAX_BRIEFS_IN_FLIGHT = 5
# Let webhooks reach plain http and addresses inside private networks, for a receiver on
# the same network as the server. Off unless set, or in development (docs/decisions/0033).
WEBHOOKS_ALLOW_PRIVATE = _flag("OPENOPTIMIZE_WEBHOOKS_ALLOW_PRIVATE", DEBUG)
# The same for connecting a WordPress site (docs/decisions/0068).
PUBLISH_ALLOW_PRIVATE = _flag("OPENOPTIMIZE_PUBLISH_ALLOW_PRIVATE", DEBUG)

_LOG_LEVEL = os.environ.get("OPENOPTIMIZE_LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_tokens": {"()": "config.redact.RedactTokens"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["redact_tokens"]}},
    "root": {"handlers": ["console"], "level": _LOG_LEVEL},
    "loggers": {
        # Receiver URLs can carry secrets in their paths and query strings.
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        # At debug level the storage client prints each request's signed headers.
        "botocore": {"level": "WARNING"},
        "boto3": {"level": "WARNING"},
        "s3transfer": {"level": "WARNING"},
        # Its pool warnings name the shared cache's host.
        "urllib3": {"level": "ERROR"},
        # Django's own handlers would print addresses, link tokens included, without the
        # filter: "Forbidden: <address>" and, in development, each request line.
        "django": {"handlers": ["console"], "level": _LOG_LEVEL, "propagate": False},
        "django.server": {"handlers": ["console"], "level": _LOG_LEVEL, "propagate": False},
        # Every query and its values, session keys and link tokens among them. Never at any log level.
        "django.db.backends": {"level": "WARNING"},
    },
}
