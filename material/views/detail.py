# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, QueryDict
from django.urls import NoReverseMatch
from django.utils.decorators import method_decorator
from django.views import generic

from material.utils import get_object_data, has_object_perm, viewprop

from .base import FormLayoutMixin


@method_decorator(login_required, name="dispatch")
class DetailModelView(FormLayoutMixin, generic.DetailView):
    viewset = None
    page_actions = None
    object_actions = None

    @viewprop
    def queryset(self):
        if self.viewset is not None and hasattr(self.viewset, "get_queryset"):
            return self.viewset.get_queryset(self.request)
        return None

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
        return get_object_data(self.object)

    def get_related_lists(self):
        """
        The lists of the site with the objects that refer to this one: viewset,
        field, url and count. A list has to have a filter by the field. The name
        of the field is only for a model that refers to the object twice.
        """
        site = getattr(self.request.resolver_match, "site", None)
        relations = self.object._meta.related_objects if site else ()
        models = [relation.related_model for relation in relations]
        result = []
        for model, relation in zip(models, relations):
            viewset, field = site._viewset_models.get(model), relation.field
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
                name = field.verbose_name if models.count(model) > 1 else ""
                if count := objects.count():
                    result.append((viewset, name, f"{url}?{query}", count))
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
