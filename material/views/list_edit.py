"""Edit only the permitted objects on the current list page."""

import json
from copy import copy

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import (
    FieldDoesNotExist,
    ImproperlyConfigured,
    PermissionDenied,
)
from django.db import OperationalError, connections, router, transaction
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

    def __init__(self, *args, edit_view=None, **kwargs):
        self.edit_view = edit_view
        self.conflicts = []
        self.original_rows = {}
        super().__init__(*args, **kwargs)
        if self.is_bound and edit_view:
            # Refresh stale cells and snapshots without changing request.POST.
            self.data = self.data.copy()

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
        if self.edit_view:
            self.add_snapshot(form)
            if form.is_bound and form.has_changed():
                # ModelForm validation mutates its instance. Remember all loaded
                # columns that a subsequent save() could write.
                obj = form.instance
                self.original_rows[obj.pk] = {
                    field.attname: field.value_from_object(obj)
                    for field in obj._meta.concrete_fields
                    if field.attname in obj.__dict__
                }

    def add_snapshot(self, form):
        view = self.edit_view
        obj = form.instance
        salt = json.dumps(
            [
                "material.list_edit",
                obj._meta.label_lower,
                str(obj.pk),
                str(view.request.user.pk),
                view.request.path,
                list(view.editable_columns),
            ]
        )
        # Only include values already displayed by the widgets. A custom
        # version may contain private information, so keep just its signature.
        version = signing.Signer(salt="material.list_edit.version").signature(
            repr(view.get_row_version(obj))
        )
        current = {name: _initial_value(form[name]) for name in view.editable_columns}
        signer = signing.Signer(salt=salt)
        token = signer.sign_object([version, current], compress=True)
        form.fields["_snapshot"] = forms.CharField(
            widget=forms.HiddenInput, initial=token
        )
        if not form.is_bound:
            return
        key = form.add_prefix("_snapshot")
        try:
            (submitted,) = self.data.getlist(key)
            previous_version, original = signer.unsign_object(submitted)
        except (ValueError, signing.BadSignature) as exc:
            raise PermissionDenied from exc
        self.data[key] = token
        if version == previous_version and current == original:
            return

        # An untouched cell must redisplay the current value, including on
        # retry after another row failed validation.
        changed = {
            name: value for name, value in current.items() if original[name] != value
        }
        for name, value in changed.items():
            bound = form[name]
            if bound.data == original[name]:
                if isinstance(bound.field.widget, forms.CheckboxInput):
                    if not value:
                        self.data.pop(bound.html_name, None)
                        continue
                    value = "on"
                self.data.setlist(
                    bound.html_name, value if isinstance(value, list) else [value]
                )
        if form.has_changed():
            self.conflicts.append((form, changed))

    def clean(self):
        for form, changed in self.conflicts:
            form.add_error(
                None,
                _("This row has changed. Check the current values and save again."),
            )
            for name, value in changed.items():
                if isinstance(value, bool):
                    value = _("Yes") if value else _("No")
                form.add_error(name, _("Current value: %(value)s") % {"value": value})
        super().clean()


class EditableListViewMixin:
    """Edit a page of existing objects with a dedicated model formset.

    Set list_editable on a viewset, or editable on a ListModelView. The
    update form and its validation are separate. For custom validation or
    restricted choices, override get_formset_class() on the list view and
    return super().get_formset_class(form=MyRowForm).
    """

    editable = ()
    optimistic_locking = True
    edit_forms = None

    def get_row_version(self, obj):
        """Override to use a revision field, e.g. obj.updated_at."""
        return tuple(
            obj._meta.get_field(name).value_from_object(obj)
            for name in self.editable_columns
        )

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

    def _can_edit_row(self, obj):
        user = self.request.user
        return self.has_view_permission(user, obj) and self.has_change_permission(
            user, obj
        )

    def get_formset(self, page):
        """Bind copies so an invalid ModelForm cannot change the displayed objects."""
        request = self.request
        rows = [copy(obj) for obj in page if self._can_edit_row(obj)]
        if not rows:
            return None
        if len({obj.pk for obj in rows}) != len(rows):
            raise ImproperlyConfigured("An editable list requires distinct rows.")
        formset_class = self.get_formset_class()
        bound = request.method == "POST"
        formset = formset_class(
            queryset=rows,
            edit_view=self if self.optimistic_locking else None,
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

    def _lock_rows(self, formset, using):
        """Check that the instances used for validation are still current."""
        original = formset.original_rows
        connection = connections[using]
        if connection.vendor == "sqlite":
            # SQLite ignores SELECT FOR UPDATE. A zero-row write reserves the
            # writer before the read, including in a deferred transaction.
            opts = self.model._meta
            quote = connection.ops.quote_name
            table = quote(opts.db_table)
            column = quote(opts.pk_fields[0].column)
            with connection.cursor() as cursor:
                cursor.execute(f"UPDATE {table} SET {column} = {column} WHERE 0")
        else:
            # Lock in a consistent order, independently of list joins and sorting.
            locked = (
                self.model._base_manager.using(using)
                .select_for_update()
                .filter(pk__in=original)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            if set(locked) != original.keys():
                raise PermissionDenied
        rows = self.object_list.using(using).filter(pk__in=original)
        if {obj.pk for obj in rows} != original.keys():
            raise PermissionDenied
        for obj in rows:
            if not self._can_edit_row(obj):
                raise PermissionDenied
            if any(
                getattr(obj, key) != value for key, value in original[obj.pk].items()
            ):
                return False
        return True

    def _retry(self, using):
        self.object_list = self.object_list.using(using)
        context = self.get_context_data()
        formset = context.get("list_formset")
        if formset is None:
            raise PermissionDenied
        if formset.is_valid():
            formset.non_form_errors().append(
                _("Could not save these changes. Check the rows and save again.")
            )
        return self.render_to_response(context)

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
            try:
                with transaction.atomic(using=using):
                    if self.optimistic_locking and not self._lock_rows(formset, using):
                        return self._retry(using)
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
            except OperationalError as exc:
                # A busy SQLite writer can outlast the connection timeout.
                error = getattr(exc.__cause__, "sqlite_errorname", "")
                if not self.optimistic_locking or not error.startswith(
                    ("SQLITE_BUSY", "SQLITE_LOCKED")
                ):
                    raise
                return self._retry(using)
        return HttpResponseRedirect(request.get_full_path())
