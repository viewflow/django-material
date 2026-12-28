"""Synchronous django-fsm transitions as Material object actions.

Install django-material[fsm]. Put FlowViewsMixin before ModelViewset or
ReadonlyModelViewset and set flow_state to a model's FSMField or a flow's
State, e.g. ReviewFlow.stage. A separate flow persists its own state in its
setter or on_success hook. Keep external effects in transaction.on_commit().
"""

import re
from copy import copy
from inspect import getattr_static

from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db import router, transaction
from django.forms import modelform_factory
from django.http import HttpResponse
from django.urls import path
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from django_fsm import ConcurrentTransition, FSMFieldMixin, TransitionNotAllowed, chart
from django_fsm.base import StateDescriptor, TransitionBoundMethod
from django_fsm.chart import dot_text, get_state_name

from material.forms import ModelForm
from material.urls import ViewsetMeta
from material.utils import Icon
from material.views import Action, BaseObjectActionView, DetailModelView


class _ChartState(StateDescriptor):
    """Limit django-fsm 5.1's chart to the requested state on multi-state models."""

    def get_transitions(self):
        return {
            method: rules
            for method, rules in super().get_transitions().items()
            if method._state is self._state
        }


def _chart_rows(dot, current):
    # Read only the two quoted statement forms produced by django_fsm.chart.
    # Both the renderer and the text alternative consume these same rows.
    rows = {}
    for match in re.finditer(
        r'^"([^"]*)"(?: -> "([^"]*)")? \[label="([^"]*)"\];$', dot, re.MULTILINE
    ):
        source, target, label = match.groups()
        if target is None:
            rows[source] = {
                "label": label,
                "current": source == current,
                "edges": [],
                "id": len(rows),
            }
        else:
            rows[source]["edges"].append(
                (label, rows[target]["label"], rows[target]["id"])
            )
    return rows.values()


class FlowChartView(DetailModelView):
    """Show the state machine, optionally marking one visible record's state."""

    title = _("State diagram")
    icon = Icon("account_tree")
    template_name = "material/contrib/fsm_chart.html"

    def get_object(self):
        if self.pk_url_kwarg not in self.kwargs:
            view = self.viewset.list_view_class(**self.viewset.get_list_view_kwargs())
            view.setup(self.request, *self.args, **self.kwargs)
            if not view.has_view_permission(self.request.user):
                raise PermissionDenied
            return None
        if hasattr(self.viewset, "detail_view_class"):
            view = self.viewset.detail_view_class(
                **self.viewset.get_detail_view_kwargs()
            )
            view.setup(self.request, *self.args, **self.kwargs)
            return view.get_object()
        return super().get_object()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        state = self.viewset.get_flow_state(self.request)
        owner = self.model if isinstance(state, FSMFieldMixin) else state._owner
        descriptor = _ChartState(state._state, owner)
        current = None
        name = self.model._meta.model_name
        if self.object is not None:
            flow = self.viewset.get_object_flow(self.request, self.object)
            current = dot_text(get_state_name(descriptor.get(flow)))
            context["object_url"] = self.viewset.get_object_url(
                self.request, self.object
            )
            name += "-" + slugify(self.object.pk, allow_unicode=True)
        context["states"] = _chart_rows(chart(descriptor), current)
        context["filename"] = f"{name}-states.png"
        return context


class ModelTransitionView(BaseObjectActionView):
    """Confirm one permitted transition on the current object."""

    form_class = None

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.method == "POST":
            return queryset.using(self.using).select_for_update()
        return queryset

    def has_action_permission(self, request, obj):
        # Bind before validation so a flow can remember the original values.
        # The confirmation card still shows the saved object on a form error.
        self.instance = copy(obj)
        self.transition = self.viewset.get_transitions(request, self.instance).get(
            self.kwargs["slug"]
        )
        if self.transition is None:
            return False
        self.title = self.transition.label
        return True

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "instance": self.instance}

    def get_form_class(self):
        if self.form_class is not None:
            return self.form_class
        fields = self.viewset.get_transition_fields(
            self.request, self.object, self.kwargs["slug"]
        )
        return modelform_factory(self.model, form=ModelForm, fields=fields)

    def post(self, request, *args, **kwargs):
        # Lock before looking up the rule, not just when saving the form.
        self.using = router.db_for_write(self.model)
        try:
            with transaction.atomic(using=self.using):
                return super().post(request, *args, **kwargs)
        except ConcurrentTransition:
            return HttpResponse(
                _("The object changed. Reload the page and try again."),
                status=409,
                content_type="text/plain",
            )

    def form_valid(self, form):
        # The edits themselves may invalidate the permission or conditions.
        self.object = form.instance
        if (
            not self.transition.has_perm(self.request.user)
            or not self.transition.can_proceed()
        ):
            raise PermissionDenied
        try:
            if isinstance(self.viewset.get_flow_state(self.request), FSMFieldMixin):
                self.transition()
                form.save()
            else:
                if form.has_changed():
                    form.save()
                self.transition()
        except TransitionNotAllowed as exc:
            raise PermissionDenied from exc
        return super().form_valid(form)


class FlowViewsMixin(metaclass=ViewsetMeta):
    """Offer only the configured state's synchronous, permitted transitions."""

    flow_state = None
    transition_view_class = ModelTransitionView
    chart_view_class = FlowChartView

    def get_flow_state(self, request):
        # An FSMField is a descriptor on the model. Never bind it to a viewset.
        state = getattr_static(self, "flow_state")
        if state is None:
            raise ImproperlyConfigured("Set flow_state on the viewset.")
        return state

    def get_object_flow(self, request, obj):
        """Override to pass the request user or other context to the flow."""
        state = self.get_flow_state(request)
        if isinstance(state, FSMFieldMixin):
            return obj
        return state._owner(obj)

    def get_transition_fields(self, request, obj, slug):
        """Model fields for this action. An empty sequence asks for confirmation."""
        return ()

    def get_transitions(self, request, obj):
        state = self.get_flow_state(request)
        flow = self.get_object_flow(request, obj)
        if isinstance(state, FSMFieldMixin):
            rules = state.get_all_transitions(type(obj))
        else:
            rules = state.get_outgoing_transitions(state.get(flow))
        # Only resolve declared names, never an arbitrary URL segment.
        transitions = {}
        for slug in dict.fromkeys(rule.slug for rule in rules):
            method = getattr(flow, slug)
            if (
                isinstance(method, TransitionBoundMethod)
                and method._state is state._state
                and not method.is_async
                and method.has_perm(request.user)
                and method.can_proceed()
            ):
                transitions[slug] = method
        return transitions

    def _transition_actions(self, request, obj):
        for slug, method in self.get_transitions(request, obj).items():
            kwargs = self.get_route_kwargs(request.resolver_match, pk=obj.pk, slug=slug)
            yield Action(method.label, url=self.reverse("transition", kwargs=kwargs))

    def get_detail_page_object_actions(self, request, obj, *actions):
        return super().get_detail_page_object_actions(
            request, obj, *self._transition_actions(request, obj), *actions
        )

    def _chart_actions(self, request, obj=None):
        if not self.has_view_permission(request.user, obj):
            return ()
        params = {"pk": obj.pk} if obj is not None else {}
        kwargs = self.get_route_kwargs(request.resolver_match, **params)
        url = self.reverse(
            "object_chart" if obj is not None else "chart", kwargs=kwargs
        )
        view = self.chart_view_class
        return (Action(view.title, url=url, icon=view.icon),)

    def get_list_page_actions(self, request, *actions):
        return super().get_list_page_actions(
            request, *self._chart_actions(request), *actions
        )

    def get_detail_page_actions(self, request, obj, *actions):
        return super().get_detail_page_actions(
            request, obj, *self._chart_actions(request, obj), *actions
        )

    def get_update_page_actions(self, request, obj, *actions):
        return super().get_update_page_actions(
            request,
            obj,
            *self._transition_actions(request, obj),
            *self._chart_actions(request, obj),
            *actions,
        )

    @property
    def chart_path(self):
        view = self.chart_view_class
        return path("chart/", view.as_view(**self.filter_kwargs(view)), name="chart")

    @property
    def object_chart_path(self):
        view = self.chart_view_class
        return path(
            "<material_pk:pk>/chart/",
            view.as_view(**self.filter_kwargs(view)),
            name="object_chart",
        )

    @property
    def transition_path(self):
        view = self.transition_view_class
        return path(
            "<material_pk:pk>/transition/<slug:slug>/",
            view.as_view(**self.filter_kwargs(view)),
            name="transition",
        )
