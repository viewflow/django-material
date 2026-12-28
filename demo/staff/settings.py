"""Start the local staff demo with its own SQLite database.

    export DJANGO_SETTINGS_MODULE=demo.staff.settings
    uv run manage.py migrate
    uv run manage.py loaddata users atlas members
    uv run manage.py runserver 127.0.0.1:8002

Use the local demo login (admin/admin). The sample members have no usable
password until an administrator sets one. Use disposable accounts only.
"""

from pathlib import Path

from demo.settings import *  # noqa: F403
from demo.settings import INSTALLED_APPS

ROOT_URLCONF = "demo.staff.urls"
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(__file__).with_name("db.sqlite3"),
    }
}
INSTALLED_APPS = [*INSTALLED_APPS, "demo.staff"]
MEDIA_ROOT = Path(__file__).with_name("media")
SESSION_COOKIE_NAME = "atlas_staff_session"
CSRF_COOKIE_NAME = "atlas_staff_csrf"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
