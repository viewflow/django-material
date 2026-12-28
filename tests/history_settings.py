"""Exercise optional history providers without installing Django admin."""

from .settings import *  # noqa: F403
from .settings import INSTALLED_APPS, MIDDLEWARE

INSTALLED_APPS = [app for app in INSTALLED_APPS if app != "django.contrib.admin"] + [
    "simple_history",
    "reversion",
    "auditlog",
]
MIDDLEWARE = [
    *MIDDLEWARE,
    "simple_history.middleware.HistoryRequestMiddleware",
    "reversion.middleware.RevisionMiddleware",
    "auditlog.middleware.AuditlogMiddleware",
]
