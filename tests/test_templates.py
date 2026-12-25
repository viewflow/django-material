import html5lib
from django.contrib.auth.models import AnonymousUser
from django.shortcuts import render
from django.test import RequestFactory, TestCase, override_settings
from django.urls import path
from django.views.generic import TemplateView
from material.urls import (
    Application,
    AppMenuMixin,
    IndexViewMixin,
    Site,
    Viewset,
    menu_path,
)


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    fixtures = ["users.json"]

    def setUp(self):
        self.request = RequestFactory().get("/")
        self.request.user = AnonymousUser()
        self.validator = html5lib.HTMLParser(strict=True)

    def test_base(self):
        response = render(self.request, "material/base.html", {})
        self.validator.parse(response.content)

    def test_base__snackbar(self):
        response = render(
            self.request,
            "material/base.html",
            {"messages": ["Test message 1", "Rest message 2"]},
        )
        self.assertTrue("material-snackbar-host" in response.content.decode())
        self.validator.parse(response.content)

    def test_base_page(self):
        response = render(self.request, "material/base_page.html", {})
        self.validator.parse(response.content)

    def test_base_page__with_site_menu(self):
        self.assertTrue(self.client.login(username="admin", password="admin"))
        response = self.client.get("/application/test/test/")
        self.assertTrue("Test Application" in response.content.decode())
        self.assertTrue("Test Viewset" in response.content.decode())
        self.validator.parse(response.content)

    def test_menu__boost_disabled(self):
        self.assertTrue(self.client.login(username="admin", password="admin"))
        # In the menu of the site, and in the menu of the application itself
        self.assertInHTML(
            '<material-navigation-item icon="view_module" label="Reports" href="/reports/" hx-boost="false">'
            "</material-navigation-item>",
            self.client.get("/pages/").content.decode(),
        )
        self.assertInHTML(
            '<material-navigation-item icon="view_carousel" label="Test Viewset" href="/reports/test/" active hx-boost="false">'
            "</material-navigation-item>",
            self.client.get("/reports/test/test/").content.decode(),
        )

    def test_menu__current_application(self):
        self.assertTrue(self.client.login(username="admin", password="admin"))
        # It stays marked next to the current page in its own menu
        content = self.client.get("/application/test/test/").content.decode()
        self.assertIn('label="Test Viewset" href="/application/test/" active', content)
        self.assertIn('label="Test Application" href="/application/" active', content)
        self.assertNotIn('label="Reports" href="/reports/" active', content)

    def test_menu_path(self):
        self.assertTrue(self.client.login(username="admin", password="admin"))
        response = self.client.get("/pages/api/")
        content = response.content.decode()

        self.assertInHTML(
            '<material-navigation-item icon="web_asset" label="About" href="/pages/">'
            "</material-navigation-item>",
            content,
        )
        self.assertInHTML(
            '<material-navigation-item icon="code" label="Our API" href="/pages/api/" active>'
            "</material-navigation-item>",
            content,
        )

    def test_lockscreen__404(self):
        response = render(self.request, "404.html", {})
        self.validator.parse(response.content)


class TestViewset(IndexViewMixin, AppMenuMixin, Viewset):
    title = "Test Viewset"
    page_path = path(
        "test/",
        TemplateView.as_view(template_name="material/base_page.html"),
        name="page",
    )


class PagesApplication(Application):
    title = "Pages"
    app_name = "pages"
    urlpatterns = [
        menu_path(
            "",
            TemplateView.as_view(template_name="material/base_page.html"),
            name="index",
            title="About",
        ),
        menu_path(
            "api/",
            TemplateView.as_view(template_name="material/base_page.html"),
            name="api",
            title="Our API",
            icon="code",
        ),
    ]


urlpatterns = [
    path(
        "",
        Site(
            viewsets=[
                PagesApplication(),
                Application(title="Test Application", viewsets=[TestViewset()]),
                Application(
                    title="Reports",
                    app_name="reports",
                    boost_disabled=True,
                    viewsets=[TestViewset()],
                ),
            ]
        ).urls,
    )
]
