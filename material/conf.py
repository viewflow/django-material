"""
Settings for Django Material are all namespaced in the MATERIAL setting.
For example your project's `settings.py` file might look like this:

MATERIAL = {
    'WIDGET_RENDERERS': {
        'django.forms.DateTimeInput': 'myapp.renderers.MyDateTimeRenderer'
    }
}
"""

# Copyright (c) 2017-2024, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.


from copy import deepcopy

from django.conf import settings as django_settings
from django.test.signals import setting_changed
from django.utils.module_loading import import_string

from material.forms import renderers

DEFAULTS = {
    "AUTOREGISTER": True,
    "WIDGET_RENDERERS": renderers.WIDGET_RENDERERS,
}


class Settings(object):
    def __init__(self, custom=None):
        if custom is None:
            custom = getattr(django_settings, "MATERIAL", {})
        self.settings = deepcopy(DEFAULTS)

        for key, value in custom.items():
            if key == "WIDGET_RENDERERS":
                for widget_key, renderer_value in value.items():
                    widget_class, renderer_class = (
                        import_string(widget_key),
                        import_string(renderer_value),
                    )
                    self.settings["WIDGET_RENDERERS"][widget_class] = renderer_class
            elif key in self.settings:
                self.settings[key] = value

    def __getattr__(self, attr):
        if attr not in self.settings:
            raise AttributeError("Invalid material setting: '%s'" % attr)
        return self.settings[attr]


settings = Settings()


def reload_settings(*args, **kwargs):
    global settings
    setting, value = kwargs["setting"], kwargs["value"]
    if setting == "MATERIAL":
        settings = Settings(value)
        renderers.WidgetRenderer._get_renderer_for_class.cache_clear()


setting_changed.connect(reload_settings)
