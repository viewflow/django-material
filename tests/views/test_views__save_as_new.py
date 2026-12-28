from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import models
from django.forms import BaseInlineFormSet
from django.test import TestCase, override_settings
from django.urls import path

from material.forms import FormSetPermissionsMixin, InlineFormSetField, ModelForm
from material.urls import ModelViewset, Site, route


class SalesOrder(models.Model):
    number = models.CharField(max_length=30, unique=True)
    reviewers = models.ManyToManyField(User)
    status = models.CharField(max_length=30, default="draft")
    invoice = models.FileField(blank=True)


class OrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE)
    product = models.CharField(max_length=30, default="Desk")


class OrderComment(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE)
    text = models.CharField(max_length=60)


class Lines(FormSetPermissionsMixin, BaseInlineFormSet):
    pass


class NewOrderForm(ModelForm):
    lines = InlineFormSetField(model=OrderLine, fields=["product"], formset=Lines)

    class Meta:
        model = SalesOrder
        fields = ["number", "reviewers"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reviewers"].queryset = User.objects.filter(is_active=True)


class EditOrderForm(NewOrderForm):
    comments = InlineFormSetField(model=OrderComment, fields=["text"])

    class Meta(NewOrderForm.Meta):
        fields = "__all__"


class Orders(ModelViewset):
    model = SalesOrder
    form_save_actions = ("save_as_new",)
    create_form_class = NewOrderForm
    update_form_class = EditOrderForm


class Store(Site):
    orders_path = route("shops/<int:shop>/", Orders(app_name="orders"))


urlpatterns = [path("", Store().urls)]


@override_settings(ROOT_URLCONF=__name__)
class SaveAsNewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("editor")
        self.client.force_login(self.user)
        self.order = SalesOrder.objects.create(
            number="A", status="sent", invoice="A.pdf"
        )
        self.old = User.objects.create_user("old", is_active=False)
        self.order.reviewers.add(self.old)
        self.first = self.order.orderline_set.create(product="Desk")
        self.second = self.order.orderline_set.create(product="Lamp")
        self.comment = self.order.ordercomment_set.create(text="Paid")
        self.url = f"/shops/7/{self.order.pk}/change/"
        self.data = {
            "_saveasnew": "1",
            "number": "B",
            "status": "sent",
            "reviewers": [self.user.pk],
            "formset-lines-INITIAL_FORMS": 2,
            "formset-lines-TOTAL_FORMS": 2,
            "formset-lines-0-id": self.first.pk,
            "formset-lines-0-order": self.order.pk,
            "formset-lines-0-product": "Desk",
            "formset-lines-1-id": self.second.pk,
            "formset-lines-1-order": self.order.pk,
            "formset-lines-1-product": "Chair",
            "formset-comments-INITIAL_FORMS": 1,
            "formset-comments-TOTAL_FORMS": 1,
            "formset-comments-0-id": self.comment.pk,
            "formset-comments-0-text": "Edited",
        }

    def assert_original_intact(self):
        self.order.refresh_from_db()
        self.assertEqual(self.order.number, "A")
        self.assertEqual(list(self.order.reviewers.all()), [self.old])
        self.assertEqual(
            list(self.order.orderline_set.order_by("pk").values_list("pk", "product")),
            [(self.first.pk, "Desk"), (self.second.pk, "Lamp")],
        )
        self.assertEqual(self.order.ordercomment_set.get().text, "Paid")

    def test_create_form_selects_relations_and_applies_defaults(self):
        self.assertContains(self.client.get(self.url), 'data-submit-name="_saveasnew"')
        self.assertNotContains(
            self.client.get("/shops/7/add/"), "<material-split-button"
        )
        response = self.client.post(self.url, self.data)
        self.assertRedirects(response, "/shops/7/")
        copy = SalesOrder.objects.get(number="B")
        self.assertEqual(copy.status, "draft")
        self.assertFalse(copy.invoice)
        self.assertEqual(list(copy.reviewers.all()), [self.user])
        self.assertFalse(copy.ordercomment_set.exists())
        self.assertCountEqual(
            copy.orderline_set.values_list("product", flat=True), ["Desk", "Chair"]
        )
        self.assert_original_intact()

    def test_only_extras_can_be_skipped_when_all_values_match_defaults(self):
        response = self.client.post(
            self.url,
            {
                **self.data,
                "formset-lines-TOTAL_FORMS": 3,
                "formset-lines-1-product": "Desk",
                "formset-lines-2-product": "Desk",
            },
        )
        self.assertRedirects(response, "/shops/7/")
        copy = SalesOrder.objects.get(number="B")
        self.assertEqual(copy.orderline_set.filter(product="Desk").count(), 2)
        self.assert_original_intact()

    def test_invalid_copy_keeps_create_form_and_writes_nothing(self):
        response = self.client.post(
            self.url,
            {
                **self.data,
                "number": "A",
                "reviewers": [self.old.pk],
                "formset-lines-1-product": "X" * 31,
            },
        )
        self.assertContains(response, 'type="hidden" name="_saveasnew"')
        form = response.context["form"]
        self.assertIs(type(form), NewOrderForm)
        self.assertIn("number", form.errors)
        self.assertIn("reviewers", form.errors)
        self.assertIn("product", form.formsets["lines"][1].errors)
        self.assertEqual(SalesOrder.objects.count(), 1)
        self.assertEqual(OrderLine.objects.count(), 2)
        self.assert_original_intact()

    def test_disabled_or_denied_copy_never_falls_back_to_update(self):
        for setting, value in [
            ("form_save_actions", ()),
            ("has_add_permission", lambda self, user: False),
            ("has_view_permission", lambda self, user, obj=None: obj is None),
        ]:
            with self.subTest(setting=setting), patch.object(Orders, setting, value):
                self.assertNotContains(
                    self.client.get(self.url), "<material-split-button"
                )
                self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assertEqual(SalesOrder.objects.count(), 1)
        self.assert_original_intact()

    def test_child_creation_permission_still_applies(self):
        with patch.object(Lines, "has_add_permission", return_value=False):
            response = self.client.post(self.url, self.data)
        self.assertTrue(response.context["form"].formsets["lines"].non_form_errors())
        self.assertEqual(SalesOrder.objects.count(), 1)
        self.assert_original_intact()

    def test_failure_after_child_writes_rolls_back_the_entire_copy(self):
        def fail_after_save(lines, **kwargs):
            BaseInlineFormSet.save(lines, **kwargs)
            raise RuntimeError("Line failure")

        with patch.object(Lines, "save", fail_after_save):
            with self.assertRaisesMessage(RuntimeError, "Line failure"):
                self.client.post(self.url, self.data)
        self.assertEqual(SalesOrder.objects.count(), 1)
        self.assertEqual(OrderLine.objects.count(), 2)
        self.assertEqual(SalesOrder.reviewers.through.objects.count(), 1)
        self.assert_original_intact()
