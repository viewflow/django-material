"""City routes that only exist inside a permitted country."""

from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path

from demo.crud.atlas.models import City, Country
from demo.crud.atlas.viewset import CityViewset, CountryViewset
from material.urls import Application, Site


class Countries(CountryViewset):
    def get_queryset(self, request):
        return self.queryset.exclude(code="HID")

    def has_view_permission(self, user, obj=None):
        if obj and obj.code == "BAN":
            return False
        return super().has_view_permission(user, obj)


site = Site(viewsets=[Application(app_name="atlas", viewsets=[Countries()])])
urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class NestedCityTests(TestCase):
    sheet = {"HX-Target": "material-side-sheet#mf-related"}

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin")
        cls.country = Country.objects.create(name="Kazakhstan", code="KAZ")
        cls.other = Country.objects.create(name="France", code="FRA")
        cls.city = cls.country.cities.create(name="Almaty", population=2300000)
        cls.capital = cls.country.cities.create(
            name="Astana", population=1500000, is_capital=True
        )
        cls.foreign = cls.other.cities.create(
            name="Paris", population=2100000, is_capital=True
        )
        cls.parent = f"/atlas/country/{cls.country.pk}/detail/"
        cls.url = f"/atlas/country/{cls.country.pk}/cities/"

    def setUp(self):
        self.client.force_login(self.admin)

    def test_child_cannot_be_mounted_without_a_parent(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "parent_field"):
            CityViewset(parent_field="country").urls

    def test_parent_path_only_accepts_forward_foreign_keys(self):
        for field in (
            "country_id",
            "country__code",
            "country__cities",
            "country__missing",
        ):
            with (
                self.subTest(field=field),
                self.assertRaisesMessage(
                    ImproperlyConfigured, "must follow foreign keys"
                ),
            ):
                CityViewset(parent_field=field).urls

    def test_nested_only_and_explicit_reverse(self):
        response = self.client.get(self.parent)
        self.assertContains(response, f'trailing-text="2" href="{self.url}"')
        self.assertEqual(self.client.get("/atlas/city/").status_code, 404)
        cities = response.context["view"].viewset.cities_path.viewset
        self.assertEqual(
            cities.reverse(
                "change", kwargs={"country_pk": self.country.pk, "pk": self.city.pk}
            ),
            f"{self.url}{self.city.pk}/change/",
        )
        response = self.client.get(self.url)
        self.assertContains(response, f'href="{self.parent}">Kazakhstan</a>')
        self.assertContains(response, f'href="{self.url}add/"')
        self.assertContains(response, f'href="{self.url}{self.city.pk}/detail/"')
        self.assertNotContains(response, 'href="/atlas/city/')
        self.assertEqual(response.context["paginator"].count, 2)

    def test_filter_search_and_counts_stay_in_the_country(self):
        response = self.client.get(self.url, {"is_capital": "true", "_search": "a"})
        view = response.context["view"]
        self.assertEqual(list(view.object_list), [self.capital])
        self.assertEqual(view.full_result_count, 2)
        counts = view.filter_form.fields["is_capital"].widget.choice_counts
        self.assertEqual(counts, {"unknown": 2, "true": 1, "false": 1})
        self.assertContains(response, f'href="{self.url}">Reset')
        response = self.client.get(self.url, {"country": self.other.pk})
        self.assertEqual(
            list(response.context["object_list"]), [self.city, self.capital]
        )

    def test_country_row_previews_share_one_bounded_query(self):
        self.country.cities.create(name="Small", population=1)
        third = self.country.cities.create(name="A & <B>", population=2)
        Country.objects.create(name="Empty", code="EMP")
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/atlas/country/")
        self.assertEqual(
            sum(
                f"FROM {connection.ops.quote_name(City._meta.db_table)}" in q["sql"]
                for q in queries
            ),
            1,
        )
        self.assertContains(response, "<template data-row-detail=", count=2)
        self.assertContains(response, f'href="{self.url}"')
        self.assertContains(response, "<span>All cities</span>")
        self.assertContains(
            response, f'href="{self.url}{third.pk}/detail/">A &amp; &lt;B&gt;</a>'
        )
        self.assertNotContains(response, ">Small</a>")
        self.assertNotContains(response, f"{self.url}{self.foreign.pk}/detail/")
        self.assertContains(
            response,
            f"/atlas/country/{self.other.pk}/cities/{self.foreign.pk}/detail/",
        )

    def test_previews_obey_country_and_city_permissions_and_city_queryset(self):
        denied = Country.objects.create(name="Restricted", code="BAN")
        denied.cities.create(name="Hidden country", population=10)
        with (
            patch.object(
                CityViewset,
                "get_queryset",
                create=True,
                return_value=City.objects.exclude(pk=self.capital.pk),
            ),
            patch.object(
                CityViewset,
                "has_view_permission",
                side_effect=lambda user, obj=None: obj != self.foreign,
            ),
        ):
            response = self.client.get("/atlas/country/")
        self.assertContains(response, ">Almaty</a>")
        self.assertNotContains(response, "Hidden country")
        self.assertNotContains(response, "Astana")
        self.assertNotContains(response, "Paris")
        self.assertContains(response, "<template data-row-detail=", count=1)

        reader = User.objects.create_user("country-reader")
        reader.user_permissions.add(Permission.objects.get(codename="view_country"))
        self.client.force_login(reader)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/atlas/country/")
        self.assertNotContains(response, "data-row-detail")
        self.assertNotIn(City._meta.db_table, " ".join(q["sql"] for q in queries))

    def test_parent_scope_and_parent_permission_on_direct_visits(self):
        for code, status in (("HID", 404), ("BAN", 403)):
            country = Country.objects.create(name=code, code=code)
            city = country.cities.create(name="Private", population=100)
            url = f"/atlas/country/{country.pk}/cities/"
            for suffix in (
                "",
                "add/",
                f"{city.pk}/detail/",
                f"{city.pk}/change/",
                f"{city.pk}/delete/",
            ):
                with self.subTest(code=code, suffix=suffix):
                    self.assertEqual(self.client.get(url + suffix).status_code, status)
            for suffix in ("export/", "action/delete/"):
                response = self.client.post(
                    url + suffix, {"select_all": "1", "_confirm": "1"}
                )
                self.assertEqual(response.status_code, status)
            response = self.client.post(
                url + "add/", {"name": "Blocked", "population": 1}, headers=self.sheet
            )
            self.assertEqual(response.status_code, status)
            self.assertEqual(country.cities.count(), 1)

    def test_empty_country_and_child_permissions(self):
        empty = Country.objects.create(name="Empty", code="EMP")
        parent = f"/atlas/country/{empty.pk}/detail/"
        url = f"/atlas/country/{empty.pk}/cities/"
        detail = self.client.get(parent)
        self.assertContains(detail, f'trailing-text="0" href="{url}"')
        self.assertContains(detail, f'data-add-related="{url}add/"')
        response = self.client.post(
            url + "add/", {"name": "First city", "population": 1}
        )
        first = empty.cities.get()
        self.assertRedirects(response, f"{url}{first.pk}/detail/")
        first.delete()
        user = User.objects.create_user("reader")
        user.user_permissions.add(Permission.objects.get(codename="view_country"))
        self.client.force_login(user)
        self.assertNotContains(self.client.get(self.parent), self.url)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        user.user_permissions.add(Permission.objects.get(codename="view_city"))
        self.assertNotContains(self.client.get(parent), url)
        detail = self.client.get(self.parent)
        self.assertContains(detail, self.url)
        self.assertNotContains(detail, "data-add-related")
        self.assertNotContains(self.client.get(self.url), self.url + "add/")
        for suffix in ("add/", f"{self.city.pk}/change/", f"{self.city.pk}/delete/"):
            self.assertEqual(self.client.get(self.url + suffix).status_code, 403)
        denied = self.client.post(
            url + "add/", {"name": "Blocked", "population": 1}, headers=self.sheet
        )
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(empty.cities.exists())

    def test_sheet_binds_country_from_url_and_recounts_only_visible_cities(self):
        add = self.url + "add/"
        data = {"name": "Almaty", "population": 100, "country": self.other.pk}
        with patch.object(
            CityViewset,
            "get_queryset",
            create=True,
            return_value=City.objects.exclude(pk=self.capital.pk),
        ):
            detail = self.client.get(self.parent)
            self.assertContains(detail, f'trailing-text="1" href="{self.url}"')
            self.assertContains(detail, f'data-add-related="{add}"')
            response = self.client.post(add, data, headers=self.sheet)
            self.assertContains(response, 'id="mf-related-form"')
            self.assertTrue(response.context["form"].non_field_errors())
            response = self.client.post(
                add, {**data, "name": "Taraz"}, headers=self.sheet
            )
            city = self.country.cities.get(name="Taraz")
            self.assertEqual(response.json()["pk"], str(city.pk))
            self.assertEqual(response.json()["count"], "2")
            self.assertEqual(self.other.cities.count(), 1)
            self.assertEqual(Country.objects.count(), 2)

    def test_add_permission_alone_does_not_disclose_a_count(self):
        user = User.objects.create_user("contributor")
        user.user_permissions.add(
            *Permission.objects.filter(codename__in=["view_country", "add_city"])
        )
        self.client.force_login(user)
        self.assertNotContains(self.client.get(self.parent), self.url)
        response = self.client.post(
            self.url + "add/", {"name": "Taraz", "population": 100}, headers=self.sheet
        )
        self.assertNotIn("count", response.json())
        self.assertTrue(self.country.cities.filter(name="Taraz").exists())

    def test_add_and_change_keep_the_country_and_check_uniqueness(self):
        data = {"name": "Almaty", "population": 100, "country": self.other.pk}
        response = self.client.post(self.url + "add/", data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(response.context["form"].instance.country, self.country)
        self.assertContains(response, f'href="{self.url}">Cancel')
        response = self.client.post(self.url + "add/", {**data, "name": "Taraz"})
        city = self.country.cities.get(name="Taraz")
        detail = f"{self.url}{city.pk}/detail/"
        self.assertRedirects(response, detail)
        change = f"{self.url}{city.pk}/change/"
        response = self.client.post(
            change, {**data, "name": "Taraz", "population": 200}
        )
        self.assertRedirects(response, detail)
        city.refresh_from_db()
        self.assertEqual((city.country, city.population), (self.country, 200))
        for suffix in ("detail/", "change/", "delete/"):
            page = self.client.get(f"{self.url}{city.pk}/{suffix}")
            self.assertContains(page, f'href="{self.parent}">Kazakhstan</a>')
            self.assertContains(page, f'href="{self.url}"')
        self.assertRedirects(self.client.post(f"{self.url}{city.pk}/delete/"), self.url)
        self.assertFalse(City.objects.filter(pk=city.pk).exists())

    def test_foreign_city_is_not_addressable(self):
        url = f"{self.url}{self.foreign.pk}/"
        for suffix in ("detail/", "change/", "delete/"):
            self.assertEqual(self.client.get(url + suffix).status_code, 404)
        for suffix in ("change/", "delete/"):
            response = self.client.post(
                url + suffix, {"name": "Moved", "population": 1}
            )
            self.assertEqual(response.status_code, 404)
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.name, "Paris")

    def test_export_and_bulk_delete(self):
        data = {"_confirm": "1", "select_all": "1"}
        response = self.client.post(self.url + "export/", {**data, "file_format": "0"})
        self.assertContains(response, "Almaty", status_code=201)
        self.assertNotContains(response, "Paris", status_code=201)
        delete = self.url + "action/delete/"
        response = self.client.post(
            delete, {"pk": [self.city.pk, self.foreign.pk], "_confirm": "1"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("pk", response.context["form"].errors)
        self.assertEqual(City.objects.count(), 3)
        self.assertRedirects(
            self.client.post(delete + "?is_capital=true", data), self.url
        )
        self.assertEqual(list(City.objects.all()), [self.city, self.foreign])
