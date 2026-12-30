"""Plain Django viewsets inside a Material application."""

import cburls
from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import path, resolve
from django.views.generic import TemplateView

from material import DEFAULT, urls


class Issues(cburls.Viewset):
    app_name = "issues"
    index_path = path(
        "", TemplateView.as_view(template_name="tests/issue_list.html"), name="index"
    )
    detail_path = path("<int:pk>/", TemplateView.as_view(), name="detail")


class Projects(urls.Application):
    app_name = "projects"
    issues_path = urls.route("<slug:project>/issues/", Issues())


site = urls.Site(viewsets=[Projects()])
urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class RoutingTests(SimpleTestCase):
    def test_shared_viewset_types_and_defaults(self):
        for name in (
            "BaseViewset",
            "Viewset",
            "ViewsetMeta",
            "IndexViewMixin",
            "route",
        ):
            self.assertIs(getattr(urls, name), getattr(cburls, name))
        self.assertIs(DEFAULT, cburls.DEFAULT)
        self.assertEqual(
            Issues().filter_kwargs(TemplateView, template_name=DEFAULT), {}
        )

    def test_plain_viewset_in_a_material_page(self):
        response = self.client.get("/projects/atlas/issues/")
        self.assertContains(response, 'href="/projects/atlas/issues/42/"')
        self.assertTemplateUsed(response, "material/base_page.html")
        match = response.wsgi_request.resolver_match
        app = site.viewsets[0]
        self.assertIs(match.site, site)
        self.assertIs(match.app, app)
        self.assertIs(match.viewset, app.issues_path.viewset)
        self.assertEqual(
            resolve("/projects/atlas/issues/42/").view_name, "projects:issues:detail"
        )
        self.assertEqual(
            settings.MIDDLEWARE.count("material.middleware.SiteMiddleware"), 1
        )
