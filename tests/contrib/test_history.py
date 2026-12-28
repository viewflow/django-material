from unittest.mock import patch

from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.auth.models import User
from django.db import models, transaction
from django.test import TestCase, override_settings
from django.urls import path

from material.contrib.history import AdminHistoryMixin
from material.urls import DeleteViewMixin, DetailViewMixin, ModelViewset, Site, route


class Contract(models.Model):
    title = models.CharField(max_length=80, unique=True)
    access_code = models.CharField(max_length=80, blank=True)

    def __str__(self):
        return self.title


class Contracts(AdminHistoryMixin, DetailViewMixin, DeleteViewMixin, ModelViewset):
    model = Contract

    def get_queryset(self, request):
        return Contract.objects.exclude(title="Hidden")

    def has_view_permission(self, user, obj=None):
        return user.is_superuser or obj is None or obj.title == "Shared"


class Office(Site):
    contracts_path = route("<int:office>/contracts/", Contracts())


urlpatterns = [path("", Office().urls)]


@override_settings(ROOT_URLCONF=__name__)
class HistoryTests(TestCase):
    root = "/7/contracts/"

    def setUp(self):
        self.editor = User.objects.create_superuser("editor")
        self.reader = User.objects.create_user("reader")
        self.client.force_login(self.editor)
        self.contract = Contract.objects.create(title="Original")
        self.url = f"{self.root}{self.contract.pk}/"

    def test_admin_and_material_entries_share_a_paginated_history(self):
        history = self.url + "history/"
        self.assertContains(self.client.get(history), "No changes yet")
        for view in ["detail/", "change/"]:
            self.assertContains(
                self.client.get(self.url + view), f'data-href="{history}"'
            )
        LogEntry.objects.log_actions(
            user_id=self.reader.pk,
            queryset=[self.contract],
            action_flag=ADDITION,
            change_message="Initial admin entry",
        )
        self.client.post(
            self.url + "change/", {"title": "Renewal", "access_code": "sensitive"}
        )
        log = LogEntry.objects.get(action_flag=CHANGE)
        self.assertTrue(log.action_time)
        self.assertEqual(log.object_id, str(self.contract.pk))
        self.assertIn("access code", log.get_change_message())
        self.assertNotIn("sensitive", log.change_message)
        with patch.object(Contracts.history_view_class, "paginate_by", 1):
            first = self.client.get(history)
            self.assertContains(first, "Renewal")
            self.assertContains(first, "editor")
            self.assertContains(first, "access code")
            self.assertNotContains(first, "sensitive")
            self.assertNotContains(first, "Initial admin entry")
            self.assertContains(first, 'href-template="?page={page}"')
            last = self.client.get(history, {"page": 2})
            self.assertContains(last, "Original")
            self.assertContains(last, "Initial admin entry")
            self.assertContains(last, "reader")

    def test_scope_and_permission_apply_before_reading_history(self):
        hidden = Contract.objects.create(title="Hidden")
        self.assertEqual(
            self.client.get(f"{self.root}{hidden.pk}/history/").status_code, 404
        )
        self.client.post(self.root + "add/", {"title": "Shared"})
        shared = Contract.objects.get(title="Shared")
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(self.url + "history/").status_code, 403)
        self.assertEqual(
            self.client.post(self.url + "change/", {"title": "Denied"}).status_code, 403
        )
        self.assertEqual(self.client.post(self.url + "delete/").status_code, 403)
        page = self.client.get(f"{self.root}{shared.pk}/history/")
        self.assertContains(page, "editor")
        self.assertNotContains(page, f'href="{self.root}{shared.pk}/change/"')
        self.assertEqual(LogEntry.objects.get().action_flag, ADDITION)

    def test_invalid_submission_and_rollback_do_not_log(self):
        self.assertEqual(
            self.client.post(self.root + "add/", {"title": "Original"}).status_code, 200
        )
        self.assertEqual(
            self.client.post(self.url + "change/", {"title": ""}).status_code, 200
        )
        self.assertFalse(LogEntry.objects.exists())
        with transaction.atomic():
            self.client.post(self.url + "change/", {"title": "Draft"})
            self.assertTrue(LogEntry.objects.exists())
            transaction.set_rollback(True)
        self.assertFalse(LogEntry.objects.exists())
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.title, "Original")

    def test_deletions_keep_identity_but_never_expose_a_missing_record(self):
        self.client.get(self.url + "delete/")
        first = Contract.objects.create(title="First")
        second = Contract.objects.create(title="Second")
        selection = {"pk": [first.pk, second.pk]}
        bulk = self.root + "action/delete/"
        self.client.post(bulk, selection)
        self.assertFalse(LogEntry.objects.exists())
        self.assertEqual(self.client.post(self.url + "delete/").status_code, 302)
        self.assertEqual(
            self.client.post(bulk, {**selection, "_confirm": "1"}).status_code, 302
        )
        self.assertCountEqual(
            LogEntry.objects.filter(action_flag=DELETION, user=self.editor).values_list(
                "object_id", "object_repr"
            ),
            [(str(obj.pk), obj.title) for obj in (first, second, self.contract)],
        )
        self.assertEqual(self.client.get(self.url + "history/").status_code, 404)
        Contract.objects.create(pk=self.contract.pk, title="Replacement")
        self.assertContains(self.client.get(self.url + "history/"), "No changes yet")

    def test_failed_delete_rolls_back_its_log_entry(self):
        with patch.object(Contract, "delete", side_effect=RuntimeError("Failed")):
            with self.assertRaisesMessage(RuntimeError, "Failed"):
                self.client.post(self.url + "delete/")
        self.assertFalse(LogEntry.objects.exists())
        self.assertTrue(Contract.objects.exists())
