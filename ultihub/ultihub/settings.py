from pathlib import Path
from typing import Any

import environ
import sentry_sdk
from django.contrib import messages
from sentry_sdk.integrations.django import DjangoIntegration

env = environ.Env()

# Import ddtrace auto-instrumentation only in production
if env.str("ENVIRONMENT", default="dev") == "prod":
    import ddtrace.auto  # noqa

# BASE SETTINGS ---------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
ENVIRONMENT = env.str("ENVIRONMENT")
SECRET_KEY = env.str("SECRET_KEY")
APPLICATION_DOMAIN = env.str("APPLICATION_DOMAIN")
ALLOWED_HOSTS = [APPLICATION_DOMAIN]
# Absolute base for links built outside a request cycle (e-mails, notifications)
BASE_URL = (
    f"https://{APPLICATION_DOMAIN}"
    if ENVIRONMENT == "prod"
    else f"http://{APPLICATION_DOMAIN}:8000"
)
FORMS_URLFIELD_ASSUME_HTTPS = True
ORIGINAL_EVIDENCE_LOGIN = env.str("ORIGINAL_EVIDENCE_LOGIN")
ORIGINAL_EVIDENCE_PASSWORD = env.str("ORIGINAL_EVIDENCE_PASSWORD")
MEMBER_NOTIFICATION_EMAIL = env.str("MEMBER_NOTIFICATION_EMAIL")
SENTRY_DSN = env.str("SENTRY_DSN", default="")

if ENVIRONMENT == "prod":
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    CSRF_TRUSTED_ORIGINS = [f"https://{APPLICATION_DOMAIN}"]
    # HSTS: instruct browsers to always use HTTPS. The nginx-proxy handles the
    # HTTP->HTTPS redirect; setting HSTS here guarantees it at the application level.
    SECURE_HSTS_SECONDS = 31536000  # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # Prevent browsers from MIME-sniffing responses away from the declared content type.
    SECURE_CONTENT_TYPE_NOSNIFF = True

    from sentry_sdk.types import Event

    def _sentry_before_send(event: Event, hint: dict[str, Any]) -> Event | None:
        from core.tasks import RetriableEmailError

        exc_info = hint.get("exc_info")
        if exc_info and issubclass(exc_info[0], RetriableEmailError):
            return None
        return event

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(),
        ],
        # Do not send PII by default: no IP addresses, no cookies and no
        # request bodies (which may contain members' personal data such as
        # birth numbers, addresses or emails). The only identifier we keep is
        # the signed-in agent's email, attached via SentryUserMiddleware.
        send_default_pii=False,
        # Never capture HTTP request bodies, so members' PII submitted in forms
        # (birth_number, street, postal_code, dates of birth, etc.) can never
        # be transmitted to Sentry.
        max_request_body_size="never",
        before_send=_sentry_before_send,
    )

# APPLICATION DEFINITION ------------------------------------------------------
INSTALLED_APPS = [
    "api.apps.ApiConfig",
    "clubs.apps.ClubsConfig",
    "competitions.apps.CompetitionsConfig",
    "core.apps.CoreConfig",
    "finance.apps.FinanceConfig",
    "international_tournaments.apps.InternationalTournamentsConfig",
    "members.apps.MembersConfig",
    "tournaments.apps.TournamentsConfig",
    "users.apps.UsersConfig",
    "voting.apps.VotingConfig",
    # 3rd party
    "solo",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "crispy_bootstrap5",
    "crispy_forms",
    "dbbackup",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.humanize",
    "django.contrib.messages",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.staticfiles",
    "django_extensions",
    "huey.contrib.djhuey",
    "django_filters",
    "django_htmx",
    "auditlog",
    "guardian",
    "rangefilter",
    "django.contrib.postgres",
    "rest_framework",
    "rest_framework.authtoken",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.SentryUserMiddleware",
    "auditlog.middleware.AuditlogMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "core.middleware.HtmxMessageMiddleware",
]
ROOT_URLCONF = "ultihub.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "clubs.context_processors.notifications",
                "users.context_processors.user_managed_clubs",
                "core.context_processors.app_settings",
            ],
        },
    },
]
WSGI_APPLICATION = "ultihub.wsgi.application"

MESSAGE_TAGS = {
    messages.DEBUG: "bg-light debug",
    messages.INFO: "text-white bg-primary info",
    messages.SUCCESS: "text-white bg-success success",
    messages.WARNING: "text-dark bg-warning warning",
    messages.ERROR: "text-white bg-danger error",
}

# DATABASE --------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env.str("DATABASE_NAME"),
        "USER": env.str("DATABASE_USER"),
        "PASSWORD": env.str("DATABASE_PASSWORD"),
        "HOST": env.str("DATABASE_HOST"),
        "PORT": "5432",
        # Reuse DB connections across requests to avoid opening a new connection every time
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}

# DBBACKUP SETTINGS -----------------------------------------------------------
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
    "dbbackup": {
        "BACKEND": "storages.backends.dropbox.DropboxStorage",
        "OPTIONS": {
            "app_key": env.str("DROPBOX_APP_KEY"),
            "app_secret": env.str("DROPBOX_APP_SECRET"),
            "oauth2_refresh_token": env.str("DROPBOX_OAUTH2_REFRESH_TOKEN"),
        },
    },
}

# AUTHENTICATION ---------------------------------------------------------------
SITE_ID = 1
LOGIN_URL = "/"
LOGIN_REDIRECT_URL = "/"
ACCOUNT_EMAIL_VERIFICATION = "none"
SOCIALACCOUNT_ADAPTER = "users.adapters.SocialAccountAdapter"
SOCIALACCOUNT_ONLY = True
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*", "password1*", "password2*"]
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
    "guardian.backends.ObjectPermissionBackend",
]
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "APP": {
            "client_id": env.str("GOOGLE_CLIENT_ID"),
            "secret": env.str("GOOGLE_CLIENT_SECRET"),
        },
        "AUTH_PARAMS": {
            "access_type": "online",
        },
    }
}

# INTERNATIONALIZATION --------------------------------------------------------
# https://docs.djangoproject.com/en/5.1/topics/i18n/
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/Prague"
USE_I18N = False
USE_TZ = True

# Project-wide default date/time output formats. With localization always on in
# Django 5.x, a bare DATE_FORMAT setting is overridden by the active locale, so
# the defaults are provided via a format module instead (see ultihub/formats).
# Only the output formats are overridden here; input formats, number grouping,
# etc. still fall back to the built-in en_GB locale.
FORMAT_MODULE_PATH = ["ultihub.formats"]

# STATIC FILES ----------------------------------------------------------------
# The source tree and the collected output must stay separate directories, so
# collectstatic --clear can wipe the output without deleting the sources.
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR.parent / "static"]
STATIC_ROOT = Path("/app/staticfiles")
WEBPACK_DIST_DIR = Path(STATIC_ROOT) / "dist"

if ENVIRONMENT == "dev":
    WEBPACK_DIST_DIR = BASE_DIR.parent / "static" / "dist"

# DJANGO ----------------------------------------------------------------------
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# LOGGING ---------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "format": (
                "%(asctime)s %(levelname)s %(message)s %(name)s"
                " %(dd.service)s %(dd.env)s %(dd.version)s %(dd.trace_id)s %(dd.span_id)s"
            ),
        },
        "simple": {"format": "%(levelname)s %(name)s: %(message)s"},
    },
    "loggers": {
        "": {  # Root logger
            "handlers": ["console"],
            "level": "INFO",
            "propagate": True,
        },
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "ddtrace": {
            "handlers": ["console"],
            "level": "WARNING",
        },
        "gunicorn": {
            "level": "INFO",
            "handlers": ["console"],
            "propagate": False,
        },
    },
}

if ENVIRONMENT == "prod":
    LOGGING.update(
        {
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "json",
                },
            }
        }
    )
else:
    LOGGING.update(
        {
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "simple",
                },
            }
        }
    )

# TESTING AND DEBUG ----------------------------------------------------------
DEBUG = env.bool("DEBUG", ENVIRONMENT in ["dev", "test"])

# Debug toolbar must only run in local development, never in test or prod.
if ENVIRONMENT == "dev":
    INSTALLED_APPS = [
        *INSTALLED_APPS,
        "debug_toolbar",
    ]
    MIDDLEWARE = [
        "debug_toolbar.middleware.DebugToolbarMiddleware",
        *MIDDLEWARE,
    ]

# CRISPY FORMS ----------------------------------------------------------------
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

# EMAIL SETTINGS --------------------------------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = "smtp.gmail.com"
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")

# HUEY SETTINGS ---------------------------------------------------------------
HUEY = {
    "huey_class": "huey.RedisHuey",
    "name": DATABASES["default"]["NAME"],
    "immediate": ENVIRONMENT == "test",  # run synchronously in tests
    "connection": {
        "host": "redis",
    },
    "consumer": {
        "workers": 1,  # there is still low traffic, so we can use only one worker
    },
}

# REST FRAMEWORK --------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
    ],
}

# FAKTUROID -------------------------------------------------------------------
FAKTUROID_CLIENT_ID = env.str("FAKTUROID_CLIENT_ID")
FAKTUROID_CLIENT_SECRET = env.str("FAKTUROID_CLIENT_SECRET")
FAKTUROID_SLUG = env.str("FAKTUROID_SLUG")
FAKTUROID_BASE_URL = "https://app.fakturoid.cz/api/v3"
FAKTUROID_USER_AGENT = "CAUF evidence (marek.dostal@frisbee.cz)"

# APPLICATION SETTINGS --------------------------------------------------------
# National team club ID for international tournament roster management
NATIONAL_TEAM_CLUB_ID = env.int("NATIONAL_TEAM_CLUB_ID", default=33)
