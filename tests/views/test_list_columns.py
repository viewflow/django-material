"""Explicit list columns and shorthand declarations share one table."""

from django.core.exceptions import ImproperlyConfigured
from django.db.models import F, Value
from django.db.models.functions import Lower
from django.test import RequestFactory, TestCase

from demo.crud.atlas.models import City, Country
from material.urls import ModelViewset
from material.views import Column, ListModelView, display


class Cities(ListModelView):
    model = City

    @display(description="Nation", ordering="country__name")
    def country(self, obj):
        return self.request.GET["prefix"] + obj.country.code


class Atlas(ModelViewset):
    model = City

    @display(description="Country code", ordering="country__code")
    def country(self, obj):
        return obj.country.code


class ListColumnTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.france = Country.objects.create(name="France", code="FR")
        cls.city = City.objects.create(name="Paris", country=cls.france, population=12)

    def view(self, columns, term="", prefix="!", **kwargs):
        view = Cities(viewset=Atlas(), columns=columns, **kwargs)
        view.setup(RequestFactory().get("/", {"_orderby": term, "prefix": prefix}))
        view.get_object_url = lambda obj: f"/city/{obj.pk}/"
        return view

    def test_collisions_and_reusing_a_declaration_across_requests(self):
        columns = [
            "name",
            "country",
            Column("nation", field="country"),
            Column("abbreviation", viewset="country"),
            Column("local", view="country", description="Local"),
        ]
        for prefix in ("A", "B"):
            view = self.view(columns, "-local", prefix)
            self.assertEqual(view.get_ordering(), ["-country__name"])
            self.assertEqual(view.list_columns["country"].header(), "Nation")
            self.assertEqual(view.list_columns["local"].header(), "Local")
            self.assertEqual(
                view.list_columns["abbreviation"].orderby(), "country__code"
            )
            ((_, row),) = view.get_page_data([self.city])
            self.assertEqual(
                [col.attr_name for col, value in row],
                ["name", "country", "nation", "abbreviation", "local"],
            )
            self.assertEqual(
                [v for c, v in row],
                [
                    f'<a href="/city/{self.city.pk}/">Paris</a>',
                    prefix + "FR",
                    "France",
                    "FR",
                    prefix + "FR",
                ],
            )

    def test_field_alias_and_repeated_path_share_related_queries(self):
        City.objects.create(name="Lyon", country=self.france, population=3)
        columns = (
            Column("city", field="name", link=False),
            "country__name",
            Column("upper", field="country__name", formatter=str.upper, link=True),
            Column("country_id"),
        )
        view = self.view(columns, "-upper")
        self.assertEqual(view.get_ordering(), ["-country__name"])
        with self.assertNumQueries(2):
            rows = list(view.get_page_data(City.objects.order_by("name")))
        for city, row in rows:
            self.assertEqual(
                [v for c, v in row],
                [
                    city.name,
                    "France",
                    f'<a href="/city/{city.pk}/">FRANCE</a>',
                    str(self.france.pk),
                ],
            )

    def test_model_method_property_annotation_and_callable(self):
        @display(description="Small", boolean=True)
        def small(obj):
            return obj.population < 10

        view = self.view(
            [
                "name",
                Column("summary", model="__str__"),
                Column(model="formatted_population"),
                Column("score", annotation="rank"),
                Column("compact", value=small),
                Column("none", value=lambda obj: None, empty_value="—"),
            ],
            "score",
        )
        self.assertEqual(view.get_ordering(), ["rank"])
        self.assertEqual(view.list_columns["compact"].header(), "Small")
        cities = City.objects.annotate(rank=Value(0)).select_related("country")
        ((_, row),) = view.get_page_data(cities)
        values = [v for c, v in row]
        self.assertEqual(values[1:4], ["Paris, France", "12", "0"])
        self.assertEqual(values[4].icon_name, "close")
        self.assertEqual(values[5], "—")
        with self.assertRaisesMessage(ImproperlyConfigured, "rank"):
            list(view.get_page_data([self.city]))

    def test_sort_restrictions_and_explicit_overrides(self):
        columns = [
            Column("name", ordering=False),
            Column(view="country", ordering=Lower("country__name")),
            Column("population", ordering=F("population")),
        ]
        view = self.view(
            columns, "name,-country,population", sortable_by=("name", "country")
        )
        self.assertEqual(list(view.sortable_columns), ["country"])
        self.assertEqual(view.get_ordering(), [Lower("country__name").desc()])

    def test_invalid_sources_and_duplicate_keys(self):
        with self.assertRaises(ValueError):
            Column("country", view="country", field="country")
        with self.assertRaises(ValueError):
            Column("country", tablet=9)
        with self.assertRaisesMessage(ValueError, "priority"):
            Column("country", priority="high")
        with self.assertRaisesMessage(ImproperlyConfigured, "Duplicate list column"):
            self.view(["country", Column(view="country")]).list_columns
        for item in (
            Column("bad"),
            Column("country__cities__name"),
            Column(view="bad"),
            Column(model="bad"),
            Column(viewset="bad"),
        ):
            with (
                self.subTest(source=item.kind),
                self.assertRaises(ImproperlyConfigured),
            ):
                self.view([item]).list_columns

    def test_editing_only_accepts_the_actual_model_field(self):
        for column in (
            Column("population", field="name"),
            Column("population", view="country"),
        ):
            view = self.view(["name", column], editable=("population",))
            with self.assertRaisesMessage(ImproperlyConfigured, "population"):
                view.get_formset_class()
