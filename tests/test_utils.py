from django.contrib.auth.models import User, Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from material import utils


class Test(TestCase):  # noqa: D101
    def test_get_object_data_hides_user_password(self):
        user = User.objects.create_user("john", password="secret")

        names = [field.name for field, _, _ in utils.get_object_data(user)]

        self.assertIn("username", names)
        self.assertNotIn("password", names)
        selected = utils.get_object_data(user, ("username", "password"))
        self.assertEqual([field.name for field, _, _ in selected], ["username"])

    def test_first_not_default(self):
        self.assertIsNone(utils.first_not_default(*[]))

        self.assertEqual(1, utils.first_not_default(*[1, utils.DEFAULT]))

        self.assertEqual(2, utils.first_not_default(*[utils.DEFAULT, 2]))

        self.assertEqual(
            utils.DEFAULT,
            utils.first_not_default(*[utils.DEFAULT, utils.DEFAULT]),
        )

    def test_camel_case_to_underscore(self):
        self.assertEqual("", utils.camel_case_to_underscore(""))
        self.assertEqual("test_sample", utils.camel_case_to_underscore("TestSample"))
        self.assertEqual("t_sample", utils.camel_case_to_underscore("TSample"))
        self.assertEqual("ts", utils.camel_case_to_underscore("TS"))

    def test_camel_case_to_title(self):
        self.assertEqual("", utils.camel_case_to_title(""))
        self.assertEqual("Test sample", utils.camel_case_to_title("TestSample"))
        self.assertEqual("T sample", utils.camel_case_to_title("TSample"))
        self.assertEqual("Ts", utils.camel_case_to_title("TS"))

    def test_has_object_perm(self):
        user = user = User.objects.create_user(
            username="user", email="test@example.com", password="test"
        )

        group_content_type = ContentType.objects.get_for_model(Group)
        view_permission = Permission.objects.get(
            content_type=group_content_type, codename="view_group"
        )
        change_permission = Permission.objects.get(
            content_type=group_content_type, codename="change_group"
        )

        user.user_permissions.add(view_permission, change_permission)
        user.save()

        self.assertTrue(utils.has_object_perm(user, "view", Group))
        self.assertTrue(utils.has_object_perm(user, "change", Group))
        self.assertFalse(utils.has_object_perm(user, "delete", Group))

    def test_strip_suffixes(self):
        self.assertEqual("", utils.strip_suffixes("", []))
        self.assertEqual("", utils.strip_suffixes("", ["Sample"]))
        self.assertEqual("Test", utils.strip_suffixes("TestSample", ["Sample"]))
        self.assertEqual("Test", utils.strip_suffixes("TestSample", ["Test", "Sample"]))

    def test_icon(self):
        self.assertHTMLEqual(
            str(utils.Icon("check", class_="my-class")),
            '<span class="material-symbols-outlined my-class" aria-hidden="true">check</span>',
        )
        self.assertHTMLEqual(
            str(utils.Icon("check", label='"Yes"')),
            '<span class="material-symbols-outlined" role="img" aria-label="&quot;Yes&quot;">check</span>',
        )

    def test_get_object_data_shows_icons_for_booleans(self):
        user = User.objects.create_user("john", is_staff=True)

        data = {
            field.name: str(value) for field, _, value in utils.get_object_data(user)
        }

        self.assertIn(">check</span> Yes", data["is_staff"])
        self.assertIn(">close</span> No", data["is_superuser"])

    def test_list_path_components(self):
        path1 = "/prefix/<str:pk>"
        expected_result1 = ["pk"]
        self.assertEqual(utils.list_path_components(path1), expected_result1)

        # Test with multiple path parameters
        path2 = "<str:pk>/<int:id>"
        expected_result2 = ["pk", "id"]
        self.assertEqual(utils.list_path_components(path2), expected_result2)

        # Test with no path parameters
        path3 = "/prefix/"
        expected_result3 = []
        self.assertEqual(utils.list_path_components(path3), expected_result3)
