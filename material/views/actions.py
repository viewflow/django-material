# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import router, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.http import HttpResponseRedirect
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from django.views import generic
from django.views.generic.list import MultipleObjectMixin

from material.utils import has_object_perm
from .base import BulkActionForm
from .delete import _DeletionMixin
from .filters import FilterableViewMixin
from .search import SearchableViewMixin


class BaseBulkActionView(
    FilterableViewMixin, SearchableViewMixin, MultipleObjectMixin, generic.FormView
):
    """
    An action for the rows selected in a list.

    "Select all" means all rows the list shows, the action needs the same
    filter and `search_fields` as the list has.
    """

    model = None
    viewset = None

    form_class = BulkActionForm
    template_name_suffix = "_action"

    def get_template_names(self):
        opts = self.model._meta
        return [
            "{}/{}{}.html".format(
                opts.app_label, opts.model_name, self.template_name_suffix
            ),
            self.template_name,
        ]

    def get_success_url(self):
        if self.viewset and hasattr(self.viewset, "get_success_url"):
            return self.viewset.get_success_url(self.request)
        return "../"

    def get_form_kwargs(self):
        return {
            "model": self.model,
            **super().get_form_kwargs(),
        }

    def get_queryset(self):
        # Scope the base queryset through the viewset, the same way the list
        # view does, so a "Select All" bulk action never operates on records
        # outside the viewset's scope (e.g. other accounts' rows).
        if (
            self.queryset is None
            and self.viewset is not None
            and hasattr(self.viewset, "get_queryset")
        ):
            self.queryset = self.viewset.get_queryset(self.request)
        queryset = super().get_queryset()
        pks = self.request.POST.getlist("pk")
        select_all = self.request.POST.get("select_all")
        if not select_all and pks:
            queryset = queryset.filter(pk__in=pks)
        self.object_list = queryset
        return queryset

    @cached_property
    def objects_count(self):
        if (
            self.request.POST.get("select_all")
            and (self.filterset is None or not self.filterset.form.has_changed())
            and not self.get_search_term()
        ):
            return None
        return self.object_list.count()

    def form_not_confirmed(self, form):
        return self.render_to_response(self.get_context_data(form=form))

    def get(self, request, *args, **kwargs):
        messages.add_message(
            self.request, messages.SUCCESS, _("No objects selected"), fail_silently=True
        )
        return HttpResponseRedirect(self.get_success_url())

    def post(self, request, *args, **kwargs):
        """
        Handles POST requests, instantiating a form instance with the passed
        POST variables and then checked for validity.
        """
        self.form = self.get_form()
        self.object_list = self.get_queryset()
        if self.form.is_valid():
            if "_confirm" in self.request.POST:
                return self.form_valid(self.form)
            else:
                return self.form_not_confirmed(self.form)
        else:
            return self.form_invalid(self.form)


@method_decorator(login_required, name="dispatch")
class DeleteBulkActionView(_DeletionMixin, BaseBulkActionView):
    title = _("Delete")
    template_name = "material/views/delete_action.html"
    template_name_suffix = "_delete_action"

    def has_delete_permission(self, request, obj=None):
        if self.viewset is not None:
            return self.viewset.has_delete_permission(request.user, obj=obj)
        else:
            return has_object_perm(request.user, "delete", self.model, obj=obj)

    def check_object_permissions(self, queryset):
        """Refuse the whole action if any selected object is not deletable.

        Applies the same per-object check as the single-object delete view.

        Raises:
            PermissionDenied: the user can't delete one of the selected objects.
        """
        for obj in queryset.iterator():
            if not self.has_delete_permission(self.request, obj):
                raise PermissionDenied

    def post(self, request, *args, **kwargs):
        if not self.has_delete_permission(request):
            raise PermissionDenied
        return super().post(request, *args, **kwargs)

    def form_not_confirmed(self, form):
        self.check_object_permissions(self.object_list)
        return super().form_not_confirmed(form)

    def get_deleted_objects(self, query):
        collector = Collector(using=router.db_for_write(self.model))
        collector.collect(query)
        return collector.data.items()

    def _deletion_preview(self):
        # Check the whole queryset for protection even when we omit the names.
        objects = self.get_deleted_objects(self.object_list)
        return () if self.form.cleaned_data.get("select_all") else objects

    def form_valid(self, form):
        try:
            with transaction.atomic(using=router.db_for_write(self.model)):
                self.check_object_permissions(self.object_list)
                self.object_list.delete()
        except (ProtectedError, RestrictedError) as error:
            return self._blocked_response(form, error)
        self.message_user()
        return HttpResponseRedirect(self.get_success_url())

    def message_user(self):
        message = _("The objects were deleted successfully.")
        messages.add_message(
            self.request, messages.SUCCESS, message, fail_silently=True
        )
