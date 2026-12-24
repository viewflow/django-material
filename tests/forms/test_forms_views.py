from django import forms
from django.contrib.auth.models import Group, User
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import path
from django.views.generic import FormView
from formtools.wizard.views import SessionWizardView

from material.forms import (
    AjaxModelSelect,
    DependentModelSelect,
    Form,
    FormAjaxCompleteMixin,
    FormDependentSelectMixin,
    FormField,
    FormSetField,
)
from material.forms.views import get_ajax_suggestions, get_field


class NameForm(forms.Form):
    name = forms.CharField()


class UserForm(forms.Form):
    field = forms.ModelChoiceField(
        queryset=User.objects.all(),
        widget=AjaxModelSelect(lookups=["username__istartswith"]),
    )
    plain_field = forms.ModelChoiceField(queryset=User.objects.all())


class TestForm(Form):
    field = forms.ModelChoiceField(
        queryset=User.objects.all(),
        widget=AjaxModelSelect(lookups=["username__istartswith"]),
    )
    plain_field = forms.ModelChoiceField(queryset=User.objects.all())
    group = forms.ModelChoiceField(queryset=Group.objects.all())
    member = forms.ModelChoiceField(
        queryset=User.objects.all(),
        widget=DependentModelSelect(
            depends_on="group", queryset=lambda group: User.objects.filter(groups=group)
        ),
    )


class ParentForm(Form):
    owner = FormField(TestForm)
    items = FormSetField(forms.formset_factory(TestForm))


class TestGetField(TestCase):
    # The name comes from the client, any text can be there.
    def test_malformed_formset_field_name_returns_none(self):
        self.assertIsNone(get_field("formset-onlyonedash", TestForm()))

    def test_formset_field_name_with_extra_dashes_still_resolves(self):
        self.assertIsNone(get_field("formset-set-0-sub-field", TestForm()))

    def test_malformed_numeric_prefixed_field_name_returns_none(self):
        self.assertIsNone(get_field("3-extra-dash", TestForm()))

    def test_well_formed_field_name_still_resolves(self):
        self.assertIs(get_field("field", TestForm()).__class__, forms.ModelChoiceField)

    def test_field_of_a_form_with_a_prefix(self):
        form = TestForm(prefix="user")
        self.assertIs(get_field("user-field", form), form.fields["field"])

    def test_field_of_nested_forms_and_formsets(self):
        form = ParentForm(prefix="step")

        nested = get_field("step-form-owner-field", form)
        self.assertIs(nested, form.forms["owner"].fields["field"])

        self.assertIsNotNone(get_field("step-formset-items-0-field", form))
        self.assertIsNotNone(get_field("step-formset-items-12-field", form))
        self.assertIsNone(get_field("step-formset-items-0-other", form))


class TestGetAjaxSuggestions(TestCase):
    def test_non_ajax_widget_returns_empty_suggestions(self):
        # get_ajax_suggestions did getattr(field.widget, "lookups") with
        # no default, so a field resolved successfully by get_field() but
        # backed by a plain (non-Ajax) widget crashed with AttributeError
        # instead of gracefully returning no suggestions.
        field = TestForm().fields["plain_field"]
        self.assertEqual(get_ajax_suggestions(field, "x"), [])


@override_settings(ROOT_URLCONF=__name__)
class TestFormAjaxCompleteMixinNonAjaxField(TestCase):
    def test_non_ajax_field_returns_200_with_no_suggestions(self):
        response = self.client.get("/form/?_autocomplete=plain_field&q=x")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"results": []})


@override_settings(ROOT_URLCONF=__name__)
class TestFormAjaxCompleteMixinMalformedField(TestCase):
    def test_malformed_field_name_returns_404_not_500(self):
        response = self.client.get("/form/?_autocomplete=formset-onlyonedash&q=x")
        self.assertEqual(response.status_code, 404)

        response = self.client.get("/form/?_options=formset-onlyonedash&value=1")
        self.assertEqual(response.status_code, 404)


@override_settings(ROOT_URLCONF=__name__)
class TestDependentSelect(TestCase):
    def setUp(self):
        self.group = Group.objects.create(name="Staff")
        self.user = User.objects.create_user("john")
        self.user.groups.add(self.group)
        User.objects.create_user("stranger")

    def test_options_for_the_other_field(self):
        response = self.client.get(f"/form/?_options=member&value={self.group.pk}")

        self.assertEqual(response.status_code, 200)
        self.assertHTMLEqual(
            response.content.decode(),
            f'<material-option value="{self.user.pk}">john</material-option>',
        )

    def test_no_options_without_a_valid_value(self):
        for value in ("", "unknown", "0"):
            with self.subTest(value=value):
                response = self.client.get(f"/form/?_options=member&value={value}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, b"")


@override_settings(ROOT_URLCONF=__name__)
class TestWizard(TestCase):
    def test_suggestions_keep_the_entered_data(self):
        user = User.objects.create_user("john")
        self.client.get("/wizard/")
        step = {"signup_wizard-current_step": "first"}
        self.client.post("/wizard/", {**step, "first-name": "John"})

        response = self.client.get("/wizard/?_autocomplete=second-field&q=jo")
        self.assertEqual(
            response.json(), {"results": [{"value": str(user.pk), "label": "john"}]}
        )

        step = {"signup_wizard-current_step": "second"}
        response = self.client.post(
            "/wizard/", {**step, "second-field": user.pk, "second-plain_field": user.pk}
        )
        self.assertEqual(response.content, b"John john")


class TestFormView(FormAjaxCompleteMixin, FormDependentSelectMixin, FormView):
    form_class = TestForm
    template_name = "tests/components.html"


class SignupWizard(FormAjaxCompleteMixin, SessionWizardView):
    form_list = [("first", NameForm), ("second", UserForm)]

    def done(self, form_list, **kwargs):
        data = self.get_all_cleaned_data()
        return HttpResponse(f"{data['name']} {data['field']}")


urlpatterns = [
    path("form/", TestFormView.as_view()),
    path("wizard/", SignupWizard.as_view()),
]
