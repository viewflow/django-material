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
    detail_path = path(
        "<int:pk>/",
        TemplateView.as_view(template_name="tests/issue_list.html"),
        name="detail",
    )


class Projects(urls.Application):
    app_name = "projects"
    issues_path = urls.route("<slug:project>/issues/", Issues())


class Archive(Projects):
    """The same plain views, closed to everyone."""

    app_name = "archive"

    def has_view_permission(self, user, obj=None):
        return False


site = urls.Site(viewsets=[Projects(), Archive()])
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

    def test_application_permission_applies_to_plain_views(self):
        for name, status in (("projects", 200), ("archive", 403)):
            for page in ("", "42/"):
                url = f"/{name}/atlas/issues/{page}"
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, status)
        projects, archive = (app.issues_path.viewset for app in site.viewsets)
        kwargs = {"project": "atlas", "pk": 42}
        self.assertEqual(
            projects.reverse("detail", kwargs=kwargs), "/projects/atlas/issues/42/"
        )
        self.assertEqual(
            archive.reverse("detail", kwargs=kwargs), "/archive/atlas/issues/42/"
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
