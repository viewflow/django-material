from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import path
from django.views.generic import TemplateView
from material.urls import AppMenuMixin, Application, Site, Viewset, route


class NestedViewset(Viewset):
    app_name = "nested"
    page_path = path(
        "page/", TemplateView.as_view(template_name="material/base.html"), name="page"
    )


class CityViewset(AppMenuMixin, Viewset):
    index_path = path(
        "", TemplateView.as_view(template_name="material/base.html"), name="index"
    )
    nested_path = route("nested/", NestedViewset())


site = Site(
    title="Test site",
    viewsets=[
        Application(
            app_name="test",
            viewsets=[
                CityViewset(),
            ],
        )
    ],
)

urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    def test_context_injected(self):
        response = self.client.get("/test/city/")
        match = response.wsgi_request.resolver_match

        self.assertTrue(hasattr(match, "site"))
        self.assertEqual(match.site, site)

        self.assertTrue(hasattr(match, "app"))
        self.assertEqual(match.app, site.children[0])

        # App -> Site -> CityViewset
        self.assertTrue(hasattr(match, "viewset"))
        self.assertEqual(match.viewset, site.children[0].children[0])

    def test_nested_viewset_injected(self):
        response = self.client.get("/test/city/nested/page/")
        match = response.wsgi_request.resolver_match

        # App -> Site -> CityViewset -> Nested
        self.assertTrue(hasattr(match, "viewset"))
        self.assertEqual(
            match.viewset, site.children[0].children[0].nested_path.viewset
        )

    def test_registered_application(self):
        portal = Site()

        @portal.register
        class People(Application):
            app_name = "people"
            model = User
            index_path = path(
                "",
                TemplateView.as_view(template_name="material/base.html"),
                name="index",
            )

            def get_object_url(self, request, obj):
                return self.reverse("index")

        (app,) = portal.menu_items()
        self.assertIsInstance(app, People)
        self.assertIs(app.parent, portal)

        class URLs:
            urlpatterns = (path("", portal.urls),)

        with self.settings(ROOT_URLCONF=URLs):
            response = self.client.get("/people/")
            request = response.wsgi_request
            self.assertIs(request.resolver_match.app, app)
            self.assertEqual(portal.get_absolute_url(request, User()), "/people/")

        with self.assertRaisesRegex(RuntimeError, "register"):
            portal.register(People)
