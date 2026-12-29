from unittest.mock import patch

import html5lib
from django import forms
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models
from django.test import TestCase, override_settings
from django.urls import path

from material.contrib.history import AdminHistoryMixin
from material.urls import ModelViewset
from material.views import Column, ListModelView, NoCountPaginator


class Stock(models.Model):
    code = models.CharField(max_length=24, primary_key=True)
    quantity = models.PositiveIntegerField()
    available = models.BooleanField(default=True)
    locked = models.BooleanField(default=False)

    def __str__(self):
        return self.code

    def clean(self):
        if self.available and self.quantity == 0:
            raise ValidationError("No stock available")


class Inventory(AdminHistoryMixin, ModelViewset):
    model = Stock
    list_columns = ("code", "quantity", "available")
    list_editable = ("quantity", "available")
    list_ordering_fields = ("code",)
    list_paginate_by = 3
    list_filter_fields = ("available",)
    list_search_fields = ("code",)

    def get_queryset(self, request):
        return Stock.objects.exclude(code="Hidden")

    def has_view_permission(self, user, obj=None):
        return True

    def has_change_permission(self, user, obj=None):
        return user.is_staff and (obj is None or not obj.locked)


class StockForm(forms.ModelForm):
    version = forms.CharField(widget=forms.HiddenInput, initial="current")

    def clean_version(self):
        if self.cleaned_data["version"] != "current":
            raise ValidationError("Stock has changed. Reload this page.")
        return self.cleaned_data["version"]


class VersionedList(ListModelView):
    def get_formset_class(self):
        return super().get_formset_class(form=StockForm)


urlpatterns = [
    path("stock/", Inventory(app_name="stock").urls),
    path(
        "columns/",
        Inventory(
            app_name="columns",
            list_columns=(
                "code",
                Column("quantity", editable=True, description="In stock"),
                Column("available", editable=False),
                Column(
                    "summary", field="quantity", template_name="tests/quantity.html"
                ),
            ),
            list_editable=("available",),
        ).urls,
    ),
    path(
        "versioned/",
        Inventory(app_name="versioned", list_view_class=VersionedList).urls,
    ),
    path(
        "quick/",
        Inventory(
            app_name="quick", list_view_kwargs={"paginator_class": NoCountPaginator}
        ).urls,
    ),
    path("plain/", Inventory(app_name="plain", list_editable=()).urls),
]


@override_settings(ROOT_URLCONF=__name__)
class ListEditTests(TestCase):
    def setUp(self):
        self.editor = User.objects.create_user("editor", is_staff=True)
        self.client.force_login(self.editor)
        for code in ("A/1", "B", "C", "D", "Hidden"):
            Stock.objects.create(code=code, quantity=5, locked=code == "B")

    def test_explicit_columns_can_display_and_edit_the_same_field(self):
        page = self.client.get("/columns/")
        self.assertContains(page, 'aria-label="In stock — A/1"')
        self.assertNotContains(page, 'name="form-0-available"')
        self.assertContains(page, '<span data-column="summary">A/1 × 5</span>')
        data = self.data(**{"form-0-quantity": "7"})
        data.pop("form-0-available")
        self.assertEqual(self.client.post("/columns/", data).status_code, 302)
        saved = Stock.objects.get(pk="A/1")
        self.assertEqual(saved.quantity, 7)
        self.assertTrue(saved.available)

    def data(self, **changes):
        return {
            "form-INITIAL_FORMS": "2",
            "form-TOTAL_FORMS": "2",
            "form-0-code": "A/1",
            "form-0-quantity": "5",
            "form-0-available": "on",
            "form-1-code": "C",
            "form-1-quantity": "5",
            "form-1-available": "on",
            **changes,
        }

    def test_editable_subset_saves_and_logs_only_changed_rows(self):
        page = self.client.get("/stock/")
        self.assertContains(page, 'aria-label="Quantity — A/1"')
        self.assertNotContains(page, 'aria-label="Quantity — B"')
        self.assertContains(page, 'name="form-1-code" value="C"')
        self.assertNotContains(page, 'name="form-2-code"')
        # An untouched row may predate the current model validation.
        Stock.objects.filter(pk="C").update(quantity=0)
        data = self.data(
            **{"form-0-quantity": "12", "form-1-quantity": "0", "form-0-locked": "on"}
        )
        del data["form-0-available"]
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/stock/", data)
        self.assertRedirects(response, "/stock/")
        item = Stock.objects.get(pk="A/1")
        self.assertEqual(
            (item.quantity, item.available, item.locked), (12, False, False)
        )
        log = LogEntry.objects.get()
        self.assertEqual(log.object_id, "A/1")
        self.assertIn("quantity", log.change_message)
        self.assertNotIn("code", log.change_message)
        self.assertEqual(
            [str(m) for m in get_messages(response.wsgi_request)], ["Changes saved."]
        )

    def test_invalid_row_keeps_other_edits_without_writing(self):
        for bad, message in (
            ("-2", "greater than or equal"),
            ("0", "No stock available"),
        ):
            with self.subTest(bad=bad):
                page = self.client.post(
                    "/stock/",
                    self.data(**{"form-0-quantity": "13", "form-1-quantity": bad}),
                )
                self.assertContains(page, message)
                self.assertContains(page, 'name="form-0-quantity" value="13"')
                self.assertEqual(Stock.objects.get(pk="A/1").quantity, 5)
                self.assertFalse(LogEntry.objects.exists())

    def test_hidden_field_error_is_shown_once_in_its_own_row(self):
        data = self.data(
            **{
                "form-0-version": "current",
                "form-1-version": "old",
                "form-1-quantity": "12",
            }
        )
        page = self.client.post("/versioned/", data)
        message = "Stock has changed. Reload this page."
        self.assertContains(page, message, count=1)
        self.assertContains(page, 'name="form-1-version"', count=1)
        root = html5lib.parse(page.content, namespaceHTMLElements=False)
        cell = root.find(".//td/input[@name='form-1-quantity']/..")
        alert = cell.find(".//*[@role='alert']")
        self.assertEqual(alert.get("tabindex"), "-1")
        self.assertIn(message, "".join(alert.itertext()))
        self.assertFalse(Stock.objects.exclude(quantity=5).exists())

    def test_invalid_form_keeps_original_checkbox_and_number_values(self):
        data = self.data(**{"form-1-quantity": "-2"})
        del data["form-0-available"]
        page = self.client.post("/stock/", data)
        forms = page.context["list_formset"]
        self.assertEqual(
            forms[0].fields["available"].widget.attrs["data-original"], "true"
        )
        self.assertNotIn("data-original", forms[0].fields["quantity"].widget.attrs)
        self.assertEqual(
            forms[1].fields["quantity"].widget.attrs["data-original"], '"5"'
        )

    def test_tampered_page_and_lost_permissions_cannot_change_any_rows(self):
        for change in (
            {"form-1-code": "B"},
            {"form-1-code": "D"},
            {"form-1-code": "Hidden"},
            {"form-1-code": "A/1"},
            {"form-1-code": ["B", "C"]},
            {"form-TOTAL_FORMS": "3"},
            {"form-INITIAL_FORMS": "1"},
            {"form-TOTAL_FORMS": "oops"},
        ):
            with self.subTest(change=change):
                data = self.data(**{"form-0-quantity": "13", **change})
                self.assertEqual(self.client.post("/stock/", data).status_code, 403)
        Stock.objects.filter(pk="C").update(locked=True)
        self.assertEqual(
            self.client.post(
                "/stock/", self.data(**{"form-0-quantity": "13"})
            ).status_code,
            403,
        )
        self.assertFalse(Stock.objects.exclude(quantity=5).exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_read_only_and_unconfigured_lists(self):
        self.assertNotContains(self.client.get("/plain/"), "cell-edit")
        self.assertEqual(self.client.post("/plain/", self.data()).status_code, 405)
        self.client.force_login(User.objects.create_user("reader"))
        self.assertNotContains(self.client.get("/stock/"), "cell-edit")
        self.assertEqual(self.client.post("/stock/", self.data()).status_code, 403)

    def test_page_filter_order_and_search_are_reapplied_on_post(self):
        for prefix in ("stock", "quick"):
            with self.subTest(prefix=prefix):
                url = f"/{prefix}/?_orderby=-code&available=true&page=2"
                page = self.client.get(url)
                self.assertContains(page, 'name="form-0-code" value="A/1"')
                data = {
                    "form-INITIAL_FORMS": "1",
                    "form-TOTAL_FORMS": "1",
                    "form-0-code": "A/1",
                    "form-0-quantity": "10",
                    "form-0-available": "on",
                }
                self.assertRedirects(self.client.post(url, data), url)
                self.assertEqual(Stock.objects.get(pk="A/1").quantity, 10)
                for bad in ("?_search=C", "?available=false", "?page=1"):
                    self.assertEqual(
                        self.client.post(f"/{prefix}/" + bad, data).status_code, 403
                    )
                Stock.objects.filter(pk="A/1").update(quantity=5)

    def test_later_failure_rolls_back_writes_and_history(self):
        save = Stock.save

        def fail_on_second(obj, *args, **kwargs):
            if obj.pk == "C":
                raise IntegrityError("second row")
            return save(obj, *args, **kwargs)

        with patch.object(Stock, "save", fail_on_second):
            with self.assertRaisesMessage(IntegrityError, "second row"):
                self.client.post(
                    "/stock/",
                    self.data(**{"form-0-quantity": "13", "form-1-quantity": "14"}),
                )
        self.assertFalse(Stock.objects.exclude(quantity=5).exists())
        self.assertFalse(LogEntry.objects.exists())
