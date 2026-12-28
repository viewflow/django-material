"""Run the ranking tests with the demo settings and a PostgreSQL test database.

MATERIAL_POSTGRES_DB=atlas uv run --with 'psycopg[binary]' manage.py test tests.test_demo_search
"""

import csv
from io import StringIO
from unittest import skipUnless
from urllib.parse import urlencode

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import path

from demo.branding.sites import DemoSite
from demo.crud.atlas.models import Ocean
from demo.crud.atlas.viewset import OceanViewset

# Only published entries are eligible. Split equal ranks across two pages.
oceans = OceanViewset(
    app_name="oceans",
    queryset=Ocean.objects.filter(slug__isnull=False),
    list_paginate_by=2,
)
urlpatterns = [path("", DemoSite(viewsets=[oceans]).urls)]


@override_settings(ROOT_URLCONF=__name__)
class OceanSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = User.objects.create_superuser("editor")
        Ocean.objects.bulk_create(
            [
                Ocean(
                    name="Pacific",
                    slug="pacific",
                    area=168723000,
                    description="The largest basin on Earth.",
                ),
                Ocean(
                    name="Indian",
                    slug="indian",
                    area=70560000,
                    description="Water flows from the Pacific through Indonesia into the Indian Ocean.",
                ),
                Ocean(
                    name="Atlantic",
                    slug="atlantic",
                    area=85133000,
                    description="The Panama Canal connects it to the Pacific Ocean.",
                ),
                Ocean(
                    name="Arctic",
                    slug="arctic",
                    area=14056000,
                    description="The Bering Strait connects it to the Pacific Ocean.",
                ),
                Ocean(
                    name="Southern",
                    slug=None,
                    area=21960000,
                    description="Borders the Pacific Ocean and the Atlantic.",
                ),
            ]
        )

    def setUp(self):
        self.client.force_login(self.editor)

    def page(self, params, number=1):
        response = self.client.get("/oceans/", {**params, "page": number})
        self.assertContains(response, "<material-search-app-bar")
        return [ocean.pk for ocean in response.context["object_list"]]

    def export(self, params):
        response = self.client.post(
            "/oceans/export/?" + urlencode(params),
            {"select_all": "1", "_confirm": "1", "file_format": "0"},
        )
        self.assertEqual(response.status_code, 201)
        return [
            row["name"] for row in csv.DictReader(StringIO(response.content.decode()))
        ]

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL full-text ranking")
    def test_name_outranks_description_and_ties_use_the_primary_key(self):
        params = {"_search": "Pacific", "area_min": 20000000}
        self.assertEqual(self.page(params), ["Pacific", "Atlantic"])
        self.assertEqual(self.page(params, 2), ["Indian"])
        self.assertEqual(self.page({"_search": "basins"}), ["Pacific"])

    def test_filtered_export_matches_every_page_and_respects_visibility(self):
        params = {"_search": "Pacific", "area_min": 20000000}
        matches = self.page(params) + self.page(params, 2)
        self.assertCountEqual(matches, ["Pacific", "Atlantic", "Indian"])
        self.assertCountEqual(self.export(params), matches)
        ordered = {**params, "_orderby": "area"}
        self.assertEqual(self.page(ordered), ["Indian", "Atlantic"])
        self.assertEqual(self.page(ordered, 2), ["Pacific"])

    def test_phrase_and_no_matches(self):
        for term, expected in (
            ("Pacific Ocean", ["Atlantic", "Indian"]),
            ('"Pacific Ocean"', ["Atlantic"]),
            ("inland", []),
        ):
            with self.subTest(term=term):
                params = {"_search": term, "area_min": 20000000}
                self.assertCountEqual(self.page(params), expected)
                self.assertCountEqual(self.export(params), expected)
