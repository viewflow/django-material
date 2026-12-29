# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from contextlib import suppress
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, QueryDict
from django.urls import NoReverseMatch
from django.utils.decorators import method_decorator
from django.views import generic

from material.utils import get_object_data, has_object_perm, viewprop

from .base import FormLayoutMixin, _update_form_factory, _ViewsetQuerysetMixin
from .related import RelatedPageMixin, nested_list_count


@method_decorator(login_required, name="dispatch")
class DetailModelView(
    _ViewsetQuerysetMixin, FormLayoutMixin, RelatedPageMixin, generic.DetailView
):
    """Show the saved model fields selected by `fields` (viewset `detail_fields`).

    By default, follow the edit layout and append the remaining values.
    An explicit list or tuple defines the values and their order. A separate
    detail layout can group them without adding unselected fields.
    """

    viewset = None
    fields = None
    page_actions = None
    object_actions = None

    @viewprop
    def layout(self):
        """Use the edit layout only when no detail presentation was specified."""
        if self.fields is not None:
            return None
        if self.form_class is not None or self.viewset is None:
            return super().layout
        if not hasattr(self.viewset, "get_update_view_kwargs"):
            form_class = getattr(self.viewset, "form_class", None)
            return getattr(form_class, "layout", None) or getattr(
                self.viewset, "form_layout", None
            )

        options = self.viewset.get_update_view_kwargs()
        form_class = options.get("form_class")
        if form_class is None and (factory := _update_form_factory(self.viewset)):
            if self.viewset.has_change_permission(self.request.user, self.object):
                form_class = factory(self.request)
        return getattr(form_class, "layout", None) or options.get("layout")

    def has_view_permission(self, user, obj=None):
        if self.viewset is not None and hasattr(self.viewset, "has_view_permission"):
            return self.viewset.has_view_permission(user, obj=obj)
        else:
            return has_object_perm(
                user, "view", self.model, obj=obj
            ) or has_object_perm(user, "change", self.model, obj=obj)

    def get_object_data(self):
        """List of object fields to display.
        Choice fields values are expanded to readable choice label.
        """
        return get_object_data(self.object, self.fields)

    def get_related_lists(self):
        """Return the viewset, relation label, list URL, count and optional add URL.

        Only a nested route binds a new record to this parent. A filtered
        site-wide list can show the existing records but cannot do that.
        """
        site = getattr(self.request.resolver_match, "site", None)
        children = {
            (child.model, child.parent_field): child
            for child in getattr(self.viewset, "_children", ())
            if getattr(child, "parent_field", None)
        }
        relations = self.object._meta.related_objects if site or children else ()
        models = [relation.related_model for relation in relations]
        result = []
        for model, relation in zip(models, relations):
            field = relation.field
            name = field.verbose_name if models.count(model) > 1 else ""
            child = children.get((model, field.name))
            if child is not None:
                (key,) = child.extra_kwargs
                kwargs = child.get_route_kwargs(
                    self.request.resolver_match, **{key: self.object.pk}
                )
                count = nested_list_count(self.request, child, self.object, kwargs)
                if count is None:
                    continue
                add_url = None
                if hasattr(child, "has_add_permission") and child.has_add_permission(
                    self.request.user
                ):
                    with suppress(NoReverseMatch):
                        add_url = child.reverse("add", kwargs=kwargs)
                if count or add_url:
                    url = child.reverse("index", kwargs=kwargs)
                    result.append((child, name, url, count, add_url))
                continue

            viewset = site._viewset_models.get(model) if site else None
            if getattr(viewset, "parent_field", None):
                continue
            if not hasattr(viewset, "list_view_class") or not all(
                item.has_view_permission(self.request.user)
                for item in (viewset.parent, viewset)
            ):
                continue
            value = getattr(self.object, field.target_field.attname)
            query = urlencode({field.name: value})
            try:
                url = viewset.reverse(
                    "index",
                    kwargs=viewset.get_route_kwargs(self.request.resolver_match),
                )
            except NoReverseMatch:  # the address of the list has a parameter
                continue
            view = viewset.list_view_class(
                **viewset.get_list_view_kwargs(filterset_data=QueryDict(query))
            )
            view.setup(self.request)
            objects = view.get_queryset()
            filterset = getattr(view, "filterset", None)
            if filterset and filterset.form.cleaned_data.get(field.name):
                if count := objects.count():
                    result.append((viewset, name, f"{url}?{query}", count, None))
        return result

    def get_page_actions(self, *actions):
        if self.viewset:
            actions = (
                self.viewset.get_detail_page_actions(self.request, self.object)
                + actions
            )
        if self.page_actions:
            actions = self.page_actions + actions
        return actions

    def get_object_actions(self, *actions):
        if self.viewset:
            actions = (
                self.viewset.get_detail_page_object_actions(self.request, self.object)
                + actions
            )
        if self.object_actions:
            actions = self.object_actions + actions
        return actions

    def get_object_change_link(self):
        if self.viewset and hasattr(self.viewset, "has_change_permission"):
            if self.viewset.has_change_permission(self.request.user, self.object):
                kwargs = self.viewset.get_route_kwargs(
                    self.request.resolver_match, pk=self.object.pk
                )
                return self.viewset.reverse("change", kwargs=kwargs)

    def get_object(self):
        pk = self.kwargs.get(self.pk_url_kwarg)
        if pk is not None:
            try:
                self.kwargs[self.pk_url_kwarg] = self.model._meta.pk.to_python(pk)
            except (ValidationError, ValueError):
                raise Http404
        obj = super().get_object()

        if not self.has_view_permission(self.request.user, obj):
            raise PermissionDenied

        return obj

    def get_template_names(self):
        """
        List of templates for the view.
        If no `self.template_name` defined, uses::
             [<app_label>/<model_label>_detail.html,
              'material/views/confirm_delete.html']
        """
        if self.template_name is None:
            opts = self.model._meta
            return [
                "{}/{}{}.html".format(
                    opts.app_label, opts.model_name, self.template_name_suffix
                ),
                "material/views/detail.html",
            ]
        return [self.template_name]
