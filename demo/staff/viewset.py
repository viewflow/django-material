"""Manage ordinary Atlas accounts with Django's built-in User and Group models.

Staff with auth.view_user can list ordinary accounts. auth.change_user lets
staff correct names. Only superusers provision accounts, change access or set
passwords. The list excludes staff, superusers, users with individual
permissions and members of groups with access beyond Atlas.

For full account administration, mount Django's UserAdmin and GroupAdmin
instead and reserve their change permissions for trusted administrators.
"""

from django.contrib.auth.forms import SetPasswordForm, UserCreationForm
from django.contrib.auth.models import Group, User
from django.urls import path
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from material.urls import Application, ModelViewset
from material.utils import Icon
from material.views import Action, BaseObjectActionView

from .forms import AccountForm, GroupForm, NameForm, atlas_groups


class SetPassword(BaseObjectActionView):
    title = _("Set password")
    context_object_name = "account"
    template_name = "staff/set_password.html"
    form_class = SetPasswordForm
    summary_fields = ("email",)

    def has_action_permission(self, request, obj):
        return request.user.is_superuser

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.object}

    def form_valid(self, form):
        form.save()
        return super().form_valid(form)

    def get_success_url(self):
        return self.viewset.get_object_url(self.request, self.object)


class UserViewset(ModelViewset):
    model = User
    icon = "person"
    list_columns = ("username", "first_name", "last_name", "email", "is_active")
    list_search_fields = ("username", "first_name", "last_name", "email")
    list_filter_fields = ("is_active",)
    create_form_class = UserCreationForm
    # Leave the template's user variable for the signed-in member of staff.
    update_view_kwargs = {"context_object_name": "account"}

    def get_queryset(self, request):
        # Never replace memberships the form cannot display.
        other_groups = Group.objects.exclude(pk__in=atlas_groups())
        return User.objects.filter(
            is_staff=False, is_superuser=False, user_permissions=None
        ).exclude(groups__in=other_groups)

    def has_add_permission(self, user):
        return user.is_superuser

    def get_update_form_class(self, request):
        return AccountForm if request.user.is_superuser else NameForm

    @property
    def create_view(self):
        return never_cache(sensitive_post_parameters()(super().create_view))

    @property
    def password_path(self):
        view = SetPassword.as_view(**self.filter_kwargs(SetPassword))
        return path(
            "<int:pk>/password/",
            never_cache(sensitive_post_parameters()(view)),
            name="password",
        )

    def get_update_page_actions(self, request, obj, *actions):
        if request.user.is_superuser:
            action = Action(
                SetPassword.title,
                url=self.reverse("password", kwargs={"pk": obj.pk}),
                icon=Icon("key"),
            )
            actions = (action, *actions)
        return super().get_update_page_actions(request, obj, *actions)


class GroupViewset(ModelViewset):
    model = Group
    icon = "groups"
    queryset = atlas_groups()
    list_columns = ("name",)
    list_search_fields = ("name",)
    form_class = GroupForm

    def has_view_permission(self, user, obj=None):
        return user.is_superuser

    def has_add_permission(self, user):
        return user.is_superuser

    def has_change_permission(self, user, obj=None):
        return user.is_superuser


class StaffApp(Application):
    app_name = "staff"
    title = "Access management"
    icon = "manage_accounts"
    viewsets = [UserViewset(), GroupViewset()]

    def has_view_permission(self, user, obj=None):
        return user.is_staff and (
            user.has_perm("auth.view_user") or user.has_perm("auth.change_user")
        )
