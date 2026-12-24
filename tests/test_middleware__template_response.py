from django.template.response import TemplateResponse
from django.test import TestCase, override_settings
from django.urls import path
from material.urls import Application, Site


def bare_view(request):
    # A TemplateResponse built with no `context` argument -- context_data
    # stays None until render() runs, unlike Django's own generic views
    # (which always pass a dict via get_context_data()).
    return TemplateResponse(request, "material/base.html")


class ContextInjectingApplication(Application):
    def get_context_data(self, request):
        return {"custom_key": "value"}


site = Site(
    title="Test context site",
    viewsets=[
        ContextInjectingApplication(
            app_name="ctx",
            urlpatterns=[path("bare/", bare_view, name="bare")],
        )
    ],
)

urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    def test_process_template_response_does_not_crash_on_none_context_data(self):
        # SiteMiddleware.process_template_response did
        # `if key in response.context_data` with no None guard. A
        # TemplateResponse built without an explicit context (context_data
        # is None until render() runs) crashed with TypeError as soon as
        # the app injected any context data.
        response = self.client.get("/ctx/bare/")

        self.assertEqual(response.status_code, 200)
