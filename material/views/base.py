# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial licence defined in file 'COMM_LICENSE',
# which is part of this source code package.

from functools import partial
from typing import Any

from django import forms
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db import router, transaction
from django.http import Http404
from django.utils.functional import cached_property

from material.forms import FormAjaxCompleteMixin, FormDependentSelectMixin, Span
from material.forms.forms import ModelFormMixin
from material.forms.renderers import _exclude_value_fields, _layout_nodes
from material.utils import has_object_perm, viewprop
from .related import (
    RelatedPageMixin,
    related_field,
    related_response,
    related_save_response,
)


def _update_form_factory(viewset):
    return getattr(viewset, "get_update_form_class", None) or getattr(
        viewset, "get_form_class", None
    )


class FormLayoutMixin(object):
    """
    Mixin for FormView to infer View.fields definition from form Layout.
    """

    form_class: Any = None

    @viewprop
    def layout(self):
        if self.form_class is not None and hasattr(self.form_class, "layout"):
            return self.form_class.layout

    @viewprop
    def fields(self) -> Any:
        if self.form_class is None:
            if self.layout is not None:
                return [node.field_name for node in _layout_nodes(self.layout, Span)]
            else:
                return "__all__"


class _ViewsetQuerysetMixin:
    """Scope the base queryset before list filters, search and bulk selection."""

    @cached_property
    def parent_object(self):
        if not getattr(self.viewset, "parent_field", None):
            return None
        (key,) = self.viewset.extra_kwargs
        if key not in self.kwargs:
            raise Http404
        # Resolve through the same queryset and permissions as a direct visit.
        parent = self.viewset.parent
        view = parent.detail_view_class(**parent.get_detail_view_kwargs())
        kwargs = parent.get_route_kwargs(
            self.request.resolver_match, pk=self.kwargs[key]
        )
        view.setup(self.request, **kwargs)
        return view.get_object()

    @viewprop
    def queryset(self):
        if self.viewset is not None and hasattr(self.viewset, "get_queryset"):
            return self.viewset.get_queryset(self.request)
        return None

    def _parent_queryset(self, queryset):
        if self.parent_object is not None:
            queryset = queryset.filter(
                **{self.viewset.parent_field: self.parent_object}
            )
        return queryset

    def get_queryset(self):
        return self._parent_queryset(super().get_queryset())


class _ModelFormViewMixin(
    _ViewsetQuerysetMixin,
    FormLayoutMixin,
    FormDependentSelectMixin,
    FormAjaxCompleteMixin,
    RelatedPageMixin,
):
    """Save the parent and all related forms in one transaction."""

    save_as_new = False

    @viewprop
    def save_on_top(self):
        return getattr(self.viewset, "save_on_top", False)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.is_related:
            kwargs.setdefault("auto_id", "id_related_%s")
        if (
            self.parent_object is not None
            and "__" not in self.viewset.parent_field
            and kwargs.get("instance") is None
        ):
            kwargs["instance"] = self.model(
                **{self.viewset.parent_field: self.parent_object}
            )
        return kwargs

    def get_form(self, form_class=None):
        if form_class is None:
            form_class = self.get_form_class()
        kwargs = self.get_form_kwargs()
        if self.save_as_new and issubclass(form_class, ModelFormMixin):
            kwargs["save_as_new"] = True
        form = form_class(**kwargs)
        _exclude_value_fields(form, getattr(form, "layout", None) or self.layout)
        if self.parent_object is not None:
            name, _, path = self.viewset.parent_field.partition("__")
            field = form.fields.get(name)
            if path and field is not None:
                if not isinstance(field, forms.ModelChoiceField):
                    raise ImproperlyConfigured(f"{name} must be a ModelChoiceField")
                field.queryset = field.queryset.filter(**{path: self.parent_object})
                field.required = True
            # Keep the relationship in Django's uniqueness validation. A disabled
            # field uses the instance's initial value even on a forged POST.
            elif field is not None:
                field.disabled = True
                field.widget = forms.HiddenInput()
                form.initial[name] = self.model._meta.get_field(name).value_from_object(
                    form.instance
                )
        return form

    def render_to_response(self, context, **kwargs):
        if self.request.method == "GET" and "_related" in self.request.GET:
            return related_response(self, context["form"])
        if not self.is_related and getattr(self.viewset, "form_related_fields", ()):
            context["material_related_field"] = partial(
                related_field, self, context["form"]
            )
        return super().render_to_response(context, **kwargs)

    def has_add_permission(self, request):
        if self.viewset is not None:
            return self.viewset.has_add_permission(request.user)
        return has_object_perm(request.user, "add", self.model)

    def has_change_permission(self, request, obj=None):
        if self.viewset is not None and hasattr(self.viewset, "has_change_permission"):
            return self.viewset.has_change_permission(request.user, obj=obj)
        return has_object_perm(request.user, "change", self.model, obj=obj)

    def can_save_and_continue(self):
        actions = getattr(self.viewset, "form_save_actions", ())
        return "continue" in actions and self.has_change_permission(
            self.request, self.object
        )

    def can_save_and_add_another(self):
        actions = getattr(self.viewset, "form_save_actions", ())
        return "add_another" in actions and self.has_add_permission(self.request)

    def get_success_url(self):
        """Check the requested destination again with the saved object."""
        if not self.viewset or not hasattr(self.viewset, "get_success_url"):
            return "../"
        request = self.request
        if "_continue" in request.POST and self.can_save_and_continue():
            kwargs = self.viewset.get_route_kwargs(
                request.resolver_match, pk=self.object.pk
            )
            return self.viewset.reverse("change", kwargs=kwargs)
        if "_addanother" in request.POST and self.can_save_and_add_another():
            kwargs = self.viewset.get_route_kwargs(request.resolver_match)
            return self.viewset.reverse("add", kwargs=kwargs)
        return self.viewset.get_success_url(request, obj=self.object)

    def form_valid(self, form):
        instance = getattr(form, "instance", None)
        model = type(instance) if instance is not None else self.model
        using = router.db_for_write(model, instance=instance)
        action = "add" if self.object is None else "change"
        with transaction.atomic(using=using):
            response = super().form_valid(form)
            if self.parent_object is not None and "__" in self.viewset.parent_field:
                # A custom form may omit or replace the intermediate relation.
                saved = model._base_manager.using(using).filter(pk=self.object.pk)
                if not self._parent_queryset(saved).exists():
                    raise PermissionDenied
            if hasattr(self.viewset, "log_action"):
                self.viewset.log_action(
                    self.request, [self.object], action=action, form=form, using=using
                )
            if self.is_related:
                return related_save_response(self, action)
            transaction.on_commit(self.message_user, using=using)
        return response


class Action(object):
    """
    A link in the menu of a page, or an action for the selected rows of a list.

    With `fab=True` it's the main action of the page, a floating button.
    """

    def __init__(self, name, url=None, viewname=None, icon=None, fab=False):
        assert url or viewname
        self.name = name
        self.url = url
        self.viewname = viewname
        self.icon = icon
        self.fab = fab


class BulkActionForm(forms.Form):
    def __init__(self, *args, **kwargs):
        model = kwargs.pop("model")
        super().__init__(*args, **kwargs)

        self.fields["pk"] = forms.ModelMultipleChoiceField(
            queryset=model._default_manager.all(),
            widget=forms.MultipleHiddenInput,
            required=False,
        )

        self.fields["select_all"] = forms.CharField(
            widget=forms.HiddenInput, required=False
        )
