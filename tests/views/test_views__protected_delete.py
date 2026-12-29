from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.db import models
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.urls import path

from material.urls import DeleteViewMixin, ModelViewset, ReadonlyModelViewset, Site


class Folder(models.Model):
    name = models.CharField(max_length=50)
    parent = models.ForeignKey("self", models.CASCADE, null=True)

    def __str__(self):
        return self.name


class Document(models.Model):
    name = models.CharField(max_length=50)
    folder = models.ForeignKey(Folder, models.CASCADE, null=True)
    source = models.ForeignKey(Folder, models.PROTECT, null=True, related_name="+")
    target = models.ForeignKey(Folder, models.RESTRICT, null=True, related_name="+")

    def __str__(self):
        return self.name


class Attachment(models.Model):
    document = models.ForeignKey(Document, models.CASCADE)
    name = models.CharField(max_length=50)

    def __str__(self):
        return self.name


class FolderViewset(DeleteViewMixin, ModelViewset):
    model = Folder
    list_search_fields = ["name"]

    def has_view_permission(self, user, obj=None):
        return obj is None or obj.name != "Private"

    def has_delete_permission(self, user, obj=None):
        return obj is None or obj.name != "Locked"


class DocumentViewset(ReadonlyModelViewset):
    model = Document

    def get_queryset(self, request):
        return Document.objects.exclude(name="Out of scope")

    def has_view_permission(self, user, obj=None):
        return obj is None or obj.name != "Confidential"


site = Site(title="Files", viewsets=[FolderViewset(), DocumentViewset()])
urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class ProtectedDeleteTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("admin"))
        self.folder = Folder.objects.create(name="Archive")
        self.other = Folder.objects.create(name="Drafts")
        self.single = f"/folder/{self.folder.pk}/delete/"
        self.bulk = "/folder/action/delete/"
        self.selected = {"pk": [self.folder.pk, self.other.pk]}

    def assertBlocked(self, response):
        self.assertContains(response, "Cannot delete")
        self.assertNotContains(response, "will be deleted")
        self.assertNotContains(response, '<material-button icon="delete"')
        self.assertContains(response, ">Cancel</material-button>")
        self.assertFalse(list(get_messages(response.wsgi_request)))
        self.assertEqual(Folder.objects.count(), 2)

    def test_edit_menu_requires_view_and_delete_access_to_this_folder(self):
        for name in ("Locked", "Private"):
            with self.subTest(name=name):
                self.folder.name = name
                self.folder.save()
                response = self.client.get(f"/folder/{self.folder.pk}/change/")
                self.assertNotContains(response, f'data-href="{self.single}"')
                self.assertEqual(self.client.post(self.single).status_code, 403)
                self.assertTrue(Folder.objects.filter(pk=self.folder.pk).exists())

    def test_edit_menu_allows_delete_access_granted_only_for_this_folder(self):
        with patch.object(
            FolderViewset,
            "has_delete_permission",
            lambda viewset, user, obj=None: obj == self.folder,
        ):
            response = self.client.get(f"/folder/{self.folder.pk}/change/")
            self.assertContains(response, f'data-href="{self.single}"')
            self.assertEqual(self.client.post(self.single).status_code, 302)
            self.assertFalse(Folder.objects.filter(pk=self.folder.pk).exists())

    def test_preview_lists_protected_objects_and_links(self):
        doc = Document.objects.create(source=self.folder, name="A & B")
        Document.objects.create(source=self.folder, name="Second")
        for response in (
            self.client.get(self.single),
            self.client.post(self.bulk, self.selected),
            self.client.post(self.bulk, {"select_all": "1"}),
        ):
            self.assertBlocked(response)
            self.assertContains(response, "Documents")
            self.assertContains(response, "A &amp; B")
            self.assertContains(response, "Second")
            self.assertContains(response, f'href="/document/{doc.pk}/detail/"')

    def test_hidden_dependencies_still_block_deletion(self):
        for name in ("Out of scope", "Confidential"):
            Document.objects.create(source=self.folder, name=name)
        response = self.client.get(self.single)
        self.assertBlocked(response)
        self.assertNotContains(response, "Out of scope")
        self.assertNotContains(response, "Confidential")
        self.assertNotContains(response, 'href="/document/')

    def test_protection_added_after_preview_blocks_confirmation(self):
        self.assertContains(self.client.get(self.single), 'icon="delete"')
        self.assertContains(
            self.client.post(self.bulk, self.selected), 'name="_confirm"'
        )
        Document.objects.create(source=self.folder, name="New document")
        for response in (
            self.client.post(self.single),
            self.client.post(self.bulk, {**self.selected, "_confirm": "1"}),
            self.client.post(self.bulk, {"select_all": "1", "_confirm": "1"}),
        ):
            self.assertBlocked(response)
            self.assertContains(response, "New document")

    def test_restrict_and_filtered_select_all(self):
        Document.objects.create(target=self.folder, name="Reference")
        url = self.bulk + "?_search=Archive"
        for response in (
            self.client.get(self.single),
            self.client.post(self.single),
            self.client.post(url, {"select_all": "1"}),
            self.client.post(url, {"select_all": "1", "_confirm": "1"}),
        ):
            self.assertBlocked(response)
            self.assertContains(response, "Reference")

        url = self.bulk + "?_search=Drafts"
        self.assertContains(
            self.client.post(url, {"select_all": "1"}), 'name="_confirm"'
        )
        response = self.client.post(url, {"select_all": "1", "_confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Folder.objects.get(), self.folder)

    def test_http_delete_is_also_blocked_until_the_reference_is_removed(self):
        doc = Document.objects.create(source=self.folder, name="Required")
        response = self.client.delete(self.single)
        self.assertBlocked(response)
        self.assertContains(response, "Required")
        doc.delete()
        self.assertEqual(self.client.delete(self.single).status_code, 302)
        self.assertEqual(Folder.objects.get(), self.other)

    def test_restricted_document_can_be_deleted_in_the_same_cascade(self):
        Document.objects.create(folder=self.other, target=self.folder, name="Shared")
        self.assertBlocked(self.client.get(self.single))
        self.assertContains(
            self.client.post(self.bulk, self.selected), 'name="_confirm"'
        )
        response = self.client.post(self.bulk, {**self.selected, "_confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Folder.objects.exists())
        self.assertFalse(Document.objects.exists())

    def test_summary_includes_fast_deletes_for_filtered_results(self):
        doc = Document.objects.create(folder=self.folder, name="Invoice")
        secret = Document.objects.create(folder=self.folder, name="Confidential")
        Attachment.objects.create(document=doc, name="Scan")
        other = Document.objects.create(folder=self.other, name="Unselected")
        url = self.bulk + "?_search=Archive"
        for response in (
            self.client.get(self.single),
            self.client.post(self.bulk, {"pk": [self.folder.pk]}),
            self.client.post(url, {"select_all": "1"}),
        ):
            self.assertContains(response, "Folders (1)")
            self.assertContains(response, "Documents (2)")
            self.assertContains(response, "Attachments (1)")
            self.assertContains(response, f'href="/document/{doc.pk}/detail/"')
            self.assertContains(response, "Invoice")
            self.assertContains(response, "Scan")
            self.assertNotContains(response, "Confidential")
            self.assertNotContains(response, f'href="/document/{secret.pk}/detail/"')
            self.assertNotContains(response, "Unselected")
        response = self.client.post(url, {"select_all": "1", "_confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Document.objects.get(), other)
        self.assertFalse(Attachment.objects.exists())

    @patch.object(FolderViewset, "delete_confirmation_max_display", 3)
    def test_limit_is_shared_by_all_models_and_applies_to_protection(self):
        Document.objects.bulk_create(
            Document(folder=self.folder, name=f"Invoice {i}") for i in range(1200)
        )
        response = self.client.post(self.bulk, self.selected)
        self.assertContains(response, "Documents (1200)")
        self.assertContains(response, "Invoice ", count=1)
        self.assertContains(response, "…")
        Document.objects.update(source=self.folder)
        response = self.client.get(self.single)
        self.assertBlocked(response)
        self.assertContains(response, "Documents (1200)")
        self.assertContains(response, "Invoice ", count=3)

    @patch.object(FolderViewset, "delete_confirmation_max_display", 1)
    def test_related_permission_changes_after_preview_beyond_the_name_limit(self):
        locked = Document.objects.create(folder=self.folder, name="Final")
        Document.objects.create(folder=self.other, name="Draft")
        self.assertContains(self.client.get(self.single), "Documents (1)")
        self.assertContains(
            self.client.post(self.bulk, self.selected), 'name="_confirm"'
        )
        with patch.object(
            DocumentViewset,
            "has_delete_permission",
            lambda self, user, obj=None: obj != locked,
            create=True,
        ):
            for response in (
                self.client.get(self.single),
                self.client.post(self.single),
                self.client.delete(self.single),
                self.client.post(self.bulk, self.selected),
                self.client.post(self.bulk, {**self.selected, "_confirm": "1"}),
                self.client.post(self.bulk, {"select_all": "1", "_confirm": "1"}),
            ):
                self.assertBlocked(response)
                self.assertContains(response, "permission")
        self.assertEqual(Document.objects.count(), 2)

    def test_cascade_outside_related_queryset_is_blocked(self):
        Document.objects.create(folder=self.folder, name="Out of scope")
        for response in (self.client.get(self.single), self.client.post(self.single)):
            self.assertBlocked(response)
            self.assertNotContains(response, "Out of scope")
            self.assertNotContains(response, 'href="/document/')

    def test_hidden_root_name_is_not_shown_in_the_page_title_or_in_bulk(self):
        self.folder.name = "Private"
        self.folder.save()
        self.assertEqual(self.client.get(self.single).status_code, 403)
        response = self.client.post(self.bulk, self.selected)
        self.assertContains(response, "Folders (2)")
        self.assertNotContains(response, "Private")

    def test_missing_or_ambiguous_selection_cannot_delete_everything(self):
        for selection in (
            {},
            {"select_all": "0"},
            {"select_all": "1", "pk": [self.folder.pk]},
        ):
            response = self.client.post(self.bulk, {**selection, "_confirm": "1"})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(Folder.objects.count(), 2)

    def test_child_of_same_model_is_not_part_of_the_checked_selection(self):
        self.other.parent = self.folder
        self.other.name = "Locked"
        self.other.save()
        self.assertBlocked(self.client.get(self.single))
        self.assertBlocked(self.client.post(self.single))
        self.assertBlocked(
            self.client.post(self.bulk, {"pk": [self.folder.pk], "_confirm": "1"})
        )

    def test_unregistered_records_follow_parent_but_names_require_view_permission(self):
        doc = Document.objects.create(folder=self.folder, name="Report")
        Attachment.objects.create(document=doc, name="Internal data")
        self.client.force_login(User.objects.create_user("editor"))
        # No delete action for documents, so their Django permission is required.
        self.assertBlocked(self.client.get(self.single))
        with patch.object(
            DocumentViewset, "has_delete_permission", return_value=True, create=True
        ):
            response = self.client.get(self.single)
            self.assertContains(response, "Attachments (1)")
            self.assertNotContains(response, "Internal data")
            self.assertEqual(self.client.post(self.single).status_code, 302)
            self.assertFalse(Attachment.objects.exists())

    def test_late_failure_rolls_back_custom_delete(self):
        doc = Document.objects.create(folder=self.folder, name="Report")

        def delete(folder):
            Document.objects.filter(pk=doc.pk).delete()
            raise ProtectedError("Still referenced", {doc})

        with patch.object(Folder, "delete", delete):
            response = self.client.post(self.single)
        self.assertBlocked(response)
        self.assertContains(response, "Report")
        self.assertEqual(Document.objects.get(), doc)
