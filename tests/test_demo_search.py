"""Optional search integrations. The regular tests stub both document clients.

MATERIAL_POSTGRES_DB=atlas uv run --with 'psycopg[binary]' manage.py test tests.test_demo_search
MATERIAL_OPENSEARCH_URL=http://localhost:9200 uv run --with django-opensearch-dsl manage.py test tests.test_demo_search
uv run --with django-haystack --with whoosh-reloaded --with django-elasticsearch-dsl manage.py test tests.test_demo_search --settings=tests.settings
"""

import csv
from importlib.util import find_spec
from io import StringIO
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import path

from demo.branding.sites import DemoSite
from demo.crud.atlas.models import Continent, Ocean
from demo.crud.atlas.viewset import (
    DocumentOceanViewset,
    ElasticsearchOceanViewset,
    HaystackOceanViewset,
    OceanViewset,
    OpenSearchOceanViewset,
)

# Only published entries are eligible. Split the matches across two pages.
published = Ocean.objects.filter(slug__isnull=False)
oceans = OceanViewset(app_name="oceans", queryset=published, list_paginate_by=2)
indexed = HaystackOceanViewset(
    app_name="indexed", queryset=published, list_paginate_by=2
)
elastic = ElasticsearchOceanViewset(app_name="elastic", queryset=published)
opensearch = OpenSearchOceanViewset(app_name="opensearch", queryset=published)
urlpatterns = [path("", DemoSite(viewsets=[oceans, indexed, elastic, opensearch]).urls)]


@override_settings(ROOT_URLCONF=__name__)
class OceanSearchTests(TestCase):
    url = "/oceans/"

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

    def page(self, params, number=1, *, total=None):
        response = self.client.get(self.url, {**params, "page": number})
        self.assertContains(response, "<material-search-app-bar")
        if total is not None:
            self.assertEqual(response.context["paginator"].count, total)
        return [ocean.pk for ocean in response.context["object_list"]]

    def export(self, params):
        response = self.client.post(
            self.url + "export/?" + urlencode(params),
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

    def check_filtered_export(self):
        params = {"_search": "Pacific", "area_min": 20000000}
        matches = self.page(params, total=3) + self.page(params, 2)
        self.assertCountEqual(self.export(params), matches)
        ordered = {**params, "_orderby": "area"}
        self.assertEqual(self.page(ordered), ["Indian", "Atlantic"])
        self.assertEqual(self.page(ordered, 2), ["Pacific"])
        return matches

    def test_filtered_export_matches_every_page_and_respects_visibility(self):
        self.assertCountEqual(
            self.check_filtered_export(), ["Pacific", "Atlantic", "Indian"]
        )

    @skipUnless(
        find_spec("haystack")
        and find_spec("whoosh")
        and not hasattr(settings, "HAYSTACK_CONNECTIONS"),
        "Use django-haystack and whoosh-reloaded with tests.settings",
    )
    @override_settings(
        HAYSTACK_CONNECTIONS={
            "default": {
                "ENGINE": "haystack.backends.whoosh_backend.WhooshEngine",
                "STORAGE": "ram",
            }
        },
    )
    @override_settings(INSTALLED_APPS=[*settings.INSTALLED_APPS, "haystack"])
    def test_haystack_keeps_rank_and_ignores_stale_and_other_model_hits(self):
        from haystack import connections, indexes
        from haystack.query import SearchQuerySet

        from demo.crud.atlas.search_indexes import OceanIndex

        class ContinentIndex(indexes.SearchIndex):
            text = indexes.CharField(document=True, model_attr="biggest_mountain")

            def get_model(self):
                return Continent

        engine = connections["default"]
        registry = engine.get_unified_index()
        registry.build(indexes=[OceanIndex(), ContinentIndex()])
        self.addCleanup(registry.reset)
        backend = engine.get_backend()
        self.assertFalse(backend.use_file_storage)
        self.addCleanup(backend.clear)
        stale = Ocean(name="Tethys", description="Pacific")
        backend.update(OceanIndex(), [*Ocean.objects.all(), stale])
        backend.update(
            ContinentIndex(), [Continent(name="Pacific", biggest_mountain="Kibo")]
        )
        self.assertEqual(
            [hit.pk for hit in SearchQuerySet().auto_query("Kibo")], ["Pacific"]
        )

        self.url = "/indexed/"
        self.assertEqual(self.page({"_search": "Kibo"}), [])
        self.assertEqual(self.export({"_search": "Kibo"}), [])
        with self.assertNumQueries(1):
            results = indexed.get_search_results(
                None, published.filter(area__gte=20000000), "Pacific"
            )
            ranked = [o.pk for o in results]
        self.assertEqual(ranked, ["Pacific", "Atlantic", "Indian"])
        self.assertEqual(self.check_filtered_export(), ranked)

    @skipUnless(
        hasattr(settings, "OPENSEARCH_DSL") or find_spec("django_elasticsearch_dsl"),
        "Configure OpenSearch or install django-elasticsearch-dsl",
    )
    def test_document_indexes_both_search_fields(self):
        from demo.crud.atlas.documents import OceanDocument

        ocean = Ocean.objects.get(name="Pacific")
        self.assertEqual(
            OceanDocument().prepare(ocean),
            {"name": ocean.name, "description": ocean.description},
        )
        viewset = opensearch if hasattr(settings, "OPENSEARCH_DSL") else elastic
        query = viewset.get_search("Pacific").to_dict()["query"]["multi_match"]
        self.assertEqual(query["fields"], ["name^3", "description"])
        self.assertEqual(query["query"], "Pacific")

    @patch.object(DocumentOceanViewset, "get_search")
    def test_document_search_uses_every_batch_and_breaks_ties_by_name(self, get_search):
        def batches():
            # Stale, private, filtered out, duplicate, then two tied hits.
            for batch in (
                [("Tethys", 6), ("Pacific", 5)],
                [("Southern", 4), ("Arctic", 3)],
                [("Pacific", 2), ("Atlantic", 1)],
                [("Indian", 1)],
            ):
                for key, score in batch:
                    yield SimpleNamespace(meta=SimpleNamespace(id=key, score=score))

        search = get_search.return_value.sort.return_value
        search.extra.return_value.iterate.side_effect = batches
        search.params.return_value.scan.side_effect = batches
        for url in ("/elastic/", "/opensearch/"):
            with self.subTest(url=url):
                self.url = url
                self.assertEqual(
                    self.check_filtered_export(), ["Pacific", "Atlantic", "Indian"]
                )
        get_search.assert_called_with("Pacific")
        get_search.return_value.sort.assert_called_with("_score", "name.raw")
        search.params.assert_called_with(size=2, preserve_order=True)

    @patch.object(DocumentOceanViewset, "get_search")
    def test_empty_or_failed_document_search_never_exports_all(self, get_search):
        params = {"_search": "missing", "area_min": 20000000}
        search = get_search.return_value.sort.return_value

        def interrupted():
            yield SimpleNamespace(meta=SimpleNamespace(id="Pacific"))
            raise TimeoutError("Second batch unavailable")

        for url, hits in (
            ("/elastic/", search.extra.return_value.iterate),
            ("/opensearch/", search.params.return_value.scan),
        ):
            with self.subTest(url=url):
                self.url = url
                hits.return_value = []
                self.assertEqual(self.page(params, total=0), [])
                self.assertEqual(self.export(params), [])
                hits.side_effect = interrupted
                with self.assertRaises(TimeoutError):
                    self.export(params)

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
