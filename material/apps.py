# Copyright (c) 2017-2026, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from django.apps import AppConfig
from django.conf import settings as django_settings


class MaterialConfig(AppConfig):
    """Default application config, adds the middleware the pages need."""

    name = "material"
    verbose_name = "Django Material"

    def ready(self):
        from .conf import settings

        if settings.AUTOREGISTER:
            for middleware in (
                "material.middleware.SiteMiddleware",
                "material.middleware.HotwireTurboMiddleware",
            ):
                if middleware not in django_settings.MIDDLEWARE:
                    django_settings.MIDDLEWARE = [
                        *django_settings.MIDDLEWARE,
                        middleware,
                    ]
