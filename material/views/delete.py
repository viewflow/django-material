# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from collections import defaultdict
from itertools import batched, islice

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import router, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.views import generic

from material.utils import DEFAULT, has_object_perm
from .base import _ViewsetQuerysetMixin
from .related import RelatedPageMixin


class _CascadeDenied(Exception):
    """At least one related record is outside the user's delete permissions."""


_BLOCKED = (ProtectedError, RestrictedError, _CascadeDenied)


def _can_view(user, viewset, obj):
    if viewset is not None:
        return viewset.has_view_permission(user, obj=obj)
    return has_object_perm(user, "view", type(obj), obj=obj)


def _protected_objects(error):
    objects = (
        error.protected_objects
        if isinstance(error, ProtectedError)
        else error.restricted_objects
    )
    groups = defaultdict(set)
    for obj in objects:
        groups[type(obj)].add(obj)
    return groups.items()


def _related_queryset(request, viewset, model):
    if viewset is not None:
        parent = viewset.parent
        while parent is not None:
            if hasattr(
                parent, "has_view_permission"
            ) and not parent.has_view_permission(request.user):
                return model._default_manager.none()
            parent = parent.parent
        if hasattr(viewset, "get_queryset"):
            return viewset.get_queryset(request)
        queryset = getattr(viewset, "queryset", DEFAULT)
        if queryset is not DEFAULT and queryset is not None:
            return queryset
    return model._default_manager.all()


class _DeletionMixin:
    """Check the entire cascade even when the preview only shows a few names.

    Registered models use their viewset's scope and delete permission, falling
    back to Django's delete permission for a viewset without a delete action.
    Other relations follow their parent. Names always require view permission.
    """

    def has_delete_permission(self, request, obj=None):
        if self.viewset is not None:
            return self.viewset.has_delete_permission(request.user, obj=obj)
        return has_object_perm(request.user, "delete", self.model, obj=obj)

    def _can_delete_related(self, viewset, obj):
        if type(obj) is self.model:
            return self.has_delete_permission(self.request, obj)
        if hasattr(viewset, "has_delete_permission"):
            return viewset.has_delete_permission(self.request.user, obj=obj)
        return has_object_perm(self.request.user, "delete", type(obj), obj=obj)

    def _check_related(self, model, objects, limit, *, protected):
        """Check every affected row but retain at most limit visible names."""
        request = self.request
        site = getattr(request.resolver_match, "site", None)
        viewset = site._viewset_models.get(model) if site else None
        if model is self.model:
            viewset = self.viewset
        check_delete = not protected and (viewset is not None or model is self.model)
        queryset = _related_queryset(request, viewset, model).using(self._deletion_db)
        names = []
        for batch in batched(objects, 500):
            if not check_delete and len(names) == limit:
                break
            scoped = queryset.in_bulk(obj.pk for obj in batch)
            if check_delete and len(scoped) != len(batch):
                raise _CascadeDenied
            for obj in scoped.values():
                if check_delete and not self._can_delete_related(viewset, obj):
                    raise _CascadeDenied
                if len(names) < limit and _can_view(request.user, viewset, obj):
                    names.append(obj)
        return names

    @property
    def _selection(self):
        return self.object_list if hasattr(self, "object_list") else [self.object]

    def _summary(self, groups, *, protected=False, check_only=False):
        remaining = (
            0
            if check_only
            else getattr(self.viewset, "delete_confirmation_max_display", 25)
        )
        summary = []
        for model, objects in groups:
            if not objects or model._meta.auto_created:
                continue
            count = len(objects)
            names = []
            if not protected and model is self.model:
                # The selection has already passed the root view's checks.
                # Children of a self-referential model still need their own.
                visible = (
                    obj
                    for obj in self._selection
                    if _can_view(self.request.user, self.viewset, obj)
                )
                names = list(islice(visible, remaining))
                objects = objects.difference(self._selection)
            if objects:
                names.extend(
                    self._check_related(
                        model, objects, remaining - len(names), protected=protected
                    )
                )
            remaining -= len(names)
            summary.append((model, count, names))
        return summary

    @cached_property
    def _deletion_db(self):
        if hasattr(self, "object"):
            return router.db_for_write(type(self.object), instance=self.object)
        return router.db_for_write(self.model)

    def get_deleted_objects(self):
        """Include fast deletes and database cascades in the permission check."""
        collector = Collector(using=self._deletion_db, force_collection=True)
        collector.collect(self._selection)
        return collector.data.items()

    def _prepare_deletion(self):
        self._summary(self.get_deleted_objects(), check_only=True)
        # Capture the selected objects before delete() clears their keys.
        if hasattr(self.viewset, "log_action"):
            self.viewset.log_action(
                self.request, self._selection, action="delete", using=self._deletion_db
            )

    def get_context_data(self, *, deletion_error=None, **kwargs):
        context = super().get_context_data(**kwargs)
        if deletion_error is None and not context["form"].errors:
            try:
                context["deleted_objects"] = self._summary(self.get_deleted_objects())
            except _BLOCKED as error:
                deletion_error = error
        if deletion_error is not None:
            context["deletion_blocked"] = True
            if isinstance(deletion_error, _CascadeDenied):
                context["deletion_denied"] = True
            else:
                context["protected_objects"] = self._summary(
                    _protected_objects(deletion_error), protected=True
                )
        return context

    def _blocked_response(self, form, error):
        return self.render_to_response(
            self.get_context_data(form=form, deletion_error=error)
        )


@method_decorator(login_required, name="dispatch")
class DeleteModelView(
    _DeletionMixin, _ViewsetQuerysetMixin, RelatedPageMixin, generic.DeleteView
):
    viewset = None
    title = _("Delete")

    def get_object(self):
        pk = self.kwargs.get(self.pk_url_kwarg)
        if pk is not None:
            try:
                self.kwargs[self.pk_url_kwarg] = self.model._meta.pk.to_python(pk)
            except (ValidationError, ValueError):
                raise Http404
        obj = super().get_object()

        if not self.has_delete_permission(self.request, obj) or not _can_view(
            self.request.user, self.viewset, obj
        ):
            raise PermissionDenied

        return obj

    def get_template_names(self):
        """
        List of templates for the view.
        If no `self.template_name` defined, uses::
             [<app_label>/<model_label>_delete.html,
              'material/views/confirm_delete.html']
        """
        if self.template_name is None:
            opts = self.model._meta
            return [
                "{}/{}{}.html".format(
                    opts.app_label, opts.model_name, self.template_name_suffix
                ),
                "material/views/confirm_delete.html",
            ]
        return [self.template_name]

    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()
        return self._delete_object(self.get_form())

    def form_valid(self, form):
        return self._delete_object(form)

    def _delete_object(self, form):
        success_url = self.get_success_url()

        # to be sure that str(self.object) works, prepare message before object deletion
        message = format_html(
            _("The {obj} was deleted successfully."),
            obj=str(self.object),
        )
        try:
            with transaction.atomic(using=self._deletion_db):
                self._prepare_deletion()
                self.object.delete()
        except _BLOCKED as error:
            return self._blocked_response(form, error)
        if self.is_related:
            return JsonResponse({"deleted": True, "message": _("Changes saved.")})
        messages.add_message(
            self.request, messages.SUCCESS, message, fail_silently=True
        )
        return HttpResponseRedirect(success_url)

    def get_success_url(self):
        if self.viewset and hasattr(self.viewset, "get_success_url"):
            return self.viewset.get_success_url(self.request)
        return "../"
