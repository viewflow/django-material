import json

from django.apps import apps
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import UploadedFile
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Model
from django.forms import CheckboxInput, PasswordInput
from django.forms.formsets import DELETION_FIELD_NAME, ORDERING_FIELD_NAME
from django.http import Http404
from django.shortcuts import render
from django.urls import path
from django.utils import formats, timezone
from django.utils.functional import cached_property
from django.views import generic
from django_filters import BooleanFilter, DateTimeFromToRangeFilter, FilterSet
from formtools.wizard.views import SessionWizardView

from demo.crud.atlas.models import City
from material.contrib.fsm import FlowViewsMixin
from material.contrib.history import AdminHistoryMixin
from material.forms import FormAjaxCompleteMixin, FormDependentSelectMixin
from material.urls import Application, ModelViewset, menu_path
from material.utils import Icon
from material.views import Action, BaseBulkActionView, BaseObjectActionView, display

from . import forms
from .models import Agenda
from .review import AgendaReview, ReviewAgenda


def form_data(form):
    """Collect cleaned fields and show rows marked for deletion separately."""
    data = {}
    for name, value in form.cleaned_data.items():
        field = form.fields[name]
        if name in (DELETION_FIELD_NAME, ORDERING_FIELD_NAME) or field.widget.is_hidden:
            continue
        if isinstance(field.widget, PasswordInput):
            continue
        if isinstance(value, UploadedFile):
            value = value.name
        elif isinstance(value, Model):
            value = field.label_from_instance(value)
        data[name] = value
    for name, child in getattr(form, "forms", {}).items():
        data[name] = form_data(child)
    for name, formset in getattr(form, "formsets", {}).items():
        rows = formset.ordered_forms if formset.can_order else formset
        data[name] = [
            form_data(row)
            for row in rows
            if row.cleaned_data and not row.cleaned_data.get(DELETION_FIELD_NAME)
        ]
        if deleted := formset.deleted_forms:
            data[f"deleted_{name}"] = [form_data(row) for row in deleted]
    return data


def form_result(request, title, data):
    result = json.dumps(data, cls=DjangoJSONEncoder, indent=2, ensure_ascii=False)
    return render(request, "forms/result.html", {"title": title, "result": result})


class FormView(FormAjaxCompleteMixin, FormDependentSelectMixin, generic.FormView):
    template_name = "forms/form.html"
    title = None
    layout = None

    def form_valid(self, form):
        return form_result(self.request, self.title, form_data(form))


class TabularOrderView(FormView):
    form_class = forms.TabularOrderForm
    title = "Order table"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "request": self.request}


class MapView(FormView):
    template_name = "forms/map.html"
    title = "Great Lakes"

    def get_form(self, form_class=None):
        from .maps import LAYERS, MapForm

        self.layers = LAYERS
        self.layer = self.request.GET.get("layer", "lakes")
        if self.layer not in self.layers:
            raise Http404
        return MapForm(self.layer, **self.get_form_kwargs())

    def form_valid(self, form):
        return form_result(self.request, self.title, form.feature())


class SignupView(FormView):
    form_class = forms.SignupForm
    title = "Sample signup"

    def get_initial(self):
        # Seed new addresses only on the first visit. Unchanged extra rows on
        # a bound model formset would otherwise be omitted from the result.
        if self.request.method != "GET" or self.request.GET:
            return {}
        addresses = []
        for country, name, street, state, code in [
            ("US", "Chicago", "17 W Lake St", "Illinois", "60601"),
            ("CA", "Toronto", "250 Front St W", "Ontario", "M5V 3G5"),
        ]:
            city = City.objects.filter(country__code=country, name=name).first()
            if city:
                addresses.append(
                    dict(
                        country=city.country_id,
                        city=city.pk,
                        street=street,
                        state=state,
                        zip_code=code,
                    )
                )
        return {"addresses": addresses}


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


class RescheduleMeeting(BaseObjectActionView):
    title = "Reschedule meeting"
    form_class = forms.RescheduleForm
    summary_fields = ("starts_at",)

    def has_action_permission(self, request, obj):
        return self.viewset.can_reschedule(request.user, obj)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "meetings": [self.object]}

    def form_valid(self, form):
        form.save()
        self.viewset.log_action(self.request, [self.object], fields=["starts_at"])
        return super().form_valid(form)

    def message_user(self):
        start = timezone.localtime(self.object.starts_at)
        when = formats.date_format(start, "DATETIME_FORMAT")
        super().message_user(f"Meeting rescheduled for {when}")


class RescheduleMeetings(BaseBulkActionView):
    """Confirm the same move for checked meetings or all filtered results."""

    title = "Reschedule meetings"
    template_name = "forms/reschedule.html"
    problem = None

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        if not self.viewset.can_reschedule(request.user):
            raise PermissionDenied
        return super().post(request, *args, **kwargs)

    def get_queryset(self):
        # Never interpret an empty or malformed selection as all meetings.
        if not self.form.is_valid():
            raise PermissionDenied
        selected = self.form.cleaned_data["pk"]
        all_results = self.request.POST.get("select_all", "")
        if all_results not in ("", "1") or bool(selected) == bool(all_results):
            raise PermissionDenied

        meetings = (
            super().get_queryset().prefetch_related(None).order_by("starts_at", "pk")
        )
        if "_confirm" in self.request.POST:
            meetings = meetings.select_for_update()
        if selected and len(meetings) != len(selected):
            raise PermissionDenied
        for meeting in meetings:
            if not self.viewset.can_reschedule(self.request.user, meeting):
                raise PermissionDenied
        if not meetings:
            self.problem = "No meetings match the current filters."
        elif len(meetings) > 1 and any(m.starts_at is None for m in meetings):
            self.problem = (
                "Set a start time for each meeting before moving them together."
            )
        return meetings

    @cached_property
    def schedule(self):
        # The first POST contains only the selection. Ask for the time separately.
        data = self.request.POST if "_confirm" in self.request.POST else None
        return forms.RescheduleForm(data, meetings=self.object_list)

    def form_valid(self, form):
        if self.problem or not self.schedule.is_valid():
            return self.form_invalid(form)
        self.schedule.save()
        self.viewset.log_action(self.request, self.object_list, fields=["starts_at"])
        count = len(self.object_list)
        messages.success(
            self.request, f"Rescheduled {count} meeting{'s' if count != 1 else ''}."
        )
        return super().form_valid(form)


def upcoming_meetings(queryset):
    return queryset.filter(starts_at__gte=timezone.now())


class AgendaFilterSet(FilterSet):
    upcoming = BooleanFilter(
        label="Upcoming meetings",
        widget=CheckboxInput,
        initial=False,
        method="filter_upcoming",
    )
    starts_at = DateTimeFromToRangeFilter(label="Meeting start")

    def filter_upcoming(self, queryset, name, value):
        return upcoming_meetings(queryset) if value else queryset


class AgendaViewset(FlowViewsMixin, AdminHistoryMixin, ModelViewset):
    icon = "event_note"
    model = Agenda
    form_class = forms.AgendaForm
    form_save_actions = ("continue", "add_another", "save_as_new")
    save_on_top = True
    queryset = Agenda.objects.prefetch_related("topics")
    list_columns = ("meeting", "starts_at", "first_topic", "total_minutes", "status")
    list_filterset_class = AgendaFilterSet
    flow_state = AgendaReview.stage
    transition_view_class = ReviewAgenda

    def get_transition_fields(self, request, obj, slug):
        return ("review_note",) if slug == "reject" else ()

    def menu_count(self, request):
        return upcoming_meetings(self.queryset).count()

    @property
    def bulk_reschedule_path(self):
        kwargs = self.filter_kwargs(RescheduleMeetings, **self.get_list_view_kwargs())
        return path(
            "action/reschedule/",
            RescheduleMeetings.as_view(**kwargs),
            name="bulk_reschedule",
        )

    @property
    def reschedule_path(self):
        view = RescheduleMeeting.as_view(**self.filter_kwargs(RescheduleMeeting))
        return path("<material_pk:pk>/reschedule/", view, name="reschedule")

    def can_reschedule(self, user, obj=None):
        return self.has_view_permission(user, obj) and self.has_change_permission(
            user, obj
        )

    def get_list_bulk_actions(self, request, *actions):
        if self.can_reschedule(request.user):
            action = Action(
                "Reschedule", viewname="bulk_reschedule", icon=Icon("event_repeat")
            )
            actions = (action, *actions)
        return super().get_list_bulk_actions(request, *actions)

    def get_update_page_actions(self, request, obj, *actions):
        if self.can_reschedule(request.user, obj):
            kwargs = self.get_route_kwargs(request.resolver_match, pk=obj.pk)
            action = Action(
                RescheduleMeeting.title,
                url=self.reverse("reschedule", kwargs=kwargs),
                icon=Icon("event_repeat"),
            )
            actions = (action, *actions)
        return super().get_update_page_actions(request, obj, *actions)

    def first_topic(self, agenda):
        return agenda.topics.first()

    @display(column_type="numeric")
    def total_minutes(self, agenda):
        return sum(topic.minutes for topic in agenda.topics.all())

    def has_view_permission(self, user, obj=None):
        return super().has_view_permission(user, obj) and (
            user.has_perm("forms.view_topic") or user.has_perm("forms.change_topic")
        )

    def has_add_permission(self, user):
        return super().has_add_permission(user) and user.has_perm("forms.add_topic")

    def has_change_permission(self, user, obj=None):
        # The editor exposes every topic and all three operations together.
        return super().has_change_permission(user, obj) and user.has_perms(
            ["forms.add_topic", "forms.change_topic", "forms.delete_topic"]
        )


class FormsApp(Application):
    title = "Forms"
    icon = "edit_note"
    app_name = "forms"
    viewsets = [AgendaViewset()]
    urlpatterns = [
        form_path("", forms.WidgetsForm, "Widgets", "widgets"),
        form_path("checkout/", forms.CheckoutForm, "Layout", "view_quilt"),
        form_path("profile/", forms.ProfileForm, "Sample profile", "account_box"),
        form_path(
            "questionnaire/", forms.QuestionnaireForm, "Questionnaire", "checklist"
        ),
        form_path("order/", forms.OrderForm, "Formset", "list_alt"),
        menu_path(
            "order-table/",
            TabularOrderView.as_view(),
            name="order-table",
            title=TabularOrderView.title,
            icon="table_rows",
        ),
        menu_path(
            "signup/",
            SignupView.as_view(),
            name="signup",
            title=SignupView.title,
            icon="person_add",
        ),
        menu_path(
            "wizard/",
            SignupWizard.as_view(),
            name="wizard",
            title="Wizard",
            icon="steps",
        ),
    ]
    if apps.is_installed("django.contrib.gis"):
        urlpatterns.append(
            menu_path(
                "map/", MapView.as_view(), name="map", title=MapView.title, icon="map"
            )
        )
