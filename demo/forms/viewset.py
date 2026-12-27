from django.contrib import messages
from django.http import HttpResponseRedirect
from django.views import generic
from formtools.wizard.views import SessionWizardView

from material.forms import FormAjaxCompleteMixin
from material.urls import Application, menu_path

from . import forms


class FormView(FormAjaxCompleteMixin, generic.FormView):
    template_name = "forms/form.html"
    title = None
    layout = None

    def form_valid(self, form):
        messages.success(self.request, "The form is correct.")
        return HttpResponseRedirect(self.request.path)


class SignupWizard(SessionWizardView):
    form_list = [("customer", forms.CheckoutForm), ("order", forms.OrderForm)]

    def done(self, form_list, **kwargs):
        messages.success(self.request, "Both steps are done.")
        return HttpResponseRedirect("../")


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
        menu_path(
            "wizard/",
            SignupWizard.as_view(),
            name="wizard",
            title="Wizard",
            icon="steps",
        ),
    ]
