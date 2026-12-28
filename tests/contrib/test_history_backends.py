"""Run with tests.history_settings and the three optional history packages."""

from unittest import SkipTest
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import User
from django.db import models
from django.test import TestCase, override_settings
from django.urls import path

from material.contrib.history import (
    AuditlogHistoryMixin,
    ReversionHistoryMixin,
    SimpleHistoryMixin,
)
from material.urls import ModelViewset, Site

if not apps.is_installed("simple_history"):
    raise SkipTest("Use tests.history_settings for the optional history providers")

import reversion
from auditlog.registry import auditlog
from simple_history.models import HistoricalRecords


class Shipment(models.Model):
    destination = models.CharField(max_length=80)
    instructions = models.CharField(max_length=80)
    snapshots = HistoricalRecords(excluded_fields=["instructions"])

    def __str__(self):
        return f"Shipment {self.pk}"


auditlog.register(Shipment, exclude_fields=["instructions"])
reversion.register(Shipment, exclude=["instructions"])


class Snapshots(SimpleHistoryMixin, ModelViewset):
    model = Shipment


class Revisions(ReversionHistoryMixin, ModelViewset):
    model = Shipment


class AuditTrail(AuditlogHistoryMixin, ModelViewset):
    model = Shipment


site = Site(
    viewsets=[
        Snapshots(app_name="snapshots"),
        Revisions(app_name="revisions"),
        AuditTrail(app_name="trail"),
    ]
)
urlpatterns = [path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class BackendTests(TestCase):
    def test_viewsets_read_existing_events_without_duplicate_writes_or_values(self):
        self.assertFalse(apps.is_installed("django.contrib.admin"))
        self.client.force_login(User.objects.create_superuser("dispatcher"))
        self.assertEqual(
            self.client.post(
                "/snapshots/add/",
                {
                    "destination": "London",
                    "instructions": "not for the journal",
                },
            ).status_code,
            302,
        )
        shipment = Shipment.objects.get()
        prefixes = ["snapshots", "revisions", "trail"]
        for count, prefix in enumerate(prefixes, start=2):
            with self.subTest(prefix=prefix):
                url = f"/{prefix}/{shipment.pk}/"
                self.assertEqual(
                    self.client.post(
                        url + "change/",
                        {
                            "destination": prefix,
                            "instructions": "new private note",
                        },
                    ).status_code,
                    302,
                )
                with patch.object(Snapshots.history_view_class, "paginate_by", 1):
                    page = self.client.get(url + "history/")
                self.assertContains(page, "dispatcher")
                self.assertContains(page, "Destination")
                self.assertNotContains(page, "London")
                self.assertNotContains(page, "new private note")
                self.assertNotContains(page, "instructions")
                self.assertEqual(page.context["paginator"].count, count)

        self.client.force_login(User.objects.create_user("outsider"))
        for prefix in prefixes:
            self.assertEqual(
                self.client.get(f"/{prefix}/{shipment.pk}/history/").status_code, 403
            )
