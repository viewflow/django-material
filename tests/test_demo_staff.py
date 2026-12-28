from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.urls import Resolver404, resolve

from demo import settings as public
from demo.staff import settings as staff


@override_settings(
    ROOT_URLCONF=staff.ROOT_URLCONF,
    INSTALLED_APPS=staff.INSTALLED_APPS,
    AUTH_PASSWORD_VALIDATORS=staff.AUTH_PASSWORD_VALIDATORS,
)
class StaffTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("manager")
        cls.editor = User.objects.create_user("editor", is_staff=True)
        cls.editor.user_permissions.set(
            Permission.objects.filter(
                codename__in=("add_user", "change_user", "add_group", "change_group")
            )
        )
        cls.member = User.objects.create_user("member", password="initial-test-secret")
        cls.change = f"/staff/user/{cls.member.pk}/change/"
        cls.password = f"/staff/user/{cls.member.pk}/password/"
        cls.city = Permission.objects.get(codename="view_city")
        cls.grant = Permission.objects.get(codename="change_user")
        cls.group = Group.objects.create(name="Readers")
        cls.group.permissions.add(cls.city)
        cls.external = Group.objects.create(name="Managers")
        cls.external.permissions.add(cls.city, cls.grant)

    def test_separate_sites(self):
        self.assertNotEqual(
            staff.DATABASES["default"]["NAME"], public.DATABASES["default"]["NAME"]
        )
        with self.assertRaises(Resolver404):
            resolve("/staff/user/", urlconf=public.ROOT_URLCONF)
        with self.assertRaises(Resolver404):
            resolve("/admin/auth/user/")

    def test_staff_status_and_user_permission_are_both_required(self):
        self.member.user_permissions.add(self.grant)
        for user in (self.member, User.objects.create_user("staff", is_staff=True)):
            self.client.force_login(user)
            self.assertEqual(self.client.get("/staff/user/").status_code, 403)
            self.assertEqual(self.client.post(self.change, {}).status_code, 403)

    def test_view_only_staff_can_search_but_cannot_edit(self):
        viewer = User.objects.create_user("viewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_user"))
        self.client.force_login(viewer)
        listing = self.client.get("/staff/user/", {"_search": "member"})
        self.assertContains(listing, "member")
        self.assertNotContains(listing, self.change)
        self.assertEqual(self.client.get(self.change).status_code, 403)
        self.assertEqual(self.client.post(self.change, {}).status_code, 403)

    def test_delegated_editor_can_only_correct_names(self):
        self.client.force_login(self.editor)
        listing = self.client.get("/staff/user/")
        self.assertContains(listing, self.change)
        self.assertNotContains(listing, "/staff/user/add/")
        self.assertNotContains(listing, "/staff/group/")
        edit = self.client.get(self.change)
        self.assertEqual(list(edit.context["form"].fields), ["first_name", "last_name"])
        self.assertNotContains(edit, self.password)
        self.assertNotContains(edit, self.member.password)
        data = {
            "first_name": "Ada",
            "username": "replacement",
            "email": "editor@example.org",
            "is_staff": "on",
            "is_superuser": "on",
            "groups": [self.group.pk],
            "user_permissions": [self.grant.pk],
            "password": "forged",
        }
        self.assertRedirects(self.client.post(self.change, data), "/staff/user/")
        self.member.refresh_from_db()
        self.assertEqual(self.member.first_name, "Ada")
        self.assertEqual(self.member.username, "member")
        self.assertEqual(self.member.email, "")
        self.assertTrue(self.member.is_active)
        self.assertFalse(self.member.is_staff or self.member.is_superuser)
        self.assertFalse(
            self.member.groups.exists() or self.member.user_permissions.exists()
        )
        self.assertTrue(self.member.check_password("initial-test-secret"))

    def test_direct_requests_cannot_bypass_hidden_actions(self):
        self.client.force_login(self.editor)
        for url in (
            self.password,
            "/staff/user/add/",
            "/staff/group/add/",
            f"/staff/group/{self.group.pk}/change/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertEqual(self.client.get("/staff/group/").status_code, 403)

    def test_scope_excludes_privileged_accounts_and_mixed_groups(self):
        self.client.force_login(self.admin)
        direct = User.objects.create_user("direct")
        direct.user_permissions.add(self.city)
        mixed = User.objects.create_user("mixed")
        mixed.groups.add(self.group, self.external)
        listing = self.client.get("/staff/user/")
        self.assertEqual(list(listing.context["object_list"]), [self.member])
        for account in (self.admin, self.editor, direct, mixed):
            for action in ("change", "password"):
                url = f"/staff/user/{account.pk}/{action}/"
                self.assertEqual(self.client.post(url, {}).status_code, 404)
        url = f"/staff/group/{self.external.pk}/change/"
        self.assertEqual(self.client.post(url, {}).status_code, 404)

    def test_toolbar_keeps_the_signed_in_user(self):
        self.client.force_login(self.admin)
        for url in (self.change, self.password):
            response = self.client.get(url)
            self.assertEqual(response.context["user"], self.admin)
            self.assertEqual(response.context["account"], self.member)
            self.assertContains(response, 'aria-label="manager"')

    def test_permissions_and_memberships_are_validated_before_saving(self):
        self.client.force_login(self.admin)
        page = self.client.get(self.change)
        self.assertContains(page, "material-transfer")
        self.assertNotContains(page, self.member.password)
        self.assertNotContains(page, self.external.name)
        self.assertContains(page, self.password)
        url = f"/staff/group/{self.group.pk}/change/"
        for permissions in (
            [self.city.pk, self.grant.pk],
            [Permission.objects.get(codename="add_city").pk],
        ):
            response = self.client.post(
                url, {"name": "New", "permissions": permissions}
            )
            self.assertIn("permissions", response.context["form"].errors)
        self.group.refresh_from_db()
        self.assertEqual(self.group.name, "Readers")
        self.assertEqual(list(self.group.permissions.all()), [self.city])
        response = self.client.post(self.change, {"groups": [self.external.pk]})
        self.assertIn("groups", response.context["form"].errors)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.assertFalse(self.member.groups.exists())

    def test_account_creation_access_and_deactivation(self):
        self.client.force_login(self.admin)
        create = "/staff/user/add/"
        data = {"username": "reader", "is_staff": "on", "is_superuser": "on"}
        response = self.client.post(
            create, dict(data, password1="abc", password2="abc")
        )
        self.assertIn("password2", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="reader").exists())
        secret = "just-a-test-4802"
        response = self.client.post(
            create, dict(data, password1=secret, password2=secret)
        )
        self.assertRedirects(response, "/staff/user/")
        reader = User.objects.get(username="reader")
        self.assertTrue(reader.check_password(secret))
        self.assertFalse(reader.is_staff or reader.is_superuser)
        url = f"/staff/user/{reader.pk}/change/"
        response = self.client.post(url, {"groups": [self.group.pk], "is_active": "on"})
        self.assertRedirects(response, "/staff/user/")
        self.assertTrue(self.client.login(username="reader", password=secret))
        self.assertEqual(self.client.get("/atlas/city/").status_code, 200)
        self.assertEqual(self.client.get("/atlas/city/add/").status_code, 403)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(url, {}), "/staff/user/")
        reader.refresh_from_db()
        self.assertFalse(reader.groups.exists())
        self.assertFalse(reader.is_active)
        self.assertFalse(self.client.login(username="reader", password=secret))

    def test_password_action_validates_and_hashes_for_the_target_account(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.password)
        self.assertNotContains(response, self.member.password)
        self.assertContains(response, 'autocomplete="username" value="member"')
        self.assertContains(response, 'type="password"', count=2)
        self.assertIn("no-store", response["Cache-Control"])
        for first, second in (("weak", "weak"), ("top-secret-123", "mismatch")):
            response = self.client.post(
                self.password, {"new_password1": first, "new_password2": second}
            )
            self.assertIn("new_password2", response.context["form"].errors)
            self.assertNotContains(response, f'value="{first}"')
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password("initial-test-secret"))
        secret = "new-example-secret-273"
        response = self.client.post(
            self.password,
            {
                "username": self.admin.username,
                "new_password1": secret,
                "new_password2": secret,
            },
        )
        self.assertRedirects(response, self.change)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(secret))
        self.assertNotEqual(self.member.password, secret)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.admin.pk))
