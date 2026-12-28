from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse


@override_settings(ROOT_URLCONF="demo.urls")
class SwaggerViewTests(TestCase):
    fixtures = ["users.json", "atlas.json"]

    def test_atlas_permission_protects_the_page_schema_and_api(self):
        self.client.force_login(User.objects.create_user("reader", is_staff=True))
        for name in ("index", "schema", "countries", "population"):
            url = reverse("atlas:api:" + name)
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_schema_is_reversed_in_the_application_namespace(self):
        self.client.force_login(User.objects.get(username="admin"))
        listing = self.client.get("/atlas/city/")
        self.assertContains(listing, 'href="/atlas/api/"')
        self.assertNotContains(listing, "swagger-ui")
        page = self.client.get("/atlas/api/")
        self.assertTemplateUsed(page, "material/contrib/swagger.html")
        self.assertContains(page, 'data-schema="/atlas/api/schema.json"')
        self.assertContains(page, "swagger-ui-bundle.js", count=1)
        self.assertContains(page, "swagger-ui.css", count=1)
        schema = self.client.get("/atlas/api/schema.json").json()
        self.assertEqual(schema["servers"], [{"url": "/atlas/api/"}])
        self.assertIn("post", schema["paths"]["/population/"])

    def test_api_uses_the_session_and_requires_csrf_for_writes(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(User.objects.get(username="admin"))
        client.get("/atlas/api/")
        countries = client.get("/atlas/api/countries/", {"q": "Finland"}).json()
        self.assertEqual(countries["countries"], [{"name": "Finland", "code": "FI"}])
        url = "/atlas/api/population/"
        self.assertEqual(
            client.post(url, ["FI"], content_type="application/json").status_code, 403
        )
        headers = {"X-CSRFToken": client.cookies["csrftoken"].value}
        response = client.post(
            url, ["FI"], content_type="application/json", headers=headers
        )
        self.assertEqual(response.json()["totals"][0]["country_name"], "Finland")
        invalid = client.post(url, {}, content_type="application/json", headers=headers)
        self.assertEqual(invalid.status_code, 400)
