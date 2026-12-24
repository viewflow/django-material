from django.db import models
from django.forms.models import inlineformset_factory
from material.forms import ModelForm, InlineFormSetField, FormLayout

from django.test import TestCase


class Test(TestCase):
    def test_formset_field_initials(self):
        class ModelFormsetFieldWithInitialsForm(ModelForm):
            children = InlineFormSetField(
                formset_class=ChildrenFormSet,
                initial=[
                    {"address": "Address 1"},
                    {"address": "Address 2"},
                ],
            )

            class Meta:
                model = TestFormsModel
                fields = ["name"]

        form = ModelFormsetFieldWithInitialsForm()

        html = FormLayout().render(form)
        self.assertIn('value="Address 1"', html)
        self.assertIn('value="Address 2"', html)

    def test_formset_field_form_initials(self):
        form = ModelFormsetFieldForm(
            initial={
                "name": "John",
                "children": [
                    {"address": "Address 1"},
                    {"address": "Address 2"},
                ],
            }
        )
        html = FormLayout().render(form)
        self.assertIn('value="Address 1"', html)
        self.assertIn('value="Address 2"', html)

    def test_create_model_formset_field(self):
        form = ModelFormsetFieldForm(
            data={
                "name": "John",
                "formset-children-0-address": "Address 1",
                "formset-children-TOTAL_FORMS": 1,
                "formset-children-INITIAL_FORMS": 0,
            }
        )

        obj = form.save()
        self.assertEqual(obj.children.all().count(), 1)

        child = obj.children.first()
        self.assertEqual("Address 1", child.address)

    def test_tampered_management_form_fails_validation(self):
        # SECURITY: BaseForm.full_clean() only recorded a formset's errors
        # when `composite._errors` was truthy, but a missing/tampered
        # ManagementForm leaves `_errors == []` (the real error lives in
        # `non_form_errors()` instead) while `is_valid()` is still False.
        # The parent form incorrectly reported valid, so `form.save()`
        # persisted the parent while the invalid formset was silently
        # dropped.
        form = ModelFormsetFieldForm(
            data={
                "name": "John",
                "formset-children-0-address": "Address 1",
                # ManagementForm fields omitted/tampered.
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("children", form.errors)

    def test_update_model_formset_field(self):
        obj = TestFormsModel.objects.create(name="John")
        TestFormChildModel.objects.create(parent=obj, address="Address 1")

        form = ModelFormsetFieldForm(
            data={
                "name": "John",
                "formset-children-0-address": "Address 2",
                "formset-children-TOTAL_FORMS": 1,
                "formset-children-INITIAL_FORMS": 0,
            }
        )

        obj = form.save()
        self.assertEqual(obj.children.all().count(), 1)

        child = obj.children.first()
        self.assertEqual("Address 2", child.address)


class TestFormsModel(models.Model):
    name = models.CharField(max_length=255)


class TestFormChildModel(models.Model):
    address = models.CharField(max_length=255)
    parent = models.ForeignKey(
        TestFormsModel,
        on_delete=models.CASCADE,
        related_name="children",
    )


ChildrenFormSet = inlineformset_factory(
    TestFormsModel,
    TestFormChildModel,
    fields=["address"],
    extra=2,
)


class ModelFormsetFieldForm(ModelForm):
    children = InlineFormSetField(formset_class=ChildrenFormSet)

    class Meta:
        model = TestFormsModel
        fields = ["name"]
