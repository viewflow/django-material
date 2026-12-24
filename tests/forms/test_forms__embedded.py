from django.db import models
from django.test import TestCase
from material import forms as vforms
import jsonstore


class Money(jsonstore.EmbeddedModel):
    amount = jsonstore.IntegerField()
    currency = jsonstore.CharField(max_length=3, default="USD")


class LineItem(jsonstore.EmbeddedModel):
    sku = jsonstore.CharField(max_length=10)
    qty = jsonstore.IntegerField(default=1)


class Invoice(models.Model):
    name = models.CharField(max_length=50)
    data = models.JSONField(default=dict)
    total = jsonstore.EmbeddedField(Money, null=True, blank=True)
    lines = jsonstore.EmbeddedListField(LineItem)


class MoneyForm(vforms.EmbeddedModelForm):
    class Meta:
        model = Money


class LineItemForm(vforms.EmbeddedModelForm):
    class Meta:
        model = LineItem


class InvoiceForm(vforms.ModelForm):
    total = vforms.EmbeddedFormField(MoneyForm)
    lines = vforms.EmbeddedFormSetField(LineItemForm, extra=2, can_delete=True)

    class Meta:
        model = Invoice
        fields = ["name"]


FORMSET_MGMT = {
    "formset-lines-INITIAL_FORMS": "0",
    "formset-lines-MIN_NUM_FORMS": "0",
    "formset-lines-MAX_NUM_FORMS": "1000",
}


class FormClassTest(TestCase):
    def test_builds_fields_from_embedded_model(self):
        form = MoneyForm()

        self.assertEqual(list(form.fields), ["amount", "currency"])

    def test_required_from_blank_and_default(self):
        form = MoneyForm()

        self.assertTrue(form.fields["amount"].required)  # no default, blank=False
        self.assertFalse(form.fields["currency"].required)  # has a default

    def test_meta_fields_limits_fields(self):
        form_class = vforms.embeddedmodelform_factory(Money, fields=["amount"])

        self.assertEqual(list(form_class().fields), ["amount"])

    def test_save_returns_embedded_instance(self):
        form = MoneyForm(data={"amount": "10", "currency": "EUR"})

        self.assertTrue(form.is_valid(), form.errors)
        value = form.save()
        self.assertIsInstance(value, Money)
        self.assertEqual(value.amount, 10)
        self.assertEqual(value.currency, "EUR")

    def test_instance_prefills_initial(self):
        form = MoneyForm(instance=Money(amount=5, currency="GBP"))

        self.assertEqual(form["amount"].value(), 5)
        self.assertEqual(form["currency"].value(), "GBP")


class SingleFieldTest(TestCase):
    def test_create_with_embedded(self):
        data = {
            "name": "A",
            "form-total-amount": "100",
            "form-total-currency": "USD",
            "formset-lines-TOTAL_FORMS": "0",
            **FORMSET_MGMT,
        }
        form = InvoiceForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        invoice = form.save()

        self.assertEqual(invoice.data["total"], {"amount": 100, "currency": "USD"})
        self.assertEqual(Invoice.objects.get(pk=invoice.pk).total.amount, 100)

    def test_unfilled_default_falls_back_on_read(self):
        data = {
            "name": "A",
            "form-total-amount": "100",  # currency left blank
            "formset-lines-TOTAL_FORMS": "0",
            **FORMSET_MGMT,
        }
        form = InvoiceForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        invoice = form.save()

        self.assertEqual(invoice.data["total"], {"amount": 100})  # no currency key
        self.assertEqual(invoice.total.currency, "USD")  # default on read

    def test_edit_updates_embedded(self):
        invoice = Invoice.objects.create(
            name="A", total=Money(amount=10, currency="USD")
        )
        data = {
            "name": "A",
            "form-total-amount": "20",
            "form-total-currency": "GBP",
            "formset-lines-TOTAL_FORMS": "0",
            **FORMSET_MGMT,
        }
        form = InvoiceForm(data=data, instance=invoice)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self.assertEqual(Invoice.objects.get(pk=invoice.pk).total.amount, 20)
        self.assertEqual(Invoice.objects.get(pk=invoice.pk).total.currency, "GBP")

    def test_edit_prefills_from_instance(self):
        invoice = Invoice.objects.create(
            name="A", total=Money(amount=7, currency="EUR")
        )
        form = InvoiceForm(instance=invoice)

        self.assertEqual(form["total"]["amount"].value(), 7)
        self.assertEqual(form["total"]["currency"].value(), "EUR")


class FormSetFieldTest(TestCase):
    def _post(self, **extra):
        data = {
            "name": "Order",
            "form-total-amount": "1",
            "formset-lines-TOTAL_FORMS": "2",
            **FORMSET_MGMT,
        }
        data.update(extra)
        return data

    def test_create_lines(self):
        data = self._post(
            **{
                "formset-lines-0-sku": "AAA",
                "formset-lines-0-qty": "3",
                "formset-lines-1-sku": "BBB",
                "formset-lines-1-qty": "5",
            }
        )
        form = InvoiceForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        invoice = form.save()

        fresh = Invoice.objects.get(pk=invoice.pk)
        self.assertEqual(
            [(i.sku, i.qty) for i in fresh.lines], [("AAA", 3), ("BBB", 5)]
        )

    def test_empty_extra_rows_are_ignored(self):
        data = self._post(
            **{"formset-lines-0-sku": "AAA", "formset-lines-0-qty": "3"}
        )  # row 1 left blank
        form = InvoiceForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        invoice = form.save()

        self.assertEqual([i.sku for i in invoice.lines], ["AAA"])

    def test_formset_prefills_existing_rows(self):
        invoice = Invoice.objects.create(name="A", lines=[LineItem(sku="OLD", qty=2)])
        form = InvoiceForm(instance=invoice)

        # one initial row + two extras
        self.assertEqual(len(form.formsets["lines"].forms), 3)
        self.assertEqual(form.formsets["lines"].forms[0]["sku"].value(), "OLD")
        self.assertEqual(form.formsets["lines"].forms[0]["qty"].value(), 2)

    def test_edit_and_add_row(self):
        invoice = Invoice.objects.create(name="A", lines=[LineItem(sku="OLD", qty=1)])
        data = {
            "name": "A",
            "form-total-amount": "1",
            "formset-lines-TOTAL_FORMS": "2",
            "formset-lines-INITIAL_FORMS": "1",
            "formset-lines-MIN_NUM_FORMS": "0",
            "formset-lines-MAX_NUM_FORMS": "1000",
            "formset-lines-0-sku": "OLD",
            "formset-lines-0-qty": "9",
            "formset-lines-1-sku": "NEW",
            "formset-lines-1-qty": "2",
        }
        form = InvoiceForm(data=data, instance=invoice)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        fresh = Invoice.objects.get(pk=invoice.pk)
        self.assertEqual(
            [(i.sku, i.qty) for i in fresh.lines], [("OLD", 9), ("NEW", 2)]
        )

    def test_delete_row(self):
        invoice = Invoice.objects.create(
            name="A", lines=[LineItem(sku="A", qty=1), LineItem(sku="B", qty=2)]
        )
        data = {
            "name": "A",
            "form-total-amount": "1",
            "formset-lines-TOTAL_FORMS": "2",
            "formset-lines-INITIAL_FORMS": "2",
            "formset-lines-MIN_NUM_FORMS": "0",
            "formset-lines-MAX_NUM_FORMS": "1000",
            "formset-lines-0-sku": "A",
            "formset-lines-0-qty": "1",
            "formset-lines-1-sku": "B",
            "formset-lines-1-qty": "2",
            "formset-lines-1-DELETE": "on",
        }
        form = InvoiceForm(data=data, instance=invoice)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self.assertEqual(
            [i.sku for i in Invoice.objects.get(pk=invoice.pk).lines], ["A"]
        )

    def test_invalid_row_reports_error(self):
        data = self._post(
            **{"formset-lines-0-qty": "notanumber", "formset-lines-0-sku": "AAA"}
        )
        form = InvoiceForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("lines", form.errors)
