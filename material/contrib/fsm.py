"""Synchronous django-fsm transitions as Material object actions.

Install django-material[fsm]. Put FlowViewsMixin before ModelViewset or
ReadonlyModelViewset and set flow_state to a model's FSMField or a flow's
State, e.g. ReviewFlow.stage. A separate flow persists its own state in its
setter or on_success hook. Keep external effects in transaction.on_commit().
"""

from copy import copy
from inspect import getattr_static

from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db import router, transaction
from django.forms import modelform_factory
from django.http import HttpResponse
from django.urls import path
from django.utils.translation import gettext as _
from django_fsm import ConcurrentTransition, FSMFieldMixin, TransitionNotAllowed
from django_fsm.base import TransitionBoundMethod

from material.forms import ModelForm
from material.urls import ViewsetMeta
from material.views import Action, BaseObjectActionView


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

    def get_update_page_actions(self, request, obj, *actions):
        return super().get_update_page_actions(
            request, obj, *self._transition_actions(request, obj), *actions
        )

    @property
    def transition_path(self):
        view = self.transition_view_class
        return path(
            "<material_pk:pk>/transition/<slug:slug>/",
            view.as_view(**self.filter_kwargs(view)),
            name="transition",
        )
