from django import forms
from django.contrib.auth.models import User
from django.contrib.contenttypes.forms import (
    BaseGenericInlineFormSet,
    generic_inlineformset_factory,
)
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.test import RequestFactory, TestCase

from material.forms import (
    FormLayout,
    FormSet,
    FormSetPermissionsMixin,
    InlineFormSetField,
    Layout,
    ModelForm,
    TabularFormSet,
)
from .test_forms__formsetfield import TestFormsModel, TestFormChildModel


class AddressFormSet(FormSetPermissionsMixin, forms.BaseInlineFormSet):
    def has_add_permission(self):
        return not self.request.user.is_staff and self.instance.name == "Open"

    def has_change_permission(self, address):
        return self.request.user.is_staff and address.address != "Locked"

    def has_delete_permission(self, address):
        return self.request.user.is_staff and address.address == "Locked"

    def get_edit_url(self, address):
        return f"/addresses/{address.pk}/"


class ParentForm(ModelForm):
    children = InlineFormSetField(
        model=TestFormChildModel,
        fields=["address"],
        formset=AddressFormSet,
        extra=0,
        min_num=1,
        max_num=3,
        validate_min=True,
        validate_max=True,
        can_order=True,
        kwargs=lambda form: {
            "request": form.request,
            "queryset": TestFormChildModel.objects.exclude(address="Internal"),
        },
    )

    def __init__(self, *args, request, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

    class Meta:
        model = TestFormsModel
        fields = ["name"]


class GenericNote(models.Model):
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    body = models.CharField(max_length=80)


class FormSetPermissionTests(TestCase):
    def setUp(self):
        self.parent = TestFormsModel.objects.create(name="Open")
        self.locked = self.parent.children.create(address="Locked")
        self.editable = self.parent.children.create(address="Editable")
        self.private = self.parent.children.create(address="Internal")
        self.staff = RequestFactory().get("/")
        self.staff.user = User.objects.create_user("staff", is_staff=True)
        self.buyer = RequestFactory().get("/")
        self.buyer.user = User.objects.create_user("buyer")
        self.data = {
            "name": "Changed",
            "formset-children-TOTAL_FORMS": 2,
            "formset-children-INITIAL_FORMS": 2,
            "formset-children-0-id": self.locked.pk,
            "formset-children-1-id": self.editable.pk,
        }

    def test_controls_match_the_user_and_row_in_all_layouts(self):
        for layout in (
            FormLayout(),
            Layout(FormSet("children")),
            Layout(TabularFormSet("children")),
        ):
            with self.subTest(layout=layout):
                form = ParentForm(instance=self.parent, request=self.staff)
                root = layout.render_form(form)
                self.assertNotIn("Internal", layout.render(form))
                self.assertIsNone(root.find(".//material-button[@icon='add']"))
                self.assertIsNone(root.find(".//template"))
                self.assertIsNone(root.find(".//*[@data-order]"))
                rows = root.findall(".//*[@class='mf-formset-row']")
                self.assertEqual(len(rows), 2)
                self.assertIn("disabled", rows[0].find(".//material-textfield").attrib)
                self.assertNotIn(
                    "disabled", rows[1].find(".//material-textfield").attrib
                )
                self.assertIsNotNone(rows[0].find(".//*[@data-remove]"))
                self.assertIsNone(rows[1].find(".//*[@data-remove]"))
                self.assertIsNone(rows[0].find(".//*[@href]"))
                self.assertEqual(
                    rows[1].find(".//*[@href]").get("href"),
                    f"/addresses/{self.editable.pk}/",
                )

                form = ParentForm(instance=self.parent, request=self.buyer)
                root = layout.render_form(form)
                self.assertIsNotNone(root.find(".//material-button[@icon='add']"))
                self.assertIsNotNone(root.find(".//template//*[@data-remove]"))
                self.assertIsNone(root.find(".//*[@href]"))
                self.assertEqual(len(root.findall(".//*[@data-remove]")), 1)

    def test_staff_can_edit_one_row_without_resaving_the_locked_row(self):
        data = {**self.data, "formset-children-1-address": "New address"}
        form = ParentForm(data, instance=self.parent, request=self.staff)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        rows = form.formsets["children"]
        self.assertEqual(rows.changed_objects, [(self.editable, ["address"])])
        self.assertCountEqual(
            self.parent.children.values_list("address", flat=True),
            ["Locked", "New address", "Internal"],
        )

    def test_add_only_user_keeps_existing_rows_and_cannot_add_on_closed_parent(self):
        data = {
            **self.data,
            "formset-children-TOTAL_FORMS": 3,
            "formset-children-2-address": "New",
        }
        form = ParentForm(data, instance=self.parent, request=self.buyer)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertTrue(self.parent.children.filter(address="New").exists())
        self.assertEqual(form.formsets["children"].changed_objects, [])
        form = ParentForm(instance=self.parent, request=self.buyer)
        self.assertFalse(form.formsets["children"].can_add)

    def test_invalid_operation_blocks_the_whole_save(self):
        for forged in (
            {"0-address": "Changed"},
            {"1-DELETE": "on"},
            {"TOTAL_FORMS": 3, "2-address": "Unexpected"},
            {"0-id": self.private.pk},
            {"0-id": self.editable.pk},
            {"INITIAL_FORMS": 1},
            {"INITIAL_FORMS": 0, "TOTAL_FORMS": 0},
        ):
            with self.subTest(forged=forged):
                data = {**self.data, "formset-children-1-address": "Permitted"}
                data.update(
                    {f"formset-children-{key}": value for key, value in forged.items()}
                )
                self.parent.refresh_from_db()
                form = ParentForm(data, instance=self.parent, request=self.staff)
                self.assertFalse(form.is_valid())
                with self.assertRaises(ValueError):
                    form.save()
                self.parent.refresh_from_db()
                self.assertEqual(self.parent.name, "Open")
                self.assertCountEqual(
                    self.parent.children.values_list("address", flat=True),
                    ["Locked", "Editable", "Internal"],
                )

    def test_untouched_read_only_row_does_not_need_to_pass_new_validation(self):
        self.locked.address = ""
        self.locked.save()
        form = ParentForm(self.data, instance=self.parent, request=self.buyer)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(form.formsets["children"].changed_objects, [])

    def test_add_permission_cannot_override_limits_or_supply_an_existing_id(self):
        data = {
            **self.data,
            "formset-children-TOTAL_FORMS": 3,
            "formset-children-2-address": "Extra",
            "formset-children-2-id": self.private.pk,
        }
        form = ParentForm(data, instance=self.parent, request=self.buyer)
        self.assertFalse(form.is_valid())
        self.assertIn("You do not have permission", FormLayout().render(form))
        self.parent.refresh_from_db()
        data.update(
            {
                "formset-children-TOTAL_FORMS": 4,
                "formset-children-2-id": "",
                "formset-children-3-address": "Too many",
            }
        )
        form = ParentForm(data, instance=self.parent, request=self.buyer)
        self.assertFalse(form.is_valid())
        self.assertIn("Please submit at most 3 forms.", FormLayout().render(form))

    def test_generic_inline_with_zero_additions_can_delete_an_existing_row(self):
        class Notes(FormSetPermissionsMixin, BaseGenericInlineFormSet):
            def has_change_permission(self, obj):
                return False

            def has_delete_permission(self, obj):
                return self.request.user.is_staff

        class NotesForm(ParentForm):
            children = InlineFormSetField(
                formset_class=generic_inlineformset_factory(
                    GenericNote,
                    formset=Notes,
                    fields=["body"],
                    max_num=0,
                    validate_max=True,
                ),
                kwargs=lambda form: {"request": form.request},
            )

        note = GenericNote.objects.create(
            content_type=ContentType.objects.get_for_model(self.parent),
            object_id=self.parent.pk,
            body="Keep",
        )
        data = {
            **self.data,
            "formset-children-INITIAL_FORMS": 1,
            "formset-children-TOTAL_FORMS": 1,
            "formset-children-0-id": note.pk,
        }
        form = NotesForm(instance=self.parent, request=self.staff)
        self.assertIsNone(FormLayout().render_form(form).find(".//template"))
        self.assertEqual(len(form.formsets["children"]), 1)
        self.assertTrue(
            NotesForm(data, instance=self.parent, request=self.staff).is_valid()
        )
        data["formset-children-0-DELETE"] = "on"
        self.assertFalse(
            NotesForm(data, instance=self.parent, request=self.buyer).is_valid()
        )
        form = NotesForm(data, instance=self.parent, request=self.staff)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertFalse(GenericNote.objects.exists())
