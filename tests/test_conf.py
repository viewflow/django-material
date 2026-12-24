from unittest import mock

from django.apps import apps
from django.conf import settings
from django.test import TestCase, override_settings

from material import conf
from material.conf import Settings


class TestSettings(TestCase):  # noqa: D101
    def test_custom_autoregister_is_respected(self):
        # Settings.__init__ only merged the WIDGET_RENDERERS key from the
        # user's MATERIAL dict; every other recognized key, including
        # AUTOREGISTER, was silently ignored and the class-level DEFAULTS
        # value survived regardless of what the user configured.
        self.assertFalse(Settings({"AUTOREGISTER": False}).AUTOREGISTER)
        self.assertTrue(Settings({"AUTOREGISTER": True}).AUTOREGISTER)

    def test_widget_renderers_still_merge_when_other_keys_are_present(self):
        # Regression guard: fixing the "other keys are ignored" bug must
        # not break the one key that already worked.
        custom = Settings(
            {
                "AUTOREGISTER": False,
                "WIDGET_RENDERERS": {
                    "django.forms.TextInput": "material.forms.renderers.InputRenderer",
                },
            }
        )
        from django import forms
        from material.forms.renderers import InputRenderer

        self.assertEqual(custom.WIDGET_RENDERERS[forms.TextInput], InputRenderer)


class TestAppConfig(TestCase):
    """The app adds the middleware the pages need."""

    middleware = [
        "material.middleware.SiteMiddleware",
        "material.middleware.HotwireTurboMiddleware",
    ]

    def ready(self, autoregister=True):
        config = apps.get_app_config("material")
        with mock.patch.dict(conf.settings.settings, {"AUTOREGISTER": autoregister}):
            config.ready()
        return settings.MIDDLEWARE

    def test_middleware_is_added_once(self):
        with override_settings(MIDDLEWARE=["first"]):
            self.assertEqual(self.ready(), ["first", *self.middleware])
            self.assertEqual(self.ready(), ["first", *self.middleware])

    def test_middleware_order_of_the_project_is_kept(self):
        middleware = [*reversed(self.middleware), "last"]
        with override_settings(MIDDLEWARE=middleware):
            self.assertEqual(self.ready(), middleware)

    def test_autoregister_can_be_switched_off(self):
        with override_settings(MIDDLEWARE=["first"]):
            self.assertEqual(self.ready(autoregister=False), ["first"])
