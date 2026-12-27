# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import router, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.http import Http404, HttpResponseRedirect
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.views import generic

from material.utils import DEFAULT, has_object_perm, viewprop


def _protected_objects(request, error):
    """List blocking records visible to the user, grouped by model."""
    objects = (
        error.protected_objects
        if isinstance(error, ProtectedError)
        else error.restricted_objects
    )
    groups = defaultdict(list)
    for obj in objects:
        groups[type(obj)].append(obj.pk)

    site = getattr(request.resolver_match, "site", None)
    for model, pks in groups.items():
        viewset = site._viewset_models.get(model) if site else None
        queryset = model._default_manager.all()
        if viewset is not None:
            if not viewset.parent.has_view_permission(request.user):
                continue
            if hasattr(viewset, "get_queryset"):
                queryset = viewset.get_queryset(request)
            else:
                configured = getattr(viewset, "queryset", DEFAULT)
                if configured is not DEFAULT and configured is not None:
                    queryset = configured

        visible = []
        for obj in queryset.filter(pk__in=pks):
            if viewset is not None:
                allowed = viewset.has_view_permission(request.user, obj)
            else:
                allowed = has_object_perm(request.user, "view", model, obj=obj)
            if allowed:
                visible.append(obj)
        if visible:
            yield model, visible


class _DeletionMixin:
    """Show the same explanation for a blocked preview and a refused delete."""

    def _deletion_preview(self):
        return self.get_deleted_objects()

    def get_context_data(self, *, deletion_error=None, **kwargs):
        context = super().get_context_data(**kwargs)
        if deletion_error is None and not context["form"].errors:
            try:
                context["deleted_objects"] = self._deletion_preview()
            except (ProtectedError, RestrictedError) as error:
                deletion_error = error
        if deletion_error is not None:
            context["deletion_blocked"] = True
            context["protected_objects"] = list(
                _protected_objects(self.request, deletion_error)
            )
        return context

    def _blocked_response(self, form, error):
        return self.render_to_response(
            self.get_context_data(form=form, deletion_error=error)
        )


@method_decorator(login_required, name="dispatch")
class DeleteModelView(_DeletionMixin, generic.DeleteView):
    viewset = None
    title = _("Delete")

    def has_delete_permission(self, request, obj=None):
        if self.viewset is not None:
            return self.viewset.has_delete_permission(request.user, obj=obj)
        else:
            return has_object_perm(request.user, "delete", self.model, obj=obj)

    def get_deleted_objects(self):
        collector = Collector(
            using=router.db_for_write(type(self.object), instance=self.object)
        )
        collector.collect([self.object])
        return collector.data.items()

    @viewprop
    def queryset(self):
        if self.viewset is not None and hasattr(self.viewset, "get_queryset"):
            return self.viewset.get_queryset(self.request)
        return None

    def get_object(self):
        pk = self.kwargs.get(self.pk_url_kwarg)
        if pk is not None:
            try:
                self.kwargs[self.pk_url_kwarg] = self.model._meta.pk.to_python(pk)
            except (ValidationError, ValueError):
                raise Http404
        obj = super().get_object()

        if not self.has_delete_permission(self.request, obj):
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
        using = router.db_for_write(type(self.object), instance=self.object)
        try:
            with transaction.atomic(using=using):
                self.object.delete()
        except (ProtectedError, RestrictedError) as error:
            return self._blocked_response(form, error)
        messages.add_message(
            self.request, messages.SUCCESS, message, fail_silently=True
        )
        return HttpResponseRedirect(success_url)

    def get_success_url(self):
        if self.viewset and hasattr(self.viewset, "get_success_url"):
            return self.viewset.get_success_url(self.request)
        return "../"
