import json
from datetime import datetime
from tempfile import TemporaryDirectory
from unittest.mock import patch

import html5lib
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from demo.crud.atlas.models import City, Continent, Country, Ocean, Sea
from demo.forms.models import Agenda


@override_settings(
    ROOT_URLCONF="demo.urls",
    INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS],
)
class Test(TestCase):
    """The pages of the demo open and are valid HTML."""

    fixtures = ["atlas.json", "users.json"]

    def setUp(self):
        self.client.force_login(User.objects.get(username="admin"))

    def check(self, response):
        """
        The HTML is valid, a strict Content Security Policy forbids none of it, nothing
        comes from another host, and a screen reader finds its way. Returns the title.
        """
        parser = html5lib.HTMLParser(strict=True, namespaceHTMLElements=False)
        page = parser.parse(response.content)
        for element in page.iter():
            self.assertNotEqual(element.tag, "style")
            if element.tag == "script":
                self.assertIn("src", element.attrib)
            for name in element.attrib:
                self.assertFalse(name == "style" or str(name).startswith("on"), name)
            if element.tag in ("script", "link", "img"):
                self.assertRegex(element.get("src") or element.get("href"), "^/[^/]")
            if element.tag == "script" or element.get("rel") == "stylesheet":
                self.assertIn("nonce", element.attrib)
            if element.tag.startswith("material-") and element.get("name"):
                names = map(element.get, ("label", "aria-label", "placeholder"))
                self.assertTrue(any(names) or element.tag == "material-avatar")
            if element.get("href", "").startswith("#"):
                self.assertIsNotNone(
                    page.find(f".//*[@id='{element.get('href')[1:]}']")
                )

        self.assertEqual(page.get("lang"), "en")
        for tag in ("title", "main", "h1"):
            self.assertEqual(len(page.findall(f".//{tag}")), 1, tag)
        self.assertTrue("".join(page.find(".//h1").itertext()).strip())
        return page.find(".//title").text

    def test_pages(self):
        agenda = Agenda.objects.create(meeting="Weekly planning")
        agenda.topics.create(subject="Set priorities", minutes=10)
        city, country, sea = (
            model.objects.order_by("pk").first().pk for model in (City, Country, Sea)
        )
        titles = set()
        for url in (
            "/",
            "/atlas/city/",
            "/atlas/api/",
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
            "/atlas/ocean/Atlantic/change/",
            "/oceans/atlantic/",
            "/atlas/sea/",
            "/atlas/sea/add/",
            f"/atlas/sea/{sea}/detail/",
            f"/atlas/sea/{sea}/change/",
            "/forms/",
            "/forms/checkout/",
            "/forms/profile/",
            "/forms/questionnaire/",
            "/forms/order/",
            "/forms/order-table/",
            "/forms/signup/",
            "/forms/agenda/",
            "/forms/agenda/add/",
            "/forms/agenda/chart/",
            f"/forms/agenda/{agenda.pk}/chart/",
            f"/forms/agenda/{agenda.pk}/change/",
            f"/forms/agenda/{agenda.pk}/reschedule/",
            f"/forms/agenda/{agenda.pk}/transition/approve/",
            f"/forms/agenda/{agenda.pk}/transition/reject/",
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
                title = self.check(response)
                self.assertNotIn(title, titles)
                titles.add(title)

        for query in ("_search=par", "_orderby=-population&page=3", "is_capital=true"):
            with self.subTest(query=query):
                self.check(self.client.get(f"/atlas/city/?{query}"))

    def test_continent_city_labels_do_not_query_each_country(self):
        url = "/atlas/continent/Asia/change/"
        country_table = connection.ops.quote_name(Country._meta.db_table)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url)
        # One country count and the list of choices for largest_country.
        self.assertLessEqual(
            sum(f"FROM {country_table}" in q["sql"] for q in queries), 2
        )
        page = html5lib.parse(response.content, namespaceHTMLElements=False)
        city = page.find(".//material-autocomplete[@name='biggest_city']")
        (selected,) = city.findall("material-option")
        self.assertEqual(selected.text, "Tokyo, Japan")
        self.assertIn("selected", selected.attrib)

        with CaptureQueriesContext(connection) as queries:
            data = self.client.get(url, {"_autocomplete": "biggest_city"}).json()
        self.assertFalse(any(f"FROM {country_table}" in q["sql"] for q in queries))
        self.assertEqual(len(data["results"]), 25)
        self.assertTrue(data["pagination"]["more"])
        self.assertIn(", ", data["results"][0]["label"])

    def test_sea_detail_and_edit_share_the_same_rows(self):
        sea = Sea.objects.first()

        def rows(page):
            response = self.client.get(f"/atlas/sea/{sea.pk}/{page}/")
            doc = html5lib.parse(response.content, namespaceHTMLElements=False)
            return doc.findall('.//main//div[@class="mf-row"]')

        edit, detail = rows("change"), rows("detail")
        self.assertEqual([len(row) for row in edit], [2, 3])
        for fields, values in zip(edit, detail, strict=True):
            for cell, value in zip(fields, values, strict=True):
                self.assertEqual(value.get("class"), cell.get("class"))
                name = cell.find(".//*[@name]").get("name")
                label = sea._meta.get_field(name).verbose_name.capitalize()
                self.assertEqual(
                    value.find('.//div[@class="mf-value"]/span').text, label
                )

    def test_public_entry_and_material_record_have_different_addresses(self):
        ocean = Ocean.objects.get(pk="Atlantic")
        detail = "/atlas/ocean/Atlantic/detail/"
        response = self.client.get(detail)
        request = response.wsgi_request
        site = request.resolver_match.site
        self.assertEqual(site.get_absolute_url(request, ocean), detail)
        self.assertEqual(ocean.get_absolute_url(), "/oceans/atlantic/")
        self.assertContains(response, 'href="/oceans/atlantic/">View on site')
        self.assertContains(response, "<span>Area</span>")
        self.assertNotContains(response, "<span>Slug</span>")
        self.assertNotContains(response, "<span>Name</span>")
        self.assertContains(
            self.client.get("/atlas/ocean/Atlantic/change/"), 'name="slug"'
        )
        self.client.logout()
        response = self.client.get(ocean.get_absolute_url())
        self.assertContains(response, ocean.formatted_area)
        self.assertNotContains(response, "/atlas/ocean/")
        self.assertEqual(self.client.get("/oceans/missing/").status_code, 404)
        self.client.force_login(User.objects.create_user(username="reader"))
        self.assertEqual(
            self.client.get("/atlas/ocean/Atlantic/change/").status_code, 403
        )

    def test_clearing_the_slug_unpublishes_the_ocean(self):
        change = "/atlas/ocean/Atlantic/change/"
        data = self.client.get(change).context["form"].initial.copy()
        data["slug"] = "pacific"
        response = self.client.post(change, data)
        self.assertIn("slug", response.context["form"].errors)
        self.assertContains(response, 'href="/oceans/atlantic/"')
        data["slug"] = ""
        self.assertRedirects(
            self.client.post(change, data), "/atlas/ocean/Atlantic/detail/"
        )
        self.assertNotContains(
            self.client.get("/atlas/ocean/Atlantic/detail/"), "View on site"
        )
        self.assertNotContains(self.client.get(change), "View on site")
        self.assertEqual(self.client.get("/oceans/atlantic/").status_code, 404)

    def test_ocean_without_a_usable_map(self):
        oceans = Ocean.objects.filter(pk="Atlantic")
        for url in (
            "",
            "/relative/",
            "//example.org/",
            "javascript:alert(1)",
            "http://example.org/",
            "https://bad host/",
        ):
            with self.subTest(url=url):
                oceans.update(map_url=url)
                response = self.client.get("/atlas/ocean/Atlantic/change/")
                self.assertNotContains(response, 'slot="help-link"')

    def test_only_the_saved_map_is_linked_until_the_entire_form_is_valid(self):
        ocean = Ocean.objects.get(pk="Atlantic")
        url = "/atlas/ocean/Atlantic/change/"
        new_map = "https://example.org/map?a=1&b=2"
        for area, submitted, error in (
            (1, "not a URL", "map_url"),
            (0, new_map, "area"),
        ):
            with self.subTest(error=error):
                response = self.client.post(
                    url,
                    {
                        "area": area,
                        "slug": "new-atlantic",
                        "map_url": submitted,
                        "description": "Atlantic",
                    },
                )
                self.assertIn(error, response.context["form"].errors)
                self.assertContains(response, 'href="/oceans/atlantic/"')
                field = html5lib.parse(
                    response.content, namespaceHTMLElements=False
                ).find(".//material-textfield[@name='map_url']")
                self.assertEqual(field.get("value"), submitted)
                self.assertEqual(field.find("a").get("href"), ocean.map_url)
        response = self.client.post(
            url,
            {
                "area": ocean.area,
                "slug": "new-atlantic",
                "map_url": new_map,
                "description": "Atlantic",
            },
        )
        self.assertRedirects(response, "/atlas/ocean/Atlantic/detail/")
        response = self.client.get(url)
        self.assertContains(response, 'href="/oceans/new-atlantic/"')
        self.assertContains(response, 'href="https://example.org/map?a=1&amp;b=2"')

    def test_ocean_name_and_public_description_are_escaped(self):
        ocean = Ocean.objects.create(
            name="<North>",
            slug="north",
            description="<script>example</script>",
            area=100,
            map_url="https://example.org/",
        )
        response = self.client.get(f"/atlas/ocean/{ocean.name}/change/")
        self.assertContains(response, "Open saved map of the &lt;North&gt; Ocean")
        self.assertContains(
            self.client.get(ocean.get_absolute_url()),
            "&lt;script&gt;example&lt;/script&gt;",
        )

    def test_continent_name_is_editable_only_on_create(self):
        url = "/atlas/continent/"
        self.assertIn("name", self.client.get(url + "add/").context["form"].fields)
        url += "Africa/change/"
        response = self.client.get(url)
        self.assertNotIn("name", response.context["form"].fields)
        self.assertContains(response, "<span>Name</span><div>Africa</div>")
        self.assertContains(response, "<span>Countries</span><div>54</div>")

        data = response.context["form"].initial.copy()
        data["oceans"] = [ocean.pk for ocean in data["oceans"]]
        data.update(name="New continent", area=30370001)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(Continent.objects.get(pk="Africa").area, 30370001)
        self.assertFalse(Continent.objects.filter(pk="New continent").exists())

    def test_rescheduling_changes_only_the_start_time_of_the_saved_agenda(self):
        start = timezone.make_aware(datetime(2027, 4, 7, 10))
        agenda = Agenda.objects.create(meeting="Spring review", starts_at=start)
        topic = agenda.topics.create(subject="Next steps", minutes=10)
        url = f"/forms/agenda/{agenda.pk}/reschedule/"
        change = f"/forms/agenda/{agenda.pk}/change/"
        self.assertContains(self.client.get(change), f'data-href="{url}"')
        response = self.client.post(url, {"new_start": "not a date"})
        self.assertContains(response, 'value="not a date"')
        self.assertContains(response, f'href="{change}">Cancel</material-button>')
        agenda.refresh_from_db()
        self.assertEqual(agenda.starts_at, start)

        response = self.client.post(
            url, {"new_start": "2027-04-07T11:30", "meeting": "Other meeting"}
        )
        self.assertRedirects(response, "/forms/agenda/")
        agenda.refresh_from_db()
        self.assertEqual(agenda.starts_at, start.replace(hour=11, minute=30))
        self.assertEqual(agenda.meeting, "Spring review")
        self.assertEqual(agenda.topics.get(), topic)

    def test_widgets_and_agendas_have_separate_index_routes(self):
        def active_items(url):
            page = html5lib.parse(
                self.client.get(url).content, namespaceHTMLElements=False
            )
            items = page.findall(".//material-navigation-item")
            self.assertEqual(
                [item.get("label") for item in items[:3]],
                ["Home", "Widgets", "Agendas"],
            )
            return {item.get("label") for item in items if "active" in item.attrib}

        self.assertEqual(active_items("/forms/"), {"Forms", "Widgets"})
        self.assertEqual(active_items("/forms/agenda/"), {"Forms", "Agendas"})
        self.assertEqual(active_items("/forms/agenda/add/"), {"Forms", "Agendas"})

    def test_sample_profile_validates_the_address_without_editing_the_user(self):
        url = "/forms/profile/"
        profile = self.client.get(url).context["form"]
        self.assertEqual(profile["username"].value(), "sam.rivera")
        self.assertEqual(profile["address"]["zip_code"].value(), "02139")

        data = {
            "username": "jo.lee",
            "first_name": "Jo",
            "last_name": "Lee",
            "email": "jo.lee@example.org",
            "phone": "+1 617 555 0123",
            "preferred_contact": "mail",
            "form-address-street": "12 Example Street",
            "form-address-city": "Boston",
            "form-address-state": "Massachusetts",
            "form-address-zip_code": "021",
        }
        response = self.client.post(url, data)
        address = response.context["form"].forms["address"]
        self.assertFormError(
            address, "zip_code", "Enter a ZIP code like 02139 or 02139-1234."
        )
        self.assertContains(response, '<details class="mf-fieldset" open')

        data["form-address-zip_code"] = "02108"
        response = self.client.post(url, data)
        result = json.loads(response.context["result"])
        self.assertEqual(result["username"], "jo.lee")
        self.assertEqual(result["preferred_contact"], "mail")
        self.assertEqual(result["address"]["zip_code"], "02108")
        self.assertEqual(response.wsgi_request.user.username, "admin")
        self.assertEqual(response.wsgi_request.user.get_full_name(), "John Doe")

    def test_signup_validates_both_formsets_before_showing_the_result(self):
        url = "/forms/signup/"
        chicago = City.objects.get(country__code="US", name="Chicago")
        toronto = City.objects.get(country__code="CA", name="Toronto")
        data = {
            "username": "jo.lee",
            "first_name": "Jo",
            "last_name": "Lee",
            "date_of_birth": "1992-08-04",
            "formset-emails-TOTAL_FORMS": "2",
            "formset-emails-INITIAL_FORMS": "1",
            "formset-emails-0-email": "jo@example.org",
            "formset-emails-1-email": "jo@example.org",
            "formset-addresses-TOTAL_FORMS": "1",
            "formset-addresses-INITIAL_FORMS": "0",
            "formset-addresses-0-street": "17 W Lake St",
            "formset-addresses-0-country": chicago.country_id,
            "formset-addresses-0-city": toronto.pk,
            "formset-addresses-0-state": "Illinois",
            "formset-addresses-0-zip_code": "606",
        }
        response = self.client.post(url, data)
        formsets = response.context["form"].formsets
        self.assertFormSetError(
            formsets["emails"], None, None, "Enter each email address only once."
        )
        self.assertFormSetError(
            formsets["addresses"],
            0,
            "zip_code",
            "Enter a ZIP code like 02139 or 02139-1234.",
        )
        self.assertFormSetError(
            formsets["addresses"],
            0,
            "city",
            "Select a valid choice. That choice is not one of the available choices.",
        )

        data["formset-emails-1-email"] = "work@example.org"
        data["formset-addresses-0-city"] = chicago.pk
        data["formset-addresses-0-zip_code"] = "60601"
        response = self.client.post(url, data)
        result = json.loads(response.context["result"])
        self.assertEqual(
            [row["email"] for row in result["emails"]],
            ["jo@example.org", "work@example.org"],
        )
        self.assertEqual(result["addresses"][0]["zip_code"], "60601")
        self.assertEqual(result["addresses"][0]["city"], "Chicago")
        self.assertEqual(result["addresses"][0]["country"], "United States of America")
        self.assertNotIn("user", result["addresses"][0])
        self.assertFalse(User.objects.filter(username="jo.lee").exists())

    def test_widgets_result_shows_cleaned_values_as_text(self):
        response = self.client.post(
            "/forms/",
            {
                "char": "Текст",
                "email": "jo@example.org",
                "password": "private-passphrase",
                "integer": "2",
                "volume": "0",
                "boolean": "on",
                "radio": "M",
                "date": "2024-02-29",
                "json": '{"list": [1, true]}',
                "html": "<strong>Example</strong>",
                "file": SimpleUploadedFile("example.txt", b"private contents"),
            },
        )
        self.check(response)
        self.assertNotContains(response, "private-passphrase")
        self.assertNotContains(response, "private contents")
        self.assertContains(response, "&lt;strong&gt;Example&lt;/strong&gt;")
        self.assertContains(response, "Текст")
        data = json.loads(response.context["result"])
        self.assertEqual(data["volume"], 0)
        self.assertEqual(data["date"], "2024-02-29")
        self.assertEqual(data["json"], {"list": [1, True]})
        self.assertEqual(data["file"], "example.txt")
        self.assertNotIn("password", data)

    def test_wizard_result_separates_deleted_items_and_skips_blank_rows(self):
        url = "/forms/wizard/"
        self.client.get(url)
        self.client.post(
            url,
            {
                "signup_wizard-current_step": "customer",
                "customer-first_name": "Jo",
                "customer-last_name": "Lee",
                "customer-address": "12 Example Street",
                "customer-city": "Berlin",
                "customer-zip_code": "10115",
                "customer-country": "de",
                "customer-delivery": "courier",
            },
        )
        response = self.client.post(
            url,
            {
                "signup_wizard-current_step": "order",
                "order-customer": "Jo Lee",
                "order-formset-items-TOTAL_FORMS": "3",
                "order-formset-items-INITIAL_FORMS": "0",
                "order-formset-items-0-product": "Notebook",
                "order-formset-items-0-price": "2.50",
                "order-formset-items-0-quantity": "2",
                "order-formset-items-1-product": "Pen",
                "order-formset-items-1-DELETE": "on",
                "order-formset-items-2-price": "10",
                "order-formset-items-2-quantity": "1",
                "order-total": "5.00",
            },
        )
        result = json.loads(response.context["result"])
        self.assertEqual(result["customer"]["first_name"], "Jo")
        self.assertEqual(result["order"]["total"], "5.00")
        self.assertEqual(
            result["order"]["items"],
            [{"product": "Notebook", "price": "2.50", "quantity": 2}],
        )
        self.assertEqual(result["order"]["deleted_items"], [{"product": "Pen"}])

    def test_city_list_only_links_to_a_country_the_user_can_view(self):
        city = City.objects.get(name="Toronto", country__code="CA")
        Country.objects.filter(pk=city.country_id).update(name="A & <B>")
        url = "/atlas/city/?_search=Toronto"
        country_url = f"/atlas/country/{city.country_id}/detail/"
        response = self.client.get(url)
        self.assertContains(response, f'href="/atlas/city/{city.pk}/detail/"')
        self.assertContains(response, f'<a href="{country_url}">A &amp; &lt;B&gt;</a>')

        with patch(
            "demo.crud.atlas.viewset.CountryViewset.has_view_permission",
            return_value=False,
        ):
            response = self.client.get(url)
        self.assertNotContains(response, country_url)
        self.assertContains(
            response, '<td class="text">A &amp; &lt;B&gt;</td>', html=True
        )
        self.assertContains(response, f'href="/atlas/city/{city.pk}/detail/"')

    def test_continent_toolbar_respects_change_permission(self):
        url = "/atlas/continent/Africa/detail/"
        link = 'href="/atlas/continent/Africa/change/"'
        self.assertContains(self.client.get(url), link, count=1)
        with patch(
            "demo.crud.atlas.viewset.ContinentViewset.has_change_permission",
            return_value=False,
        ):
            response = self.client.get(url)
            self.assertNotContains(response, link)
            self.assertNotContains(response, "<material-fab")

    def test_continent_tables_and_drill_down_stay_under_the_parent(self):
        lagos = City.objects.get(name="Lagos", country__code="NG")
        root = "/atlas/continent/Africa/"
        country = f"{root}countries/{lagos.country_id}/"
        cities = root + "cities/"
        page = self.client.get(root + "detail/")
        self.assertContains(page, f'hx-get="{root}countries/"')
        self.assertContains(page, f'hx-get="{cities}"')
        self.assertNotContains(page, "mf-related-row")
        table = self.client.get(
            cities,
            {"continent": "Europe"},
            headers={"X-Material-Table": "1"},
        )
        self.assertContains(table, f'href="{cities}{lagos.pk}/detail/"')
        self.assertContains(table, f'href="{country}detail/"')
        countries = self.client.get(root + "countries/", {"_search": "Nigeria"})
        self.assertContains(countries, f'href="{country}cities/{lagos.pk}/detail/"')
        details = self.client.get(country + "detail/")
        self.assertContains(details, "<material-fab", count=1)
        self.assertContains(details, f'href="{root}detail/">Africa</a>')
        self.assertContains(details, f'href="{country}cities/"')
        self.assertContains(
            self.client.get(country + "cities/"), f'href="{country}detail/"'
        )
        for url in (country + "cities/", cities + f"{lagos.pk}/detail/"):
            self.assertEqual(
                self.client.get(url.replace("Africa", "Europe")).status_code, 404
            )
        with patch(
            "demo.crud.atlas.viewset.ContinentViewset.has_view_permission",
            return_value=False,
        ):
            self.assertEqual(self.client.get(cities).status_code, 403)
            self.assertEqual(self.client.get(country + "cities/").status_code, 403)

    def test_continent_limits_country_choices_and_saves(self):
        lagos = City.objects.get(name="Lagos", country__code="NG")
        canada = Country.objects.get(code="CA")
        cities = "/atlas/continent/Africa/cities/"
        change = f"{cities}{lagos.pk}/change/"
        choices = self.client.get(change, {"_autocomplete": "country", "q": "Can"})
        self.assertEqual(choices.json()["results"], [])
        data = {"name": "New town", "country": canada.pk, "population": 123}
        for url in (cities + "add/", change):
            response = self.client.post(url, data)
            self.assertIn("country", response.context["form"].errors)
        self.assertFalse(City.objects.filter(name="New town").exists())
        lagos.refresh_from_db()
        self.assertEqual(lagos.country.code, "NG")
        response = self.client.post(
            cities + "add/", {**data, "country": lagos.country_id}
        )
        city = City.objects.get(name="New town")
        self.assertRedirects(response, f"{cities}{city.pk}/detail/")

    def test_custom_form_cannot_move_a_city_out_of_the_parent(self):
        from material.forms import ModelForm

        canada = Country.objects.get(code="CA")
        lagos = City.objects.get(name="Lagos", country__code="NG")

        class MoveCityForm(ModelForm):
            class Meta:
                model = City
                fields = ["name"]

            def save(self, commit=True):
                self.instance.country = canada
                return super().save(commit=commit)

        with patch(
            "demo.crud.atlas.viewset.CityViewset.get_update_form_class",
            create=True,
            return_value=MoveCityForm,
        ):
            response = self.client.post(
                f"/atlas/continent/Africa/cities/{lagos.pk}/change/", {"name": "Moved"}
            )
        self.assertEqual(response.status_code, 403)
        lagos.refresh_from_db()
        self.assertEqual((lagos.name, lagos.country.code), ("Lagos", "NG"))

    def test_embedded_table_uses_the_list_permissions_and_scoped_queryset(self):
        url = "/atlas/country/178/cities/"
        headers = {"X-Material-Table": "1"}
        table = self.client.get(url, headers=headers)
        self.assertContains(table, "<material-data-table", count=1)
        self.assertContains(table, "<tr data-row-link", count=5)
        self.assertNotContains(table, "<form")
        self.assertNotContains(table, "cell-select")
        self.assertNotContains(table, "data-editable")
        self.assertTrue(
            all(city.country_id == 178 for city in table.context["object_list"])
        )
        page = self.client.get(url)
        self.assertContains(page, "data-editable")
        self.assertContains(page, "cell-select")
        for response in (page, table):
            self.assertIn("X-Material-Table", response["Vary"])
        with patch(
            "demo.crud.atlas.viewset.CityViewset.has_view_permission",
            return_value=False,
        ):
            self.assertEqual(self.client.get(url, headers=headers).status_code, 403)

    def test_city_country_column_sorts_by_name_across_pages(self):
        capitals = City.objects.filter(is_capital=True)
        for direction in ("", "-"):
            with self.subTest(direction=direction):
                params = {"_orderby": direction + "country", "is_capital": "true"}
                expected = capitals.order_by(direction + "country__name", "-pk")
                actual = []
                for page in (1, 2):
                    response = self.client.get("/atlas/city/", {**params, "page": page})
                    self.assertEqual(
                        response.context["view"].get_ordering(),
                        [direction + "country__name"],
                    )
                    actual.extend(city.pk for city in response.context["object_list"])
                self.assertEqual(
                    actual, list(expected.values_list("pk", flat=True)[:50])
                )

    def test_editing_cities_is_scoped_to_the_parent_country(self):
        url = "/atlas/country/178/cities/"
        formset = self.client.get(url).context["list_formset"]
        data = {
            field.html_name: field.value()
            for form in [formset.management_form, *formset]
            for field in form
            if field.value() is not None
        }
        city = formset[0].instance
        other = City.objects.exclude(country_id=178).first()
        data["form-0-population"] = "2300000"
        response = self.client.post(url, {**data, "form-0-id": other.pk})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(City.objects.get(pk=other.pk).population, other.population)

        response = self.client.post(url, {**data, "form-0-country": other.country_id})
        self.assertRedirects(response, url)
        city.refresh_from_db()
        self.assertEqual((city.country_id, city.population), (178, 2300000))

    def test_country_pages_render_without_a_count_query(self):
        params = {"_search": "a", "continent": "Europe", "_orderby": "-name"}
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/atlas/country/", params)
        self.assertNotIn("COUNT(", " ".join(q["sql"] for q in queries).upper())
        self.assertNotContains(response, "data-total=")
        self.assertNotContains(response, " items")
        self.assertContains(response, "<span>1–25</span>")
        self.assertContains(
            response,
            'href="?_search=a&amp;continent=Europe&amp;_orderby=-name&amp;page=2"',
        )
        expected = Country.objects.filter(
            continent_id="Europe", name__icontains="a"
        ).order_by("-name")
        self.assertEqual(response.context["object_list"], list(expected[:25]))
        second = self.client.get("/atlas/country/", {**params, "page": 2})
        self.assertEqual(second.context["object_list"], list(expected[25:50]))

    def test_country_dates_use_the_calendar_date_in_any_time_zone(self):
        with timezone.override("America/Los_Angeles"):
            response = self.client.get(
                "/atlas/country/", {"_date": "1960-08"}, HTTP_ACCEPT_LANGUAGE="ru"
            )
            self.assertContains(response, "1 августа")
            self.assertContains(response, 'data-href="?_date=1960-08-01"')
            october = self.client.get(
                "/atlas/country/", {"_date": "1960-10-01", "continent": "Europe"}
            )
            self.assertEqual(
                [row.name for row in october.context["object_list"]], ["Cyprus"]
            )

    def test_country_search_by_name_or_domain(self):
        for term in ("Denmark", ".dk"):
            with self.subTest(term=term):
                response = self.client.get("/atlas/country/", {"_search": term})
                self.assertContains(response, "<material-search-app-bar")
                self.assertEqual(
                    [row.name for row in response.context["object_list"]], ["Denmark"]
                )

    def test_browser_can_fill_in_the_login(self):
        response = self.client.get("/accounts/login/")
        self.assertContains(response, 'autocomplete="username"')
        self.assertContains(response, 'autocomplete="current-password"')

    @override_settings(
        STORAGES={
            **settings.STORAGES,
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
            },
        }
    )
    def test_branding_uses_collected_assets_under_distinct_paths(self):
        stylesheets = ("material/css/theme.css", "branding/panel.css")
        with TemporaryDirectory() as root, self.settings(STATIC_ROOT=root):
            for name in (*stylesheets, "atlas/logo.svg"):
                self.assertEqual(len(finders.find(name, find_all=True)), 1, name)
            call_command("collectstatic", interactive=False, verbosity=0)
            response = self.client.get("/atlas/city/")
            logo = staticfiles_storage.url("atlas/logo.svg")
            self.assertContains(response, 'logo="atlas/logo.svg"')
            self.assertContains(response, f'<link rel="icon" href="{logo}">')
            self.assertContains(response, f'<use href="{logo}#globe">')

            # A different brand uses the same stylesheets, even after a second build.
            self.client.cookies["branding"] = "colors=%23b71d28&logo=title"
            call_command("collectstatic", interactive=False, verbosity=0)
            changed = self.client.get("/atlas/city/")
            self.assertContains(changed, "--mf-brand:#b71d28")
            self.assertNotContains(changed, logo)
            for name in stylesheets:
                url = staticfiles_storage.url(name)
                self.assertContains(response, url)
                self.assertContains(changed, url)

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
        self.assertContains(response, 'name="own" value="#6a1b9a"')
        self.assertContains(response, "--mf-brand:#8c1d40")
        self.assertContains(response, 'data-brand="menu"')
        self.assertContains(response, 'tertiary_color="#ffb000"')
        self.assertContains(response, 'class="demo-picture"')

        # A page outside of the site
        response = self.client.get("/accounts/login/")
        self.assertContains(response, "--mf-brand:#8c1d40")

        self.client.cookies["branding"] = "colors=%236a1b9a&own=%236a1b9a"
        response = self.client.get("/atlas/city/")
        self.assertContains(response, 'value="custom" label="Custom" selected')
        self.assertContains(response, 'name="own" value="#6a1b9a"')

    def test_panel_with_a_wrong_cookie(self):
        wrong = "title=+&colors=red;}</style>&own=red&areas=footer&logo=1&tint=oops"
        for cookie in ("", wrong, "%ff%00", "colors=custom&own=%23abcdef00"):
            with self.subTest(cookie=cookie):
                self.client.cookies["branding"] = cookie
                response = self.client.get("/atlas/city/")
                self.assertNotContains(response, "--mf-brand")
                self.assertNotContains(response, "<body data-brand")
                self.assertContains(response, "<title>Cities - Atlas</title>")

    def test_nonstaff_can_add_items_but_only_remove_new_ones(self):
        self.client.force_login(User.objects.create_user("buyer"))
        response = self.client.get("/forms/order-table/")
        self.assertContains(response, "Add Items")
        self.assertContains(response, "data-remove", count=1)
        self.assertContains(response, "formset-items-__prefix__-DELETE")
        self.assertNotContains(response, "formset-items-0-DELETE")

    def test_tabular_order_requires_at_least_one_item(self):
        response = self.client.post(
            "/forms/order-table/",
            {
                "customer": "Willow Creek Music Festival",
                "total": "0.00",
                "formset-items-TOTAL_FORMS": "0",
                "formset-items-INITIAL_FORMS": "0",
            },
        )
        self.assertContains(response, "Please submit at least 1 form.")
        self.check(response)

    def test_forms_with_errors(self):
        for url in (
            "/atlas/sea/add/",
            "/forms/",
            "/forms/checkout/",
            "/forms/profile/",
            "/forms/questionnaire/",
            "/forms/order/",
            "/forms/order-table/",
            "/forms/signup/",
            "/forms/agenda/add/",
        ):
            with self.subTest(url=url):
                response = self.client.post(url, {})
                self.assertContains(response, "This field is required.")
                self.check(response)
