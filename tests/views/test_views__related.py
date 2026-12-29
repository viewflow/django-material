"""Related pages share CRUD permissions and return a choice to the invoking field."""

from unittest.mock import patch

from django import forms
from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings
from django.urls import path

from demo.crud.atlas.models import City, Continent, Country, Ocean, Sea
from demo.crud.atlas.viewset import CityViewset, CountryViewset, SeaViewset
from material.forms import (
    AjaxModelSelect,
    DependentModelSelect,
    FormSetField,
    ModelForm,
)
from material.urls import Application, ModelViewset, Site, route


class Countries(CountryViewset):
    def get_queryset(self, request):
        return self.queryset.exclude(code="HID")

    def has_view_permission(self, user, obj=None):
        return super().has_view_permission(user, obj) and (not obj or obj.code != "BAN")


class CodeField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} ({obj.code})"


class Stop(forms.Form):
    country = CodeField(
        queryset=Country.objects.all(),
        to_field_name="code",
        widget=AjaxModelSelect(lookups=["name__istartswith"]),
    )


class Stops(forms.BaseFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        if index is not None:
            form.fields["country"].queryset = Country.objects.filter(
                code=("KAZ", "FRA")[index]
            )


class Journey(ModelForm):
    stops = FormSetField(forms.formset_factory(Stop, formset=Stops, extra=2))
    region = forms.ModelChoiceField(Continent.objects.all())
    destination = forms.ModelChoiceField(
        Country.objects.exclude(code="OFF"),
        widget=DependentModelSelect(
            depends_on="region",
            queryset=lambda key: Country.objects.filter(continent=key),
        ),
    )

    class Meta:
        model = City
        fields = ["name"]


class Journeys(ModelViewset):
    model = City
    form_class = Journey
    form_related_fields = ("stops.country", "destination")
    create_view_kwargs = {"prefix": "trip"}

    def get_related_viewset(self, request, field):
        return self.parent.local_path.viewset


class CapitalForm(ModelForm):
    capital = forms.ModelChoiceField(City.objects.all())

    class Meta:
        model = Country
        fields = ["name"]


class Capitals(ModelViewset):
    model = Country
    form_class = CapitalForm
    form_related_fields = ("capital",)

    def get_related_viewset(self, request, field):
        return self.parent.local_path.viewset.cities_path.viewset


class Routes(Application):
    app_name = "trips"
    local_path = route("local/", Countries())
    other_path = route("other/", Countries(app_name="other"))
    trips_path = route("plan/", Journeys())
    capital_path = route("choose/<int:country_pk>/", Capitals(app_name="capitals"))


site = Site(
    viewsets=[
        Application(
            app_name="atlas", viewsets=[CityViewset(), Countries(), SeaViewset()]
        ),
        Routes(),
    ]
)
urlpatterns = [path("", site.urls)]
HEADERS = {"HX-Target": "material-side-sheet#mf-related"}


@override_settings(ROOT_URLCONF=__name__)
class RelatedPageTests(TestCase):
    city_url = "/atlas/city/add/"
    plan_url = "/trips/plan/add/"

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("editor")
        asia = Continent.objects.create(
            name="Asia", area=500, population=500, population_density=1
        )
        cls.kaz = Country.objects.create(code="KAZ", name="Kazakhstan", continent=asia)
        cls.fra = Country.objects.create(code="FRA", name="France")
        cls.off = Country.objects.create(
            code="OFF", name="Not a choice", continent=asia
        )
        cls.city = City.objects.create(name="Almaty", country=cls.kaz, population=100)
        cls.change_url = f"/atlas/city/{cls.city.pk}/change/"

    def setUp(self):
        self.client.force_login(self.admin)

    def test_select_ajax_and_multiple_actions(self):
        for url, tag, name in (
            (self.city_url, "material-select", "country"),
            (self.change_url, "material-autocomplete", "country"),
            ("/atlas/sea/add/", "material-autocomplete", "basin_countries"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, f'<div class="mf-relation"><{tag}')
                values = (
                    [self.kaz.code, self.fra.code]
                    if name == "basin_countries"
                    else [self.kaz.pk]
                )
                actions = self.client.get(
                    url, {"_related": name, "value": values}
                ).json()["actions"]
                self.assertEqual(actions[0]["url"], "/atlas/country/add/")
                self.assertEqual(
                    "delete" in [a["action"] for a in actions], url != self.change_url
                )
                self.assertEqual(
                    {a["value"] for a in actions if "value" in a}, set(map(str, values))
                )
                self.assertEqual(actions[-1]["action"], "lookup")
                detail = next(a for a in actions if a["action"] == "detail")
                self.assertContains(
                    self.client.get(detail["url"], headers=HEADERS),
                    "mf-related-content",
                )
        self.assertNotContains(self.client.get("/atlas/country/add/"), "mf-relation")
        nested = f"/atlas/country/{self.kaz.pk}/cities/add/"
        self.assertNotContains(self.client.get(nested), "mf-relation")
        self.assertEqual(
            self.client.get(nested, {"_related": "country"}).status_code, 404
        )

    def test_create_validation_rename_and_delete(self):
        url = "/atlas/country/add/"
        data = {"name": "Example", "code": "KAZ", "continent": "Asia"}
        invalid = self.client.post(url, data, headers=HEADERS)
        self.assertContains(invalid, 'id="id_related_code"')
        self.assertContains(invalid, 'selected="selected" value="Asia"')
        self.assertContains(invalid, 'hx-target="#mf-related"')
        self.assertIn("HX-Target", invalid.headers["Vary"])
        data["code"] = "EX"
        pk = self.client.post(url, data, headers=HEADERS).json()["pk"]
        choice = {"_related": "country", "pk": pk}
        self.assertEqual(
            self.client.get(self.city_url, choice).json(),
            {"value": pk, "label": "Example"},
        )
        data["name"] = "Renamed"
        base = f"/atlas/country/{pk}/"
        self.assertEqual(
            self.client.post(base + "change/", data, headers=HEADERS).json()["pk"], pk
        )
        self.assertEqual(
            self.client.get(self.change_url, choice).json()["label"], "Renamed"
        )
        self.assertContains(
            self.client.get(base + "delete/", headers=HEADERS), 'icon="delete"'
        )
        self.assertTrue(
            self.client.post(base + "delete/", headers=HEADERS).json()["deleted"]
        )
        self.assertEqual(self.client.get(self.city_url, choice).status_code, 404)
        self.assertFalse(Country.objects.filter(pk=pk).exists())
        self.assertEqual(City.objects.count(), 1)

    def test_parent_and_object_permissions_and_target_scope(self):
        editor = User.objects.create_user("creator")
        editor.user_permissions.add(
            *Permission.objects.filter(codename__in=["add_city", "view_country"])
        )
        self.client.force_login(editor)
        query = {"_related": "country", "value": self.kaz.pk}
        actions = self.client.get(self.city_url, query).json()["actions"]
        self.assertEqual([a["action"] for a in actions], ["detail", "lookup"])
        for code in ("BAN", "HID"):
            obj = Country.objects.create(code=code, name="Private")
            query["value"] = obj.pk
            actions = self.client.get(self.city_url, query).json()["actions"]
            self.assertEqual([a["action"] for a in actions], ["lookup"])
            self.assertEqual(
                self.client.get(self.city_url, {**query, "pk": obj.pk}).status_code, 404
            )
        self.assertEqual(
            self.client.post("/atlas/country/add/", {}, headers=HEADERS).status_code,
            403,
        )
        self.assertEqual(self.client.get(self.change_url, query).status_code, 403)
        self.assertEqual(
            self.client.get(self.city_url, {"_related": "name"}).status_code, 404
        )
        self.assertEqual(
            self.client.get(
                self.city_url, {"_related": "country", "pk": "invalid"}
            ).status_code,
            404,
        )

    def test_formset_rows_and_to_field_name_use_the_chosen_mount(self):
        self.assertContains(
            self.client.get(self.plan_url), 'class="mf-relation"', count=4
        )
        for index, obj, other in ((0, self.kaz, self.fra), (1, self.fra, self.kaz)):
            query = {"_related": f"trip-formset-stops-{index}-country"}
            choice = self.client.get(self.plan_url, {**query, "pk": obj.pk}).json()
            self.assertEqual(
                choice, {"value": obj.code, "label": f"{obj.name} ({obj.code})"}
            )
            self.assertEqual(
                self.client.get(self.plan_url, {**query, "pk": other.pk}).status_code,
                404,
            )
            actions = self.client.get(
                self.plan_url, {**query, "value": obj.code}
            ).json()["actions"]
            self.assertEqual(actions[1]["url"], f"/trips/local/{obj.pk}/detail/")
        with patch.object(
            Journeys, "get_related_viewset", ModelViewset.get_related_viewset
        ):
            self.assertNotContains(
                self.client.get(self.plan_url), 'class="mf-relation"'
            )
            self.assertEqual(self.client.get(self.plan_url, query).status_code, 404)

    def test_explicit_nested_route_checks_the_parent_and_limits_cities(self):
        url = f"/trips/choose/{self.kaz.pk}/add/"
        query = {"_related": "capital", "value": self.city.pk}
        actions = self.client.get(url, query).json()["actions"]
        base = f"/trips/local/{self.kaz.pk}/cities/"
        self.assertEqual(actions[0]["url"], base + "add/")
        self.assertEqual(actions[1]["url"], base + f"{self.city.pk}/detail/")
        paris = City.objects.create(name="Paris", country=self.fra, population=100)
        choices = self.client.get(url, {**query, "_lookup": "list"})
        self.assertContains(choices, "Almaty")
        self.assertNotContains(choices, "Paris")
        result = self.client.get(
            url, {**query, "_lookup": "resolve", "value": paris.pk}
        ).json()
        self.assertIn("error", result)
        self.assertEqual(
            self.client.get(url, {**query, "pk": paris.pk}).status_code, 404
        )
        self.kaz.code = "BAN"
        self.kaz.save()
        self.assertEqual(self.client.get(url, query).status_code, 404)

    def test_lookup_uses_prefixed_row_and_does_not_confuse_duplicate_labels(self):
        query = {"_related": "trip-formset-stops-1-country", "_lookup": "list"}
        response = self.client.get(self.plan_url, query)
        self.assertContains(response, 'value="FRA"')
        self.assertNotContains(response, "Kazakhstan")
        query["_lookup"] = "resolve"
        result = self.client.get(self.plan_url, {**query, "value": "KAZ"}).json()
        self.assertIn("error", result)
        result = self.client.get(self.plan_url, {**query, "value": "FRA"}).json()
        self.assertEqual(result["choices"], [{"value": "FRA", "label": "France (FRA)"}])
        other = Country.objects.create(code="FR2", name="France")
        query = {"_related": "basin_countries", "_lookup": "resolve"}
        url = "/atlas/sea/add/"
        result = self.client.get(
            url, {**query, "value": [other.code, "FRA", other.code]}
        ).json()
        self.assertEqual(
            result["choices"],
            [
                {"value": "FR2", "label": "France"},
                {"value": "FRA", "label": "France"},
            ],
        )
        self.assertEqual(self.client.get(url, query).json(), {"choices": []})

    def test_lookup_filters_searches_and_rechecks_the_whole_selection(self):
        url = "/atlas/sea/add/"
        query = {"_related": "basin_countries", "_lookup": "list"}
        for code in ("BAN", "HID"):
            Country.objects.create(code=code, name="Private")
        response = self.client.get(url, query)
        self.assertNotContains(response, "Private")
        self.assertContains(response, "France")
        response = self.client.get(url, {**query, "continent": "Asia"})
        self.assertContains(response, "Kazakhstan")
        self.assertNotContains(response, "France")
        response = self.client.get(url, {**query, "_search": ".fra"})
        self.assertContains(response, "France")
        self.assertNotContains(response, "Kazakhstan")
        query["_lookup"] = "resolve"
        for code in ("BAN", "HID", "XXX"):
            result = self.client.get(url, {**query, "value": ["FRA", code]}).json()
            self.assertIn("error", result)
            self.assertNotIn("choices", result)
        query = {"_related": "country", "_lookup": "resolve"}
        for value in ("invalid", "9999999999999999999999999", [1, 2]):
            self.assertIn(
                "error",
                self.client.get(self.city_url, {**query, "value": value}).json(),
            )
        self.assertEqual(
            self.client.get(url, {"_related": "ocean", "_lookup": "list"}).status_code,
            404,
        )

    def test_country_codes_round_trip_through_the_sea_form(self):
        ocean = Ocean.objects.create(name="Atlantic", area=1000)
        data = {
            "ocean": ocean.pk,
            "name": "Test sea",
            "area": 100,
            "basin_countries": ["FRA", "KAZ"],
        }
        self.assertEqual(self.client.post("/atlas/sea/add/", data).status_code, 302)
        sea = Sea.objects.get()
        self.assertCountEqual(sea.basin_countries.all(), [self.kaz, self.fra])
        url = f"/atlas/sea/{sea.pk}/change/"
        response = self.client.get(url)
        for code in data["basin_countries"]:
            self.assertContains(response, f'value="{code}" selected="selected"')
        data.pop("basin_countries")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(sea.basin_countries.exists())

    def test_lookup_respects_list_permission_and_limits_results(self):
        query = {"_related": "country", "_lookup": "list"}
        with patch.object(CountryViewset, "list_paginate_by", 1):
            first = self.client.get(self.city_url, query)
            self.assertContains(first, "France")
            self.assertNotContains(first, "Kazakhstan")
            second = self.client.get(self.city_url, {**query, "page": 2})
            self.assertNotContains(second, "France")
            self.assertContains(second, "Kazakhstan")
            self.assertEqual(
                self.client.get(self.city_url, {**query, "page": -1}).status_code, 404
            )
        editor = User.objects.create_user("no_list")
        editor.user_permissions.add(Permission.objects.get(codename="add_city"))
        self.client.force_login(editor)
        self.assertEqual(self.client.get(self.city_url, query).status_code, 404)
        query.update(_lookup="resolve", value=self.kaz.pk)
        self.assertEqual(self.client.get(self.city_url, query).status_code, 404)

    def test_dependent_lookup_intersects_the_original_choices(self):
        query = {"_related": "trip-destination", "_parent": "Asia"}
        page = self.client.get(self.plan_url, {**query, "_lookup": "list"})
        self.assertContains(page, "Kazakhstan")
        self.assertNotContains(page, "Not a choice")
        self.assertNotContains(page, "France")
        resolve = {**query, "_lookup": "resolve", "value": self.off.pk}
        self.assertIn("error", self.client.get(self.plan_url, resolve).json())
        self.assertEqual(
            self.client.get(self.plan_url, {**query, "pk": self.kaz.pk}).json()[
                "label"
            ],
            "Kazakhstan",
        )
        for obj in (self.fra, self.off):
            self.assertEqual(
                self.client.get(self.plan_url, {**query, "pk": obj.pk}).status_code, 404
            )
        options = self.client.get(
            self.plan_url, {"_options": "trip-destination", "value": "Asia"}
        )
        self.assertContains(options, "Kazakhstan")
        self.assertNotContains(options, "Not a choice")
