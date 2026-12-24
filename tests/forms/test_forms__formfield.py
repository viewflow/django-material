from django import forms
from django.db import models
from django.test import TestCase
from material.forms import (
    FormField,
    ModelFormField,
    ForeignKeyFormField,
    Form,
    ModelForm,
)


class Test(TestCase):
    def test_formfield(self):
        class ChildForm(Form):
            field1 = forms.CharField(max_length=255)

        class TestForm(Form):
            field1 = forms.CharField(max_length=255)
            child = FormField(form_class=ChildForm)

        form = TestForm(data={"field1": "1", "form-child-field1": "2"})
        self.assertTrue(form.is_valid())
        self.assertTrue(form.has_changed())
        self.assertEqual(form.cleaned_data, {"field1": "1"})
        self.assertEqual(form.forms["child"].cleaned_data, {"field1": "2"})

        form = TestForm(
            initial={"field1": "1", "child": {"field1": "2"}},
            data={"field1": "1", "form-child-field1": "2"},
        )
        self.assertTrue(form.is_valid())
        self.assertFalse(form.has_changed())

    def test_modelformfield(self):
        class ParentForm(ModelForm):
            class Meta:
                model = TestModel
                fields = "__all__"

        class TestModelFormFieldForm(ModelForm):
            parent = ModelFormField(ParentForm)

            class Meta:
                model = TestChildModel
                fields = ["address"]

        form = TestModelFormFieldForm(
            data={"address": "test", "form-parent-name": "test"}
        )
        self.assertTrue(form.is_valid(), form.errors)
        obj = form.save(commit=False)
        obj.parent = form.forms["parent"].instance
        obj.parent.save()
        obj.save()
        self.assertIsNotNone(obj.parent.pk)
        self.assertEqual(obj.parent.name, "test")

        form = TestModelFormFieldForm(
            data={
                "address": "test",
            }
        )
        self.assertFalse(form.is_valid(), form.cleaned_data)

    def test_foreignkey_formfield(self):
        class ParentForm(ModelForm):
            class Meta:
                model = TestModel
                fields = "__all__"

        class TestForeignKeyFieldForm(ModelForm):
            parent = ForeignKeyFormField(ParentForm, field_name="parent")

            class Meta:
                model = TestChildModel
                fields = ["address"]

        form = TestForeignKeyFieldForm(
            data={"address": "test", "form-parent-name": "test"}
        )
        self.assertTrue(form.is_valid(), form.errors)
        obj = form.save()
        self.assertIsNotNone(obj.parent.pk)
        self.assertEqual(obj.parent.name, "test")


class TestModel(models.Model):
    name = models.CharField(max_length=255)


class TestChildModel(models.Model):
    address = models.CharField(max_length=255)
    parent = models.ForeignKey(TestModel, on_delete=models.CASCADE)


class TestOneToOneModel(models.Model):
    address = models.CharField(max_length=255)
    parent = models.OneToOneField(TestModel, on_delete=models.CASCADE)
