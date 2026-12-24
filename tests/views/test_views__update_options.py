from django import forms
from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.urls import path

from material.forms import AjaxModelSelect, ModelForm
from material.urls import ModelViewset


class GroupForm(ModelForm):
    lead = forms.ModelChoiceField(
        queryset=User.objects.all(),
        required=False,
        widget=AjaxModelSelect(lookups=["username__istartswith"]),
    )

    class Meta:
        model = Group
        fields = ["name"]


class GroupViewset(ModelViewset):
    model = Group
    list_columns = ("name",)
    form_class = GroupForm


urlpatterns = [path("groups/", GroupViewset().urls)]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    """The suggestions for a field need the same permission as the form."""

    def setUp(self):
        User.objects.create_user("secretuser", password="pwd")
        self.user = User.objects.create_user("nobody", password="pwd")
        self.group = Group.objects.create(name="group")
        self.assertTrue(self.client.login(username="nobody", password="pwd"))

    def _autocomplete(self, url):
        return self.client.get(url, {"_autocomplete": "lead", "q": "secret"})

    def test_update_view_autocomplete_without_change_permission(self):
        url = f"/groups/{self.group.pk}/change/"
        self.assertEqual(self.client.get(url).status_code, 403)

        response = self._autocomplete(url)

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"secretuser", response.content)

    def test_update_view_autocomplete_with_change_permission(self):
        self.user.user_permissions.add(Permission.objects.get(codename="change_group"))

        response = self._autocomplete(f"/groups/{self.group.pk}/change/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["label"] for item in response.json()["results"]],
            ["secretuser"],
        )

    def test_update_view_autocomplete_missing_object(self):
        self.user.user_permissions.add(Permission.objects.get(codename="change_group"))

        response = self._autocomplete("/groups/100500/change/")

        self.assertEqual(response.status_code, 404)

    def test_create_view_autocomplete_without_add_permission(self):
        response = self._autocomplete("/groups/add/")

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"secretuser", response.content)

    def test_anonymous_autocomplete(self):
        self.client.logout()

        response = self._autocomplete(f"/groups/{self.group.pk}/change/")

        self.assertEqual(response.status_code, 302)
