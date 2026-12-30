"""Edit only the permitted objects on the current list page."""

import json
from copy import copy

from django import forms
from django.contrib import messages
from django.core.exceptions import (
    FieldDoesNotExist,
    ImproperlyConfigured,
    PermissionDenied,
)
from django.db import router, transaction
from django.http import HttpResponseRedirect
from django.utils.functional import cached_property
from django.utils.translation import gettext as _

from material.utils import has_object_perm
from .columns import Column, column_flags


def editable_column(model, name, columns, links, parent):
    if (
        not isinstance(name, str)
        or name not in columns
        or name in links
        or (parent and name == parent.partition("__")[0])
    ):
        return False
    column = columns[name]
    if isinstance(column, Column) and (column.kind != "field" or column.source != name):
        return False
    try:
        field = model._meta.get_field(name)
    except FieldDoesNotExist:
        return False
    return (
        field.concrete
        and field.editable
        and not field.primary_key
        and not field.generated
        and field.name == name
    )


def _initial_value(bound):
    """The saved value for comparison after redisplaying an invalid form."""
    field = bound.field
    widget = field.widget
    value = field.prepare_value(bound.initial)
    if isinstance(widget, forms.CheckboxInput):
        return widget.check_test(value)
    if isinstance(widget, (forms.PasswordInput, forms.FileInput)):
        return ""
    value = widget.format_value(value)
    if isinstance(widget, forms.Select) and isinstance(value, list):
        if widget.allow_multiple_selected:
            return sorted(value)
        return value[0] if value else ""
    return value or ""


class _PageFormSet(forms.BaseModelFormSet):
    """Use the already paginated rows, including for a count-free paginator."""

    def get_queryset(self):
        return self.queryset

    def check_page(self):
        count = len(self.queryset)
        if (
            not self.management_form.is_valid()
            or self.total_form_count() != count
            or self.initial_form_count() != count
        ):
            raise PermissionDenied
        for index, obj in enumerate(self.queryset):
            key = f"{self.add_prefix(index)}-{self.model._meta.pk.name}"
            if self.data.getlist(key) != [str(obj.pk)]:
                raise PermissionDenied

    def add_fields(self, form, index):
        super().add_fields(form, index)
        # check_page already checked the exact identity. Avoid a ModelChoiceField
        # query for each row and keep the PK out of the editable model fields.
        form.fields[self.model._meta.pk.name] = forms.CharField(
            widget=forms.HiddenInput, initial=str(form.instance.pk), strip=False
        )
        form.empty_permitted = True


class EditableListViewMixin:
    """Edit a page of existing objects with a dedicated model formset.

    Set list_editable on a viewset, or editable on a ListModelView. The
    update form and its validation are separate. For custom validation or
    restricted choices, override get_formset_class() on the list view and
    return super().get_formset_class(form=MyRowForm).
    """

    editable = ()
    edit_forms = None

    @cached_property
    def editable_columns(self):
        return column_flags(self.column_declarations, self.editable, "editable")

    def has_change_permission(self, user, obj):
        if self.viewset is None:
            return has_object_perm(user, "change", self.model, obj=obj)
        if not hasattr(self.viewset, "has_change_permission"):
            return False
        return self.viewset.has_change_permission(user, obj)

    def get_formset_class(self, **kwargs):
        """Only expose the explicitly allowed columns."""
        for name in self.editable_columns:
            if not editable_column(
                self.model,
                name,
                self.column_declarations,
                self.get_object_link_columns,
                getattr(self.viewset, "parent_field", None),
            ):
                raise ImproperlyConfigured(f"Invalid editable list column {name!r}")
        return forms.modelformset_factory(
            self.model,
            formset=_PageFormSet,
            fields=self.editable_columns,
            extra=0,
            edit_only=True,
            **kwargs,
        )

    def get_formset(self, page):
        """Bind copies so an invalid ModelForm cannot change the displayed objects."""
        request = self.request
        rows = [
            copy(obj)
            for obj in page
            if self.has_view_permission(request.user, obj)
            and self.has_change_permission(request.user, obj)
        ]
        if not rows:
            return None
        if len({obj.pk for obj in rows}) != len(rows):
            raise ImproperlyConfigured("An editable list requires distinct rows.")
        formset_class = self.get_formset_class()
        bound = request.method == "POST"
        formset = formset_class(
            queryset=rows,
            data=request.POST if bound else None,
            files=request.FILES if bound else None,
        )
        if bound:
            formset.check_page()
        return formset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.editable_columns:
            return context
        formset = self.get_formset(context["object_list"])
        if formset is None:
            return context
        self.edit_forms = {}
        for form in formset:
            self.edit_forms[form.instance.pk] = form
            for name in self.editable_columns:
                field = form.fields[name]
                field.help_text = ""
                attrs = field.widget.attrs
                attrs["class"] = (attrs.get("class", "") + " cell-edit").strip()
                attrs["aria-label"] = (
                    f"{self.list_columns[name].header()} — {form.instance}"
                )
                # Browsers compute steps relative to min. At the BigIntegerField
                # lower bound, even a step of one on a small value disappears.
                if isinstance(field.widget, forms.NumberInput):
                    minimum = attrs.get("min")
                    if isinstance(minimum, int) and abs(minimum) >= 2**53:
                        del attrs["min"]
                if form.is_bound and name in form.changed_data:
                    attrs["data-original"] = json.dumps(_initial_value(form[name]))
        context["list_formset"] = formset
        return context

    def post(self, request, *args, **kwargs):
        if not self.editable_columns:
            return self.http_method_not_allowed(request, *args, **kwargs)
        self.object_list = self.get_queryset()
        context = self.get_context_data()
        formset = context.get("list_formset")
        if formset is None:
            raise PermissionDenied
        if not formset.is_valid():
            return self.render_to_response(context)
        if formset.has_changed():
            using = router.db_for_write(self.model, instance=formset.forms[0].instance)
            with transaction.atomic(using=using):
                formset.save()
                if hasattr(self.viewset, "log_action"):
                    for form in formset.initial_forms:
                        if form.has_changed():
                            self.viewset.log_action(
                                request, [form.instance], form=form, using=using
                            )
                transaction.on_commit(
                    lambda: messages.success(
                        request, _("Changes saved."), fail_silently=True
                    ),
                    using=using,
                )
        return HttpResponseRedirect(request.get_full_path())
