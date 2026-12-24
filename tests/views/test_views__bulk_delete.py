from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import path
from material.urls import DeleteViewMixin, ModelViewset


class UserViewset(DeleteViewMixin, ModelViewset):
    model = User
    list_columns = ("username", "email")
    # NOTE: no list_filterset_class / list_filter_fields configured


class ScopedUserViewset(DeleteViewMixin, ModelViewset):
    model = User
    list_columns = ("username", "email")

    def get_queryset(self, request):
        # request-scoped queryset (e.g. account isolation)
        return User.objects.filter(is_staff=True)


class ProtectedUserViewset(DeleteViewMixin, ModelViewset):
    model = User
    list_columns = ("username", "email")

    def has_delete_permission(self, user, obj=None):
        # object-specific rule: "protected-*" users can't be deleted, while
        # they stay in the viewset queryset
        if obj is not None and obj.username.startswith("protected-"):
            return False
        return super().has_delete_permission(user, obj=obj)


class SearchableUserViewset(DeleteViewMixin, ModelViewset):
    model = User
    list_columns = ("username", "email")
    list_search_fields = ["username"]
    list_filter_fields = ["is_staff"]


viewset = UserViewset()
scoped_viewset = ScopedUserViewset()
protected_viewset = ProtectedUserViewset()

urlpatterns = [
    path("users/", viewset.urls),
    path("scoped/", scoped_viewset.urls),
    path("protected/", protected_viewset.urls),
    path("searchable/", SearchableUserViewset().urls),
]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("admin", "admin@admin.com", "admin")
        self.assertTrue(self.client.login(username="admin", password="admin"))

    def test_bulk_delete_select_all_without_filterset_does_not_500(self):
        # A viewset without a configured filterset leaves
        # FilterableViewMixin.get_queryset with self.filterset = None. The
        # "Select All" branch of objects_count read self.filterset.form,
        # crashing with AttributeError: 'NoneType' object has no attribute
        # 'form'.
        User.objects.create_user("bob", "bob@example.com", "pwd")
        count_before = User.objects.count()

        response = self.client.post(
            "/users/action/delete/",
            {"select_all": "on", "action": "delete"},
        )

        # confirmation page (not confirmed yet), not a crash
        self.assertEqual(response.status_code, 200)
        # nothing deleted before confirmation
        self.assertEqual(User.objects.count(), count_before)

    def test_bulk_delete_select_all_confirmed_deletes_all(self):
        User.objects.create_user("bob", "bob@example.com", "pwd")

        response = self.client.post(
            "/users/action/delete/",
            {"select_all": "on", "action": "delete", "_confirm": "1"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.count(), 0)

    @override_settings(USE_THOUSAND_SEPARATOR=True)
    def test_numbers_for_the_script_are_not_localized(self):
        User.objects.bulk_create(User(username=f"user{i}") for i in range(1100))
        User.objects.create(pk=12345, username="last", email="z@example.com")

        response = self.client.get("/searchable/?_orderby=email&page=last")

        self.assertContains(response, 'value="12345"')
        self.assertContains(response, 'data-total="1102"')
        self.assertContains(response, "of 1,102")
        self.assertContains(response, 'href-template="?_orderby=email&amp;page={page}"')

    def test_bulk_delete_select_all_means_the_found_rows(self):
        User.objects.create_user("bob", "bob@example.com", "pwd")
        User.objects.create_user("alice", "alice@example.com", "pwd")
        url = "/searchable/action/delete/?_search=ali"

        response = self.client.post(url, {"select_all": "1"})
        self.assertContains(response, "1 object will be deleted")

        response = self.client.post(url, {"select_all": "1", "_confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            {*User.objects.values_list("username", flat=True)}, {"admin", "bob"}
        )

    def test_bulk_delete_select_all_means_the_filtered_rows(self):
        User.objects.create_user("bob", "bob@example.com", "pwd")

        self.client.post(
            "/searchable/action/delete/?is_staff=false",
            {"select_all": "1", "_confirm": "1"},
        )
        self.assertEqual([*User.objects.all()], [self.admin])

    def test_delete_says_what_was_deleted(self):
        bob = User.objects.create_user("bob", "bob@example.com", "pwd")

        response = self.client.post(f"/users/{bob.pk}/delete/", follow=True)

        self.assertContains(response, "The bob was deleted successfully.")

    def test_bulk_delete_select_all_respects_viewset_get_queryset(self):
        # "Select All" must stay within the viewset's scope: only the staff
        # user (admin) is in scope, the plain user must survive.
        bob = User.objects.create_user("bob", "bob@example.com", "pwd")

        response = self.client.post(
            "/scoped/action/delete/",
            {"select_all": "on", "action": "delete", "_confirm": "1"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(pk=bob.pk).exists())
        self.assertFalse(User.objects.filter(pk=self.admin.pk).exists())

    def test_single_delete_respects_object_permission(self):
        protected = User.objects.create_user("protected-bob", "bob@example.com", "pwd")

        response = self.client.post(f"/protected/{protected.pk}/delete/")

        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=protected.pk).exists())

    def test_bulk_delete_respects_object_permission(self):
        # the bulk route must apply the same per-object check as the
        # single-object delete view, and refuse the whole action
        protected = User.objects.create_user("protected-bob", "bob@example.com", "pwd")
        alice = User.objects.create_user("alice", "alice@example.com", "pwd")
        data = {"pk": [protected.pk, alice.pk], "action": "delete"}

        # confirmation page
        response = self.client.post("/protected/action/delete/", data)
        self.assertEqual(response.status_code, 403)

        # confirmed delete
        response = self.client.post(
            "/protected/action/delete/", {**data, "_confirm": "1"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=protected.pk).exists())
        self.assertTrue(User.objects.filter(pk=alice.pk).exists())

    def test_bulk_delete_select_all_respects_object_permission(self):
        protected = User.objects.create_user("protected-bob", "bob@example.com", "pwd")
        count_before = User.objects.count()

        response = self.client.post(
            "/protected/action/delete/",
            {"select_all": "on", "action": "delete", "_confirm": "1"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=protected.pk).exists())
        self.assertEqual(User.objects.count(), count_before)

    def test_bulk_delete_allowed_objects_still_deleted(self):
        protected = User.objects.create_user("protected-bob", "bob@example.com", "pwd")
        alice = User.objects.create_user("alice", "alice@example.com", "pwd")

        response = self.client.post(
            "/protected/action/delete/",
            {"pk": [alice.pk], "action": "delete", "_confirm": "1"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(pk=alice.pk).exists())
        self.assertTrue(User.objects.filter(pk=protected.pk).exists())
