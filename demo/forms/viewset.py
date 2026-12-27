import json

from django.core.files.uploadedfile import UploadedFile
from django.core.serializers.json import DjangoJSONEncoder
from django.forms import PasswordInput
from django.forms.formsets import DELETION_FIELD_NAME, ORDERING_FIELD_NAME
from django.shortcuts import render
from django.views import generic
from formtools.wizard.views import SessionWizardView

from material.forms import FormAjaxCompleteMixin
from material.urls import Application, menu_path

from . import forms


def form_data(form):
    """Collect the cleaned fields, including nested forms and retained rows."""
    data = {
        name: value.name if isinstance(value, UploadedFile) else value
        for name, value in form.cleaned_data.items()
        if name not in (DELETION_FIELD_NAME, ORDERING_FIELD_NAME)
        and not isinstance(form.fields[name].widget, PasswordInput)
    }
    for name, child in getattr(form, "forms", {}).items():
        data[name] = form_data(child)
    for name, formset in getattr(form, "formsets", {}).items():
        rows = formset.ordered_forms if formset.can_order else formset
        data[name] = [
            form_data(row)
            for row in rows
            if row.cleaned_data and not row.cleaned_data.get(DELETION_FIELD_NAME)
        ]
    return data


def form_result(request, title, data):
    result = json.dumps(data, cls=DjangoJSONEncoder, indent=2, ensure_ascii=False)
    return render(request, "forms/result.html", {"title": title, "result": result})


class FormView(FormAjaxCompleteMixin, generic.FormView):
    template_name = "forms/form.html"
    title = None
    layout = None

    def form_valid(self, form):
        return form_result(self.request, self.title, form_data(form))


class SignupWizard(SessionWizardView):
    form_list = [("customer", forms.CheckoutForm), ("order", forms.OrderForm)]

    def done(self, form_list, form_dict, **kwargs):
        data = {step: form_data(form) for step, form in form_dict.items()}
        return form_result(self.request, "Wizard", data)


def form_path(route, form_class, title, icon):
    view = FormView.as_view(form_class=form_class, title=title)
    return menu_path(
        route, view, name=route.strip("/") or "index", title=title, icon=icon
    )


class FormsApp(Application):
    title = "Forms"
    icon = "edit_note"
    app_name = "forms"
    urlpatterns = [
        form_path("", forms.WidgetsForm, "Widgets", "widgets"),
        form_path("checkout/", forms.CheckoutForm, "Layout", "view_quilt"),
        form_path("profile/", forms.ProfileForm, "Sample profile", "account_box"),
        form_path(
            "questionnaire/", forms.QuestionnaireForm, "Questionnaire", "checklist"
        ),
        form_path("order/", forms.OrderForm, "Formset", "list_alt"),
        form_path("signup/", forms.SignupForm, "Sample signup", "person_add"),
        menu_path(
            "wizard/",
            SignupWizard.as_view(),
            name="wizard",
            title="Wizard",
            icon="steps",
        ),
    ]
