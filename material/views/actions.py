# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from copy import copy

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import router, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.http import HttpResponseRedirect
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.views import generic
from django.views.generic.edit import FormMixin
from django.views.generic.list import MultipleObjectMixin

from material.forms import FormAjaxCompleteMixin, FormDependentSelectMixin
from material.utils import has_object_perm
from .base import BulkActionForm
from .delete import _DeletionMixin
from .detail import DetailModelView
from .filters import FilterableViewMixin
from .search import SearchableViewMixin


class BaseObjectActionView(
    FormDependentSelectMixin, FormAjaxCompleteMixin, FormMixin, DetailModelView
):
    """Confirm an action on a saved record, optionally with a form.

    Set title and list the saved values in summary_fields. Editable fields
    are omitted from the summary. By default the user needs change permission.

    Implement the operation in form_valid and return super().form_valid(form)
    to redirect. A ModelForm is bound to a copy of the record and is saved
    only if the operation calls form.save().
    """

    title = _("Submit")
    template_name = "material/views/confirm_action.html"
    form_class = forms.Form
    summary_fields = ()

    def has_action_permission(self, request, obj):
        if self.viewset is None:
            return has_object_perm(request.user, "change", self.model, obj=obj)
        if not hasattr(self.viewset, "has_change_permission"):
            return False
        return self.viewset.has_change_permission(request.user, obj)

    def get_object(self):
        obj = super().get_object()
        if not self.has_action_permission(self.request, obj):
            raise PermissionDenied
        return obj

    def get_form(self, form_class=None):
        form_class = form_class or self.get_form_class()
        kwargs = self.get_form_kwargs()
        if issubclass(form_class, forms.ModelForm):
            # Django applies valid fields to the instance even if another field fails.
            kwargs.setdefault("instance", copy(self.object))
        return form_class(**kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        fields = set(self.summary_fields).difference(context["form"].fields)
        if fields:
            context["summary"] = [
                item
                for item in self.get_object_data()
                if getattr(item[0], "name", item[1]) in fields
            ]
        return context

    def get_cancel_url(self):
        if self.viewset:
            url = self.viewset.get_object_url(self.request, self.object)
            if url:
                return url
            return self.viewset.reverse(
                "list",
                kwargs=self.viewset.get_route_kwargs(self.request.resolver_match),
            )
        return self.get_success_url()

    def get_success_url(self):
        if self.success_url or not self.viewset:
            return super().get_success_url()
        return self.viewset.get_success_url(self.request, obj=self.object)

    def message_user(self, message=None):
        """Show the result after commit, with a link when the record is accessible."""
        if message is None:
            message = _("Action “{action}” completed.").format(action=self.title)
        if self.viewset and self.object.pk is not None:
            url = self.viewset.get_object_url(self.request, self.object)
            if url:
                message = format_html('{} <a href="{}">{}</a>', message, url, _("View"))
        messages.success(self.request, message, fail_silently=True)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = self.get_form()
        if not form.is_valid():
            return self.form_invalid(form)
        using = router.db_for_write(self.model, instance=self.object)
        with transaction.atomic(using=using):
            response = self.form_valid(form)
            if isinstance(response, HttpResponseRedirect):
                transaction.on_commit(self.message_user, using=using)
            return response


class BaseBulkActionView(
    SearchableViewMixin, FilterableViewMixin, MultipleObjectMixin, generic.FormView
):
    """
    An action for the rows selected in a list.

    "Select all" means all rows matching the list's filters and search.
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
            and not (self.period and self.period.value)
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
