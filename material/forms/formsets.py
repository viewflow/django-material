"""Per-request permissions for Django formsets."""

from django.core.exceptions import ValidationError
from django.forms import BaseModelFormSet, ModelChoiceField
from django.utils.translation import gettext_lazy as _


class FormSetPermissionsMixin:
    """Mix into the formset class supplied to a Django formset factory.

    Pass the request through the field's kwargs. Scope visible children with
    the usual queryset argument or get_queryset(). For example::

        class Lines(FormSetPermissionsMixin, forms.BaseInlineFormSet):
            def has_change_permission(self, line):
                return self.instance.is_open and line.owner_id == self.request.user.pk

        lines = InlineFormSetField(model=Line, fields=["quantity"], formset=Lines,
                                   kwargs=lambda form: {"request": form.request})

    Row hooks receive the saved object, or the initial dict for a plain
    formset. Unsaved extras may be discarded independently of delete rights.
    """

    default_error_messages = {
        "permission_denied": _("You do not have permission to change these items."),
    }

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)
        # Decide against the original rows, before ModelForm validation changes them.
        if isinstance(self, BaseModelFormSet):
            rows = {obj.pk: obj for obj in self.get_queryset()}
        else:
            rows = dict(enumerate(self.initial or ()))
        self._keys = set(rows)
        self._editable = {
            key: self.get_edit_url(obj)
            for key, obj in rows.items()
            if self.has_change_permission(obj)
        }
        self._deletable = {
            key
            for key, obj in rows.items()
            if self.can_delete and self.has_delete_permission(obj)
        }
        self.can_add = (
            not getattr(self, "edit_only", False)
            and self.max_num != 0
            and self.has_add_permission()
        )
        if not self.can_add:
            self.extra = 0
            self.edit_only = True
            self.max_num = max(self.max_num, len(rows))
        # Moving an editable row past a locked one would reorder both.
        if len(self._editable) != len(rows):
            self.can_order = False
        self._seen = set()
        self._denied = False

    def has_add_permission(self):
        return True

    def has_change_permission(self, obj):
        return True

    def has_delete_permission(self, obj):
        return True

    def get_edit_url(self, obj):
        return None

    def total_form_count(self):
        if not self.is_bound and not self.can_add:
            return len(self._keys)
        return super().total_form_count()

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if index is None:
            return

        pk = self.model._meta.pk if isinstance(self, BaseModelFormSet) else None
        if pk:
            identity = form.fields[pk.name]
            if (
                isinstance(identity, ModelChoiceField)
                and identity.queryset.model is self.model
            ):
                identity.queryset = self.get_queryset()
        if index >= self.initial_form_count():
            if not self.can_add or (
                pk
                and not getattr(self, "save_as_new", False)
                and form[pk.name].is_hidden
                and form[pk.name].data
            ):
                self._denied = True
            return

        key = form.instance.pk if pk else index
        if key not in self._keys or key in self._seen:
            self._denied = True
            return
        self._seen.add(key)
        if key not in self._deletable:
            if "DELETE" in form.fields:
                self._denied |= bool(form["DELETE"].data)
                form.fields["DELETE"].disabled = True
            elif form.data.get(form.add_prefix("DELETE")):
                self._denied = True

        if key in self._editable:
            form.formset_edit_url = self._editable[key]
            return

        # Keep Django's identity and relationship fields bound. A row may
        # still be deletable even if its contents are read-only.
        controls = {"DELETE"}
        if pk:
            controls.add(pk.name)
            # Don't revalidate legacy data the user has no way to correct.
            form.empty_permitted = True
        if hasattr(self, "fk"):
            controls.add(self.fk.name)
        for name, field in form.fields.items():
            if name not in controls:
                field.disabled = True
        prefix = form.add_prefix("")
        allowed = {form.add_prefix(name) for name in controls}
        if self.is_bound and any(
            name.startswith(prefix) and name not in allowed
            for data in (form.data, form.files)
            for name in data
        ):
            self._denied = True

    def clean(self):
        # The management counts and row IDs are client input. A forged delete
        # must invalidate the whole formset, even if Django skips row errors.
        if (
            self._denied
            or self.initial_form_count() != len(self._keys)
            or self._seen != self._keys
        ):
            raise ValidationError(
                self.error_messages["permission_denied"], code="permission_denied"
            )
        super().clean()
