import html5lib
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from demo.crud.atlas.models import City, Country, Sea


@override_settings(
    ROOT_URLCONF="demo.urls",
    INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS],
)
class Test(TestCase):
    """The pages of the demo open and are valid HTML."""

    fixtures = ["atlas.json", "users.json"]

    def setUp(self):
        self.client.force_login(User.objects.get(username="admin"))

    def test_pages(self):
        city, country, sea = (
            model.objects.order_by("pk").first().pk for model in (City, Country, Sea)
        )
        for url in (
            "/atlas/city/",
            "/atlas/city/?_search=par",
            "/atlas/city/?_orderby=-population&page=3",
            "/atlas/city/?is_capital=true",
            "/atlas/city/add/",
            f"/atlas/city/{city}/detail/",
            f"/atlas/city/{city}/change/",
            f"/atlas/city/{city}/delete/",
            "/atlas/continent/",
            "/atlas/continent/add/",
            "/atlas/continent/import/",
            "/atlas/continent/Asia/detail/",
            "/atlas/continent/Asia/change/",
            "/atlas/country/",
            f"/atlas/country/{country}/detail/",
            f"/atlas/country/{country}/change/",
            "/atlas/ocean/",
            "/atlas/ocean/Atlantic/detail/",
            "/atlas/sea/",
            "/atlas/sea/add/",
            f"/atlas/sea/{sea}/detail/",
            f"/atlas/sea/{sea}/change/",
            "/forms/",
            "/forms/checkout/",
            "/forms/order/",
            "/forms/wizard/",
            "/accounts/login/",
            "/accounts/profile/",
            "/accounts/password_change/",
            "/accounts/password_change/done/",
            "/accounts/password_reset/",
            "/accounts/password_reset/done/",
            "/accounts/reset/done/",
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                html5lib.HTMLParser(strict=True).parse(response.content)

    def test_panel(self):
        response = self.client.get("/atlas/city/")
        self.assertContains(response, "--mf-brand:#0b4f9e")
        self.assertContains(response, 'data-brand="menu bar"')
        self.assertContains(response, 'brand_areas=("menu", "bar")')

        self.client.cookies["branding"] = (
            "title=The+%22Best%22&colors=%238c1d40+%23ffb000&own=%236a1b9a"
            "&areas=menu&logo=picture"
        )
        response = self.client.get("/atlas/city/")
        self.assertContains(response, "<title>Cities - The &quot;Best&quot;</title>")
        self.assertContains(response, r'title="The \&quot;Best\&quot;"')
        self.assertContains(response, 'style="--own: #6a1b9a"')
        self.assertContains(response, "--mf-brand:#8c1d40")
        self.assertContains(response, 'data-brand="menu"')
        self.assertContains(response, 'tertiary_color="#ffb000"')
        self.assertContains(response, 'class="demo-picture"')

        # A page outside of the site
        response = self.client.get("/accounts/login/")
        self.assertContains(response, "--mf-brand:#8c1d40")

    def test_panel_with_a_wrong_cookie(self):
        wrong = "title=+&colors=red;}</style>&own=red&areas=footer&logo=1"
        for cookie in ("", wrong, "%ff%00"):
            with self.subTest(cookie=cookie):
                self.client.cookies["branding"] = cookie
                response = self.client.get("/atlas/city/")
                self.assertNotContains(response, "--mf-brand")
                self.assertNotContains(response, "<body data-brand")
                self.assertContains(response, "<title>Cities - Atlas</title>")

    def test_forms_with_errors(self):
        for url in ("/atlas/sea/add/", "/forms/", "/forms/checkout/", "/forms/order/"):
            with self.subTest(url=url):
                response = self.client.post(url, {})
                self.assertContains(response, "This field is required.")
                html5lib.HTMLParser(strict=True).parse(response.content)
