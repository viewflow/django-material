from django import forms
from django.contrib.auth.models import Group, Permission, User
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _

from material.forms import Layout, Row


def atlas_groups():
    """Only groups that open Atlas and grant nothing outside it."""
    outside = Permission.objects.exclude(content_type__app_label="atlas")
    return (
        Group.objects.filter(
            permissions__content_type__app_label="atlas",
            permissions__codename="view_city",
        )
        .exclude(permissions__in=outside)
        .order_by("name")
    )


class AtlasPermissions(forms.ModelMultipleChoiceField):
    def label_from_instance(self, permission):
        return permission.name


class GroupForm(forms.ModelForm):
    permissions = AtlasPermissions(
        label=_("Permissions"),
        queryset=Permission.objects.filter(content_type__app_label="atlas"),
        widget=forms.SelectMultiple(attrs={"tag": "material-transfer", "size": 5}),
        help_text="Include “Can view city” to give members access to Atlas.",
    )

    class Meta:
        model = Group
        fields = ("name", "permissions")

    def clean_permissions(self):
        permissions = self.cleaned_data["permissions"]
        if not any(perm.codename == "view_city" for perm in permissions):
            raise forms.ValidationError(
                "Atlas requires the “Can view city” permission."
            )
        return permissions


class NameForm(forms.ModelForm):
    """Delegated editors cannot change login or password recovery details."""

    class Meta:
        model = User
        fields = ("first_name", "last_name")

    layout = Layout(Row("first_name", "last_name"))


class AccountForm(NameForm):
    groups = forms.ModelMultipleChoiceField(
        label=capfirst(Group._meta.verbose_name_plural),
        queryset=atlas_groups(),
        widget=forms.SelectMultiple(attrs={"tag": "material-transfer", "size": 4}),
        required=False,
    )

    class Meta(NameForm.Meta):
        fields = (*NameForm.Meta.fields, "email", "is_active", "groups")

    layout = Layout(Row("first_name", "last_name"), "email", "is_active", "groups")
