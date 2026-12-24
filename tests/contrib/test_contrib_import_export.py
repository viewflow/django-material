from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import path

from material.contrib.import_export import ExportViewsetMixin, ImportViewsetMixin
from material.contrib.import_export.views import IMPORT_EXPORT_V4
from material.urls import ModelViewset

# the import format field is "format" in django-import-export 4, "input_format" in 3
FORMAT = {"format": "0"} if IMPORT_EXPORT_V4 else {"input_format": "0"}


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):  # noqa: D101
    def setUp(self):
        self.admin = User.objects.create_superuser("admin", "admin@example.com", "pwd")
        self.assertTrue(self.client.login(username="admin", password="pwd"))

    def test_import_view_renders_instead_of_500(self):
        # ImportView had no form_class, so get_form_class() -> None() raised
        # TypeError: 'NoneType' object is not callable on any GET.
        response = self.client.get("/import/")

        self.assertEqual(response.status_code, 200)

    def test_import_view_imports_uploaded_data(self):
        csv_data = b"username,email\nnewuser,newuser@example.com\n"
        upload = SimpleUploadedFile("users.csv", csv_data, content_type="text/csv")

        response = self.client.post("/import/", {**FORMAT, "import_file": upload})

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(username="newuser").exists())

    def test_import_of_a_wrong_file_shows_the_error(self):
        files = {
            b"username,email\nnew,new@example.com\nadmin,2@example.com\n": "2: ",
            b"\xff\xfe\x00": "The file can&#x27;t be read",
        }
        for content, message in files.items():
            with self.subTest(message=message):
                upload = SimpleUploadedFile("users.csv", content)
                response = self.client.post(
                    "/import/", {**FORMAT, "import_file": upload}
                )

                self.assertContains(response, 'error-text="', html=False)
                self.assertIn("import_file", response.context["form"].errors)
                self.assertFalse(User.objects.filter(username="new").exists())

    def _import(self, username):
        csv_data = f"username,email\n{username},{username}@example.com\n".encode()
        upload = SimpleUploadedFile("users.csv", csv_data, content_type="text/csv")
        return self.client.post("/import/", {**FORMAT, "import_file": upload})

    def test_import_view_requires_login(self):
        # ImportView had neither login_required nor a permission check, an
        # anonymous POST created rows.
        self.client.logout()

        self.assertEqual(self.client.get("/import/").status_code, 302)
        response = self._import("anonymous")

        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])
        self.assertFalse(User.objects.filter(username="anonymous").exists())

    def test_import_view_requires_add_and_change_permission(self):
        nobody = User.objects.create_user("nobody", password="pwd")
        self.client.logout()
        self.assertTrue(self.client.login(username="nobody", password="pwd"))

        self.assertEqual(self.client.get("/import/").status_code, 403)
        self.assertEqual(self._import("sneaky").status_code, 403)
        self.assertFalse(User.objects.filter(username="sneaky").exists())

        # an import can update existing rows, the add permission is not enough
        nobody.user_permissions.add(Permission.objects.get(codename="add_user"))
        self.assertEqual(self._import("sneaky").status_code, 403)
        self.assertFalse(User.objects.filter(username="sneaky").exists())

        nobody.user_permissions.add(Permission.objects.get(codename="change_user"))
        self.assertEqual(self._import("allowed").status_code, 302)
        self.assertTrue(User.objects.filter(username="allowed").exists())

    def test_import_action_hidden_without_permission(self):
        viewer = User.objects.create_user("viewer", password="pwd")
        viewer.user_permissions.add(Permission.objects.get(codename="view_user"))
        self.client.logout()
        self.assertTrue(self.client.login(username="viewer", password="pwd"))

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "/import/")
        self.assertContains(self._as_admin().get("/"), "/import/")

    def _as_admin(self):
        self.client.logout()
        self.assertTrue(self.client.login(username="admin", password="pwd"))
        return self.client

    def test_export_view_requires_view_permission(self):
        # ExportView had no view-level permission check at all, and its
        # bulk action was added unconditionally -- a user denied the list
        # view (has_view_permission False) could still POST export/
        # directly with select_all and download the whole table.
        User.objects.create_user("secret", email="secret@example.com", password="x")
        User.objects.create_user("nobody", password="pwd")
        self.client.logout()
        self.assertTrue(self.client.login(username="nobody", password="pwd"))

        # Confirm nobody is genuinely denied the list view itself.
        self.assertEqual(self.client.get("/").status_code, 403)

        response = self.client.post(
            "/export/", {"file_format": "0", "select_all": "1", "_confirm": "1"}
        )
        self.assertEqual(response.status_code, 403)

    def test_export_view_works_for_a_user_with_view_permission(self):
        # Regression guard: the fix must not lock out legitimate users.
        response = self.client.post(
            "/export/", {"file_format": "0", "select_all": "1", "_confirm": "1"}
        )
        self.assertEqual(response.status_code, 201)

    def test_export_of_all_means_the_found_rows(self):
        User.objects.create_user("bob")
        User.objects.create_user("alice")

        response = self.client.post(
            "/export/?_search=ali",
            {"file_format": "0", "select_all": "1", "_confirm": "1"},
        )

        self.assertContains(response, "alice", status_code=201)
        self.assertNotContains(response, "bob", status_code=201)


class UserViewset(ImportViewsetMixin, ExportViewsetMixin, ModelViewset):
    model = User
    list_search_fields = ["username"]


urlpatterns = [path("", UserViewset().urls)]
