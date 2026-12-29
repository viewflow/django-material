"""Settings of the demo project, `python manage.py runserver` starts it."""

import os
from pathlib import Path

from django.conf import global_settings
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "django-insecure-development-key-change-in-production"

DEBUG = True

ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "demo.branding",  # Goes before the package, its templates extend those
    "material",
    "demo.crud.atlas",
    "demo.forms",
    "django_filters",
    "drf_spectacular_sidecar",
    "import_export",
    "formtools",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
]

SECURE_CSP = {"default-src": [CSP.SELF]}

ROOT_URLCONF = "demo.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "demo.wsgi.application"

if os.environ.get("MATERIAL_GIS"):
    # The map uses the GeoDjango form fields with the normal SQLite demo.
    INSTALLED_APPS.append("django.contrib.gis")
    GDAL_LIBRARY_PATH = os.environ.get("GDAL_LIBRARY_PATH")
    GEOS_LIBRARY_PATH = os.environ.get("GEOS_LIBRARY_PATH")

if database := os.environ.get("MATERIAL_POSTGRES_DB"):
    # Use libpq's PGHOST, PGPORT and PGUSER for the optional Atlas search demo.
    INSTALLED_APPS.append("django.contrib.postgres")
    DATABASES = {
        "default": {"ENGINE": "django.db.backends.postgresql", "NAME": database}
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if opensearch_url := os.environ.get("MATERIAL_OPENSEARCH_URL"):
    INSTALLED_APPS.append("django_opensearch_dsl")
    OPENSEARCH_DSL = {"default": {"hosts": [opensearch_url]}}
elif elasticsearch_url := os.environ.get("MATERIAL_ELASTICSEARCH_URL"):
    INSTALLED_APPS.append("django_elasticsearch_dsl")
    ELASTICSEARCH_DSL = {"default": {"hosts": elasticsearch_url}}
elif index_path := os.environ.get("MATERIAL_HAYSTACK_PATH"):
    INSTALLED_APPS.append("haystack")
    HAYSTACK_CONNECTIONS = {
        "default": {
            "ENGINE": "haystack.backends.whoosh_backend.WhooshEngine",
            "PATH": index_path,
        }
    }

FIXTURE_DIRS = [BASE_DIR / "demo" / "fixtures"]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "static"
STORAGES = {
    **global_settings.STORAGES,
    "staticfiles": {"BACKEND": "demo.storage.DemoStaticFilesStorage"},
}

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

LOGIN_REDIRECT_URL = "/"
