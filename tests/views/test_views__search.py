from django.contrib.auth.models import User
from django.db import models
from django.test import TestCase, override_settings
from django.urls import path

from material.urls import DeleteViewMixin, ModelViewset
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


urlpatterns = [
    path("orders/", OrderViewset().urls),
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
