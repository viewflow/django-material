import html5lib
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from demo.crud.atlas.models import City, Country, Sea


@override_settings(ROOT_URLCONF="demo.urls")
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

    def test_forms_with_errors(self):
        for url in ("/atlas/sea/add/", "/forms/", "/forms/checkout/", "/forms/order/"):
            with self.subTest(url=url):
                response = self.client.post(url, {})
                self.assertContains(response, "This field is required.")
                html5lib.HTMLParser(strict=True).parse(response.content)
