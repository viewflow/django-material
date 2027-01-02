import csv
from io import StringIO

from django.contrib.auth.models import User
from django.db import connection, models
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path
from django_filters import CharFilter, FilterSet

from material.contrib.import_export import ExportViewsetMixin
from material.urls import ModelViewset
from material.views import NoCountPaginator


class Supplier(models.Model):
    name = models.CharField(max_length=32)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


class Receipt(models.Model):
    supplier = models.ForeignKey(Supplier, null=True, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    visible = models.BooleanField(default=True)


class ReceiptLine(models.Model):
    receipt = models.ForeignKey(Receipt, related_name="lines", on_delete=models.CASCADE)
    code = models.CharField(max_length=10)


class ReceiptFilter(FilterSet):
    code = CharFilter(field_name="lines__code")

    class Meta:
        model = Receipt
        fields = ()


class Receipts(ExportViewsetMixin, ModelViewset):
    model = Receipt
    list_columns = ("id", "supplier", "amount")
    list_group_by = "supplier"
    list_group_aggregates = {"total": models.Sum("amount"), "items": models.Count("pk")}
    list_filterset_class = ReceiptFilter
    list_paginate_by = 2

    def get_queryset(self, request):
        return Receipt.objects.filter(visible=True)


urlpatterns = [
    path("rows/", Receipts(app_name="rows").urls),
    path(
        "groups/",
        Receipts(
            app_name="groups",
            list_paginate_by_group=True,
            list_paginate_by=1,
            list_groups_collapsed=True,
            list_group_accordion=True,
        ).urls,
    ),
    path(
        "plain/",
        Receipts(
            app_name="plain",
            list_group_by=None,
            list_view_kwargs={"paginator_class": NoCountPaginator},
        ).urls,
    ),
    path("many/", Receipts(app_name="many", list_paginate_by=50).urls),
]


@override_settings(ROOT_URLCONF=__name__)
class GroupedListTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("admin"))
        self.supplier = Supplier.objects.create(name="Paper")
        self.rows = [
            Receipt.objects.create(supplier=self.supplier, amount=amount)
            for amount in ("10.25", "10.25", "15.25")
        ]
        for row in self.rows:
            ReceiptLine.objects.create(receipt=row, code="blue")
        ReceiptLine.objects.create(receipt=self.rows[0], code="blue")
        Receipt.objects.create(supplier=self.supplier, amount=100)
        hidden = Receipt.objects.create(
            supplier=self.supplier, amount=200, visible=False
        )
        ReceiptLine.objects.create(receipt=hidden, code="blue")

    def test_filtered_group_continues_with_the_full_decimal_total(self):
        for page in (1, 2):
            response = self.client.get(
                "/rows/", {"page": page, "_orderby": "amount", "code": "blue"}
            )
            self.assertContains(response, 'class="row-group"', count=1)
            self.assertContains(response, "Total <bdi>35.75</bdi>")
            self.assertContains(response, "Items <bdi>3</bdi>")
            self.assertContains(response, "(continued)", count=page - 1)
            self.assertContains(response, "tr data-row-link", count=3 - page)
            self.assertEqual(
                list(response.context["object_list"]),
                self.rows[1::-1] if page == 1 else self.rows[2:],
            )

    def test_null_key_and_duplicate_labels_stay_separate(self):
        other = Supplier.objects.create(name="Paper")
        Receipt.objects.create(supplier=other, amount=5)
        Receipt.objects.create(amount=7)
        response = self.client.get("/many/?_orderby=-amount")
        self.assertContains(response, 'class="row-group"', count=3)
        self.assertContains(response, 'data-group="null"')
        self.assertContains(response, "<strong>—</strong>")
        self.assertContains(response, "<strong>Paper</strong>", count=2)
        self.assertContains(response, "Total <bdi>135.75</bdi>")

    def test_group_pages_count_objects_for_selection_and_keys_for_pagination(self):
        Receipt.objects.create(amount=5)
        sizes = []
        for page in (1, 2):
            response = self.client.get("/groups/", {"page": page})
            self.assertContains(response, 'class="row-group collapsed"', count=1)
            self.assertContains(response, "group-accordion")
            self.assertContains(response, 'data-total="5"')
            self.assertEqual(response.context["paginator"].count, 2)
            sizes.append(len(response.context["object_list"]))
        self.assertCountEqual(sizes, [1, 4])

    def test_no_queries_per_group_or_per_object(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get("/many/")
                self.assertEqual(response.status_code, 200)
            self.assertEqual(sum("SUM(" in q["sql"] for q in captured), 1)
            return len(captured)

        initial = queries()
        for i in range(10):
            Receipt.objects.create(
                supplier=Supplier.objects.create(name=str(i)), amount=i
            )
        self.assertEqual(queries(), initial)

    def test_empty_and_ungrouped_lists_skip_totals(self):
        for url in ("/rows/?code=absent", "/plain/"):
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get(url)
            self.assertNotContains(response, "row-group")
            sql = " ".join(q["sql"] for q in captured)
            self.assertNotIn("SUM(", sql)
            if url == "/plain/":
                self.assertNotIn("COUNT(", sql)
            else:
                self.assertContains(response, "Nothing found")

    def test_csv_contains_only_objects(self):
        response = self.client.post(
            "/rows/export/", {"select_all": "1", "_confirm": "1", "file_format": "0"}
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            len(list(csv.DictReader(StringIO(response.content.decode())))), 4
        )
