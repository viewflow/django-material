from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings

from demo.forms.forms import BookForm
from demo.forms.models import Book


@override_settings(
    ROOT_URLCONF="demo.urls",
    INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS],
)
class BookTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("editor"))
        self.book = Book.objects.create(title="The coast")
        self.first = self.book.chapters.create(title="Cliffs")
        self.second = self.book.chapters.create(title="Beaches")
        self.other = Book.objects.create(title="The mountains")
        self.peak = self.other.chapters.create(title="Peaks")
        self.other.chapters.create(title="Valleys")
        self.url = f"/forms/book/{self.book.pk}/change/"
        self.data = {
            "title": self.book.title,
            "formset-chapters-INITIAL_FORMS": 2,
            "formset-chapters-TOTAL_FORMS": 2,
            "formset-chapters-0-id": self.first.pk,
            "formset-chapters-0-title": self.first.title,
            "formset-chapters-0-ORDER": 2,
            "formset-chapters-1-id": self.second.pk,
            "formset-chapters-1-title": self.second.title,
            "formset-chapters-1-ORDER": 1,
        }

    def mixed_changes(self):
        return {
            **self.data,
            "title": "The shore",
            "formset-chapters-TOTAL_FORMS": 4,
            "formset-chapters-0-DELETE": "on",
            "formset-chapters-1-title": "Sandy beaches",
            "formset-chapters-1-ORDER": 4,
            "formset-chapters-2-title": "Harbours",
            "formset-chapters-2-ORDER": 3,
            "formset-chapters-3-title": "",
            "formset-chapters-3-ORDER": 1,
        }

    def assert_unchanged(self):
        self.assertEqual(Book.objects.get(pk=self.book.pk).title, "The coast")
        self.assertEqual(
            list(self.book.chapters.values_list("pk", "title")),
            [(self.first.pk, "Cliffs"), (self.second.pk, "Beaches")],
        )
        self.assertEqual(
            list(self.other.chapters.values_list("title", flat=True)),
            ["Peaks", "Valleys"],
        )

    def test_reorder_only_survives_a_fresh_get(self):
        self.assertRedirects(self.client.post(self.url, self.data), "/forms/book/")
        form = self.client.get(self.url).context["form"]
        self.assertEqual(
            [row.instance for row in form.formsets["chapters"]],
            [self.second, self.first],
        )

    def test_save_edits_additions_and_deletions_together(self):
        response = self.client.post(self.url, self.mixed_changes(), follow=True)
        self.assertContains(response, "Harbours · Sandy beaches")
        self.book.refresh_from_db()
        self.assertEqual(self.book.title, "The shore")
        new, edited = self.book.chapters.all()
        self.assertEqual(new.title, "Harbours")
        self.assertEqual(edited.pk, self.second.pk)
        self.assertEqual(edited.title, "Sandy beaches")
        self.assertEqual(
            list(self.other.chapters.values_list("title", flat=True)),
            ["Peaks", "Valleys"],
        )

    def test_commit_false_leaves_the_database_untouched(self):
        form = BookForm(self.mixed_changes(), instance=self.book)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).title, "The shore")
        self.assert_unchanged()

    def test_failure_after_writing_the_order_rolls_back_every_change(self):
        save_order = Book.set_chapter_order

        def fail(book, ids):
            save_order(book, ids)
            raise RuntimeError("Failed after writing the order")

        with patch.object(Book, "set_chapter_order", fail):
            with self.assertRaisesMessage(
                RuntimeError, "Failed after writing the order"
            ):
                self.client.post(self.url, self.mixed_changes())
        self.assert_unchanged()

    def test_chapter_ids_must_belong_to_this_book_and_occur_once(self):
        for changes in (
            {"formset-chapters-0-id": self.peak.pk},
            {"formset-chapters-0-id": self.peak.pk, "formset-chapters-0-DELETE": "on"},
            {"formset-chapters-0-id": self.second.pk},
            {
                "formset-chapters-TOTAL_FORMS": 3,
                "formset-chapters-2-id": self.peak.pk,
                "formset-chapters-2-title": "Peaks",
            },
        ):
            with self.subTest(changes=changes):
                response = self.client.post(self.url, {**self.data, **changes})
                self.assertContains(response, "Reload the book and try again.")
                self.assert_unchanged()

    def test_book_permission_alone_does_not_allow_editing_chapters(self):
        user = User.objects.create_user("reader")
        user.user_permissions.add(
            Permission.objects.get(
                codename="change_book", content_type__app_label="forms"
            )
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assert_unchanged()
