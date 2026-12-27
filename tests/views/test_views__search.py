from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection, models
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path
from django_filters import FilterSet

from material.contrib.import_export import ExportViewsetMixin
from material.urls import DeleteViewMixin, ModelViewset
from material.views import ListModelView, NoCountPaginator
from material.views.search import get_search_results


class SearchOrder(models.Model):
    name = models.CharField(max_length=50)
    size = models.BigIntegerField(default=1)
    active = models.BooleanField(default=True)


class SearchLine(models.Model):
    order = models.ForeignKey(SearchOrder, models.CASCADE, related_name="lines")
    name = models.CharField(max_length=50)


class OrderViewset(DeleteViewMixin, ModelViewset):
    model = SearchOrder
    list_columns = ("name", "size")
    list_search_fields = ("size__exact", "name", "lines__name")
    list_filter_fields = ("active",)

    def get_queryset(self, request):
        return SearchOrder.objects.exclude(name="Private")


class RankedOrders(ExportViewsetMixin, OrderViewset):
    model = SearchOrder
    list_columns = ("name", "size", "active")
    list_sortable_by = ("name", "size")
    list_search_fields = None
    list_ordering_fields = ("name",)
    list_paginate_by = 1
    list_filterset_initial = {"active": "true"}

    def get_search_results(self, request, queryset, search_term):
        return queryset.filter(lines__name__icontains=search_term).order_by("-size")


class StandaloneOrders(ListModelView):
    model = SearchOrder
    get_search_results = RankedOrders.get_search_results


urlpatterns = [
    path("orders/", OrderViewset().urls),
    path(
        "overview/",
        OrderViewset(
            app_name="overview",
            list_paginate_by=1,
            list_view_kwargs={"max_show_all": 2, "show_full_result_count": True},
        ).urls,
    ),
    path("ranked/", RankedOrders(app_name="ranked").urls),
    path("standalone/", StandaloneOrders.as_view()),
    path(
        "lines/",
        OrderViewset(app_name="lines", list_search_fields=("lines__name",)).urls,
    ),
    path(
        "sizes/",
        OrderViewset(app_name="sizes", list_search_fields=("size__exact",)).urls,
    ),
    path(
        "names/",
        OrderViewset(
            app_name="names", list_search_fields=("^name", "=lines__name")
        ).urls,
    ),
]


@override_settings(ROOT_URLCONF=__name__)
class SearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin")
        cls.split = SearchOrder.objects.create(name="Separate", size=12)
        cls.match = SearchOrder.objects.create(name="Together", size=42)
        cls.other = SearchOrder.objects.create(name="Private", size=42)
        cls.inactive = SearchOrder.objects.create(
            name="Archived", active=False, size=42
        )
        for order, names in [
            (cls.split, ["blue", "sky"]),
            (cls.match, ["blue sky", "blue sky again"]),
            (cls.other, ["blue sky"]),
            (cls.inactive, ["blue sky"]),
        ]:
            for name in names:
                SearchLine.objects.create(order=order, name=name)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_show_all_at_the_limit_and_after_the_selection_grows(self):
        url = "/overview/?active=true&_search=blue&_orderby=name&page=2"
        second = self.client.get(url)
        self.assertContains(second, "2 of 3")
        self.assertContains(second, "Show all")
        self.assertEqual(list(second.context["object_list"]), [self.match])

        expanded = self.client.get(url + "&_all=1")
        self.assertContains(expanded, "Show pages")
        self.assertNotContains(expanded, "<material-pagination")
        self.assertFalse(expanded.context["is_paginated"])
        self.assertEqual(
            list(expanded.context["object_list"]), [self.split, self.match]
        )
        self.assertContains(expanded, 'data-total="2"')

        SearchOrder.objects.create(name="Blueberry")
        stale = self.client.get(url + "&_all=1")
        self.assertNotContains(stale, "Show all")
        self.assertNotContains(stale, "Show pages")
        self.assertTrue(stale.context["is_paginated"])
        self.assertEqual(list(stale.context["object_list"]), [self.split])

    def test_only_a_filtered_list_with_totals_enabled_counts_twice(self):
        for url, expected, counts in (
            ("/overview/?page=2&_orderby=name", "3 items", 1),
            ("/overview/?active=unknown", "3 items", 1),
            ("/overview/?active=false", "1 of 3", 2),
            ("/overview/?_search=missing&_all=1", "0 of 3", 2),
            ("/orders/?active=true&_all=1", "2 items", 1),
        ):
            with self.subTest(url=url):
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(url)
                self.assertContains(response, expected)
                self.assertNotContains(response, "Show all")
                self.assertNotContains(response, "Show pages")
                self.assertEqual(
                    sum("COUNT(" in q["sql"].upper() for q in queries), counts
                )

    def test_no_count_paginator_ignores_show_all_and_totals(self):
        with patch.object(ListModelView, "paginator_class", NoCountPaginator):
            with CaptureQueriesContext(connection) as queries:
                result = self.client.get("/overview/?active=true&_all=1")
        self.assertNotIn("COUNT(", " ".join(q["sql"] for q in queries).upper())
        self.assertNotContains(result, "Show all")
        self.assertNotContains(result, "Show pages")
        self.assertEqual(len(result.context["object_list"]), 1)

    def test_total_keeps_the_view_and_filterset_scopes(self):
        class VisibleOrders(FilterSet):
            class Meta:
                model = SearchOrder
                fields = ("active",)

            @property
            def qs(self):
                return super().qs.exclude(name="Private")

        class Listing(ListModelView):
            model = SearchOrder
            search_fields = ("name",)
            filterset_class = VisibleOrders
            filterset_initial = {"active": "true"}
            show_full_result_count = True

            def get_queryset(self):
                return super().get_queryset().filter(size=42)

        view = Listing()
        view.setup(RequestFactory().get("/", {"_search": "Together"}))
        view.object_list = view.get_queryset()
        self.assertEqual(list(view.object_list), [self.match])
        self.assertEqual(view.full_result_count, 2)

    def results(self, term, path="/orders/"):
        response = self.client.get(path, {"_search": term, "active": "true"})
        self.assertEqual(response.status_code, 200)
        return list(response.context["object_list"])

    def test_terms_must_match_the_same_line_without_duplicates(self):
        self.assertEqual(self.results("blue sky", "/lines/"), [self.match])

    def test_typed_lookup_keeps_text_alternatives_and_exact_matches(self):
        self.assertEqual(self.results("Separate"), [self.split])
        self.assertEqual(self.results("42"), [self.match])
        self.assertEqual(self.results("42 sky"), [self.match])
        self.assertEqual(self.results("42 sky", "/sizes/"), [])

    def test_invalid_comparison_and_date_do_not_require_extra_queries(self):
        with self.assertNumQueries(1):
            matches = get_search_results(
                User.objects.all(),
                ("pk__gte", "last_login__exact", "username"),
                "admin",
            )
            self.assertEqual(list(matches), [self.admin])

    def test_phrases_and_search_prefixes(self):
        self.assertEqual(self.results("sep", "/names/"), [self.split])
        self.assertEqual(self.results("par", "/names/"), [])
        self.assertEqual(self.results('"blue sky"', "/names/"), [self.match])
        self.assertEqual(self.results("blue sky", "/names/"), [])

    def test_filtered_bulk_action_uses_the_same_matches_as_the_list(self):
        self.assertEqual(self.results("blue sky"), [self.match])
        url = "/orders/action/delete/?active=true&_search=blue+sky"
        response = self.client.post(url, {"select_all": "1"})
        self.assertContains(response, "1 object will be deleted")
        response = self.client.post(url, {"select_all": "1", "_confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertCountEqual(
            SearchOrder.objects.all(), [self.split, self.other, self.inactive]
        )

    def test_no_valid_lookup_cannot_expand_a_bulk_selection(self):
        response = self.client.post(
            "/sizes/action/delete/?_search=42+sky", {"select_all": "1", "_confirm": "1"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SearchOrder.objects.count(), 4)

    def test_custom_search_ranks_distinct_rows_and_respects_user_sort(self):
        tied = SearchOrder.objects.create(name="Another", size=42)
        SearchLine.objects.create(order=tied, name="blue")
        first = self.client.get("/ranked/?_search=blue")
        self.assertContains(first, "<material-search-app-bar")
        self.assertContains(first, 'data-term="-size"')
        self.assertNotContains(first, 'data-term="name"')
        self.assertEqual(first.context["paginator"].count, 3)
        self.assertEqual(list(first.context["object_list"]), [tied])
        second = self.client.get("/ranked/?_search=blue&page=2")
        self.assertEqual(list(second.context["object_list"]), [self.match])
        ordered = self.client.get("/ranked/?_search=blue&_orderby=-name&page=2")
        self.assertEqual(list(ordered.context["object_list"]), [self.split])
        self.assertContains(ordered, 'aria-sort="descending"')

    def test_return_to_results_after_add_or_edit(self):
        query = "_search=blue&active=true&_orderby=-size&page=2"
        listing = f"/ranked/?{query}"
        response = self.client.get(listing)
        for url in ("/ranked/add/", f"/ranked/{self.split.pk}/change/"):
            with self.subTest(url=url):
                self.assertContains(response, f'href="{url}"')
                data = {"name": "Updated", "size": 12, "active": "on"}
                saved = self.client.post(url, {**data, "_list_query": query})
                self.assertRedirects(saved, listing)
                direct = self.client.post(f"{url}?_list_query=page%3D2", data)
                self.assertRedirects(direct, "/ranked/")

    def test_return_after_last_row_on_page_is_deleted(self):
        query = "_search=blue&active=true&_orderby=-size&page=2"
        result = self.client.post(
            f"/ranked/{self.split.pk}/delete/", {"_list_query": query}, follow=True
        )
        self.assertRedirects(result, f"/ranked/?{query}")
        self.assertEqual(result.context["page_obj"].number, 1)
        self.assertEqual(list(result.context["object_list"]), [self.match])

    def test_search_scope_is_preserved_even_for_external_results(self):
        with patch.object(
            RankedOrders, "get_search_results", return_value=SearchOrder.objects.all()
        ) as search:
            response = self.client.get(
                "/ranked/", {"_search": '"blue sky"', "active": "false"}
            )
            self.assertEqual(list(response.context["object_list"]), [self.inactive])
            request, scoped, term = search.call_args.args
            self.assertEqual(request.user, self.admin)
            self.assertEqual(list(scoped), [self.inactive])
            self.assertEqual(term, '"blue sky"')

    def test_unavailable_sort_does_not_replace_relevance(self):
        response = self.client.get("/ranked/?_search=blue&_orderby=active")
        self.assertEqual(list(response.context["object_list"]), [self.match])
        self.assertContains(response, 'data-term="-size"')
        self.assertContains(response, 'href-template="?_search=blue&amp;page={page}"')

    def test_custom_search_applies_to_export_and_select_all_across_pages(self):
        data = {"select_all": "1", "_confirm": "1"}
        with patch.object(
            RankedOrders,
            "get_search_results",
            autospec=True,
            side_effect=RankedOrders.get_search_results,
        ) as search:
            response = self.client.post(
                "/ranked/export/?_search=blue", {**data, "file_format": "0"}
            )
            search.assert_called_once()
        self.assertContains(response, "Together", count=1, status_code=201)
        self.assertContains(response, "Separate", status_code=201)
        self.assertNotContains(response, "Private", status_code=201)
        self.assertNotContains(response, "Archived", status_code=201)
        result = self.client.post("/ranked/action/delete/?_search=blue", data)
        self.assertEqual(result.status_code, 302)
        self.assertCountEqual(SearchOrder.objects.all(), [self.other, self.inactive])

    def test_empty_or_failed_search_cannot_expand_selection(self):
        url = "/ranked/action/delete/?_search=missing"
        data = {"select_all": "1", "_confirm": "1"}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(SearchOrder.objects.count(), 4)
        with patch.object(RankedOrders, "get_search_results", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.client.post(url, data)
        self.assertEqual(SearchOrder.objects.count(), 4)

    def test_invalid_search_result_stops_the_action(self):
        for result in (None, User.objects.all()):
            with patch.object(RankedOrders, "get_search_results", return_value=result):
                with self.assertRaisesRegex(TypeError, "get_search_results"):
                    self.client.post(
                        "/ranked/action/delete/?_search=test",
                        {"select_all": "1", "_confirm": "1"},
                    )
        self.assertEqual(SearchOrder.objects.count(), 4)
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_standalone_search_and_empty_term(self):
        response = self.client.get("/standalone/?_search=blue+sky")
        self.assertContains(response, "<material-search-app-bar")
        self.assertCountEqual(
            response.context["object_list"], [self.match, self.other, self.inactive]
        )
        with patch.object(RankedOrders, "get_search_results") as search:
            response = self.client.get("/ranked/?_search=")
            self.assertContains(response, "<material-search-app-bar")
            search.assert_not_called()
