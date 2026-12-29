from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings
from django.utils import timezone

from demo.forms.forms import AgendaForm
from demo.forms.models import Agenda
from demo.forms.viewset import AgendaViewset


@override_settings(
    ROOT_URLCONF="demo.urls",
    INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS],
)
class AgendaTests(TestCase):
    bulk_url = "/forms/agenda/action/reschedule/"

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("editor"))
        self.agenda = Agenda.objects.create(meeting="Weekly planning")
        self.first = self.agenda.topics.create(subject="Review backlog", minutes=10)
        self.second = self.agenda.topics.create(subject="Assign tasks", minutes=15)
        self.other = Agenda.objects.create(meeting="Retrospective")
        self.retro_topic = self.other.topics.create(
            subject="What went well", minutes=10
        )
        self.other.topics.create(subject="What to improve", minutes=15)
        self.url = f"/forms/agenda/{self.agenda.pk}/change/"
        self.data = {
            "meeting": self.agenda.meeting,
            "formset-topics-INITIAL_FORMS": 2,
            "formset-topics-TOTAL_FORMS": 2,
            "formset-topics-0-id": self.first.pk,
            "formset-topics-0-subject": self.first.subject,
            "formset-topics-0-minutes": 10,
            "formset-topics-0-ORDER": 2,
            "formset-topics-1-id": self.second.pk,
            "formset-topics-1-subject": self.second.subject,
            "formset-topics-1-minutes": 15,
            "formset-topics-1-ORDER": 1,
        }

    def login_agenda_editor(self):
        editor = User.objects.create_user("planner", is_staff=True)
        editor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="forms",
                codename__in=[
                    "view_agenda",
                    "change_agenda",
                    "add_topic",
                    "view_topic",
                    "change_topic",
                    "delete_topic",
                ],
            )
        )
        self.client.force_login(editor)
        return editor

    def mixed_changes(self):
        return {
            **self.data,
            "meeting": "Team planning",
            "formset-topics-TOTAL_FORMS": 4,
            "formset-topics-0-DELETE": "on",
            "formset-topics-1-subject": "Assign owners",
            "formset-topics-1-ORDER": 4,
            "formset-topics-2-subject": "Discuss proposals",
            "formset-topics-2-minutes": 20,
            "formset-topics-2-ORDER": 3,
            "formset-topics-3-subject": "",
            "formset-topics-3-ORDER": 1,
        }

    def assert_unchanged(self):
        self.assertEqual(
            Agenda.objects.get(pk=self.agenda.pk).meeting, "Weekly planning"
        )
        self.assertEqual(
            list(self.agenda.topics.values_list("pk", "subject")),
            [(self.first.pk, "Review backlog"), (self.second.pk, "Assign tasks")],
        )
        self.assertEqual(
            list(self.other.topics.values_list("subject", flat=True)),
            ["What went well", "What to improve"],
        )

    def test_chart_requires_view_access_and_tracks_the_current_state(self):
        chart = "/forms/agenda/chart/"
        record = f"/forms/agenda/{self.agenda.pk}/chart/"
        listing = self.client.get("/forms/agenda/")
        self.assertContains(listing, f'data-href="{chart}"')
        self.assertNotContains(listing, "dagre.min.js")
        self.assertContains(self.client.get(self.url), f'data-href="{record}"')
        response = self.client.get(chart)
        self.assertContains(response, "dagre.min.js", count=1)
        self.assertNotContains(response, 'aria-current="step"')
        self.assertContains(response, "Reopen review", count=2)
        self.client.post(f"/forms/agenda/{self.agenda.pk}/transition/approve/")
        page = self.client.get(record)
        self.assertContains(page, "<strong>Approved</strong> · Current state")
        self.assertContains(page, f'href="{self.url}"')
        user = User.objects.create_user("viewer", is_staff=True)
        self.client.force_login(user)
        for endpoint in (chart, record):
            self.assertEqual(self.client.get(endpoint).status_code, 403)
        user.user_permissions.add(
            *Permission.objects.filter(codename__in=["view_agenda", "view_topic"])
        )
        for endpoint in (chart, record):
            self.assertEqual(self.client.get(endpoint).status_code, 200)

    def test_review_actions_follow_the_saved_agenda_state(self):
        base = f"/forms/agenda/{self.agenda.pk}/transition/"
        approve, reject, reopen = (
            base + slug + "/" for slug in ("approve", "reject", "reopen")
        )
        page = self.client.get(self.url)
        self.assertContains(page, f'data-href="{approve}"')
        self.assertContains(page, f'data-href="{reject}"')
        self.assertNotContains(page, reopen)
        self.assertContains(self.client.post(reject), "This field is required.")
        note = "Add time for questions"
        response = self.client.post(reject, {"review_note": note, "status": "approved"})
        self.assertRedirects(response, "/forms/agenda/")
        self.agenda.refresh_from_db()
        self.assertEqual(self.agenda.status, Agenda.Status.REJECTED)
        self.assertEqual(self.agenda.review_note, note)
        page = self.client.get(self.url)
        self.assertContains(page, note)
        self.assertContains(page, f'data-href="{reopen}"')
        self.assertNotContains(page, approve)
        self.assertEqual(self.client.post(approve).status_code, 403)
        self.assertEqual(LogEntry.objects.count(), 1)
        self.assertContains(self.client.get(reopen), note)
        self.assertRedirects(self.client.post(reopen), "/forms/agenda/")
        self.assertIn(
            "requested changes", LogEntry.objects.latest("pk").get_change_message()
        )
        self.assertRedirects(self.client.post(approve), "/forms/agenda/")
        self.agenda.refresh_from_db()
        self.assertEqual(self.agenda.status, Agenda.Status.APPROVED)
        self.assertEqual(self.agenda.review_note, "")
        self.assertEqual(LogEntry.objects.count(), 3)

    def test_history_records_saved_topic_keys_and_fields_without_contents(self):
        self.assertRedirects(
            self.client.post(self.url, self.mixed_changes()), "/forms/agenda/"
        )
        log = LogEntry.objects.get()
        self.assertEqual(log.action_flag, CHANGE)
        self.assertEqual(log.user.username, "editor")
        self.assertEqual(log.object_repr, "Team planning")
        self.assertNotIn("Assign owners", log.change_message)
        self.assertNotIn("Discuss proposals", log.change_message)
        added = self.agenda.topics.get(subject="Discuss proposals")
        page = self.client.get(f"/forms/agenda/{self.agenda.pk}/history/")
        for text in [
            "editor",
            "meeting",
            "subject",
            f"Deleted topic “#{self.first.pk}”",
            f"topic “#{self.second.pk}”",
            f"Added topic “#{added.pk}”",
        ]:
            self.assertContains(page, text)

    def test_editor_can_update_topics_but_cannot_copy_the_agenda(self):
        self.login_agenda_editor()
        page = self.client.get(self.url)
        self.assertContains(page, 'data-submit-name="_continue"')
        self.assertNotContains(page, 'data-submit-name="_saveasnew"')
        self.assertNotContains(page, 'data-submit-name="_addanother"')
        data = self.mixed_changes()
        before = Agenda.objects.count()
        response = self.client.post(self.url, {**data, "_saveasnew": "1"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Agenda.objects.count(), before)
        self.assert_unchanged()
        self.assertRedirects(self.client.post(self.url, data), "/forms/agenda/")
        self.assertEqual(
            list(self.agenda.topics.values_list("subject", flat=True)),
            ["Discuss proposals", "Assign owners"],
        )

    def test_save_as_new_starts_its_own_history(self):
        self.client.post(self.url, {**self.data, "_saveasnew": "1"})
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action_flag, ADDITION)
        self.assertNotEqual(entry.object_id, str(self.agenda.pk))
        self.assertEqual(entry.get_change_message().count("Added topic"), 2)

    def test_reschedule_logs_only_the_confirmed_action(self):
        url = f"/forms/agenda/{self.agenda.pk}/reschedule/"
        self.client.get(url)
        self.client.post(url, {"new_start": ""})
        self.assertFalse(LogEntry.objects.exists())
        self.client.post(url, {"new_start": "2028-03-04T11:00"})
        self.assertIn("starts at", LogEntry.objects.get().get_change_message())

    def test_menu_count_matches_upcoming_filter_after_rescheduling(self):
        now = timezone.localtime()
        Agenda.objects.exclude(pk=self.agenda.pk).update(
            starts_at=now - timedelta(days=1)
        )
        listing = self.client.get("/forms/agenda/")
        self.assertFalse(listing.context["view"].filterset.form.has_changed())
        self.assertContains(listing, '<material-badge slot="badge" value="0">')

        response = self.client.post(
            f"/forms/agenda/{self.agenda.pk}/reschedule/",
            {"new_start": (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")},
            follow=True,
        )
        self.assertContains(response, '<material-badge slot="badge" value="1">')
        filtered = self.client.get("/forms/agenda/", {"upcoming": "on"})
        self.assertEqual(list(filtered.context["object_list"]), [self.agenda])
        self.assertContains(
            self.client.get("/forms/"), '<material-badge slot="badge" value="1">'
        )

    def test_reorder_only_survives_a_fresh_get(self):
        self.assertRedirects(self.client.post(self.url, self.data), "/forms/agenda/")
        form = self.client.get(self.url).context["form"]
        self.assertEqual(
            [row.instance for row in form.formsets["topics"]],
            [self.second, self.first],
        )

    def test_reschedule_checked_meetings_preserves_intervals_and_saved_edits(self):
        start = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0)
        gap = timedelta(minutes=90)
        self.agenda.starts_at = start + gap
        self.agenda.save()
        self.other.starts_at = start
        self.other.save()
        skipped = Agenda.objects.create(meeting="Lunch", starts_at=start)
        data = {"pk": [self.agenda.pk, self.other.pk]}
        preview = self.client.post(self.bulk_url, data)
        self.assertContains(preview, "Move 2 meetings")
        self.assertContains(preview, "<strong>Retrospective</strong>")
        self.assertContains(preview, 'name="pk"', count=2)
        data.update(_confirm="1", new_start="not a date")
        invalid = self.client.post(self.bulk_url, data)
        self.assertContains(invalid, "Enter a valid date/time.")
        self.assertContains(invalid, 'name="pk"', count=2)
        data.update(new_start="9999-12-31T23:30Z")
        self.assertContains(
            self.client.post(self.bulk_url, data), "Choose an earlier start time"
        )
        self.agenda.refresh_from_db()
        self.assertEqual(self.agenda.starts_at, start + gap)

        new_start = start + timedelta(hours=2)
        data.update(new_start=new_start.isoformat(), meeting="Pending edits")
        self.assertRedirects(self.client.post(self.bulk_url, data), "/forms/agenda/")
        self.agenda.refresh_from_db()
        self.other.refresh_from_db()
        skipped.refresh_from_db()
        self.assertEqual(self.other.starts_at, new_start)
        self.assertEqual(self.agenda.starts_at, new_start + gap)
        self.assertEqual(skipped.starts_at, start)
        self.assert_unchanged()

    def test_reschedule_all_uses_the_filter_and_returns_to_it(self):
        start = timezone.now() + timedelta(days=2)
        Agenda.objects.all().update(starts_at=start)
        past = start - timedelta(days=4)
        Agenda.objects.filter(pk=self.other.pk).update(starts_at=past)
        url = self.bulk_url + "?upcoming=on"
        data = {"select_all": "1"}
        preview = self.client.post(url, data)
        self.assertContains(preview, 'name="select_all" value="1"')
        self.assertNotContains(preview, "Retrospective")
        new_start = start + timedelta(hours=1)
        data.update(
            _confirm="1", new_start=new_start.isoformat(), _list_query="upcoming=on"
        )
        self.assertRedirects(self.client.post(url, data), "/forms/agenda/?upcoming=on")
        self.other.refresh_from_db()
        self.assertEqual(self.other.starts_at, past)
        self.assertFalse(
            Agenda.objects.exclude(pk=self.other.pk)
            .exclude(starts_at=new_start)
            .exists()
        )

    def test_revoking_topic_access_after_preview_blocks_filtered_rescheduling(self):
        editor = self.login_agenda_editor()
        future = timezone.now() + timedelta(days=2)
        Agenda.objects.filter(pk=self.agenda.pk).update(starts_at=future)
        url = self.bulk_url + "?upcoming=on"
        data = {"select_all": "1"}
        preview = self.client.post(url, data)
        self.assertContains(preview, "Weekly planning")
        self.assertNotContains(preview, "Retrospective")

        editor.user_permissions.remove(
            Permission.objects.get(
                content_type__app_label="forms", codename="change_topic"
            )
        )
        self.assertNotContains(self.client.get("/forms/agenda/"), self.bulk_url)
        data.update(_confirm="1", new_start=(future + timedelta(hours=1)).isoformat())
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.agenda.refresh_from_db()
        self.assertEqual(self.agenda.starts_at, future)
        self.assertFalse(LogEntry.objects.exists())

    def test_cannot_move_a_group_without_start_times_or_an_empty_selection(self):
        data = {"_confirm": "1", "new_start": "2027-04-07T11:30"}
        for selection in ({}, {"pk": "bad"}, {"pk": self.other.pk, "select_all": "1"}):
            response = self.client.post(self.bulk_url, {**selection, **data})
            self.assertEqual(response.status_code, 403)
        response = self.client.post(
            self.bulk_url, {**data, "pk": [self.agenda.pk, self.other.pk]}
        )
        self.assertContains(response, "Set a start time for each meeting")
        self.assertNotContains(response, 'name="_confirm"')
        self.agenda.refresh_from_db()
        self.assertIsNone(self.agenda.starts_at)

    def test_lost_permission_blocks_the_whole_selection_and_the_single_action(self):
        start = timezone.now()
        Agenda.objects.all().update(starts_at=start)
        data = {"pk": [self.agenda.pk, self.other.pk]}
        self.assertContains(self.client.post(self.bulk_url, data), "Move 2 meetings")
        with patch.object(
            AgendaViewset,
            "can_reschedule",
            lambda viewset, user, obj=None: obj != self.other,
        ):
            self.assertEqual(self.client.post(self.bulk_url, data).status_code, 403)
            data.update(_confirm="1", new_start="2027-04-07T11:30")
            for url in (self.bulk_url, f"/forms/agenda/{self.other.pk}/reschedule/"):
                self.assertEqual(self.client.post(url, data).status_code, 403)
            self.assertFalse(Agenda.objects.exclude(starts_at=start).exists())

    def test_save_edits_additions_and_deletions_together(self):
        response = self.client.post(self.url, self.mixed_changes(), follow=True)
        self.assertContains(response, "Discuss proposals")
        self.agenda.refresh_from_db()
        self.assertEqual(self.agenda.meeting, "Team planning")
        new, edited = self.agenda.topics.all()
        self.assertEqual(new.subject, "Discuss proposals")
        self.assertEqual(edited.pk, self.second.pk)
        self.assertEqual(edited.subject, "Assign owners")
        self.assertEqual(
            list(self.other.topics.values_list("subject", flat=True)),
            ["What went well", "What to improve"],
        )

    def test_commit_false_leaves_the_database_untouched(self):
        form = AgendaForm(self.mixed_changes(), instance=self.agenda)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).meeting, "Team planning")
        self.assert_unchanged()

    def test_failure_after_writing_the_order_rolls_back_every_change(self):
        save_order = Agenda.set_topic_order

        def fail(agenda, ids):
            save_order(agenda, ids)
            raise RuntimeError("Failed after writing the order")

        with patch.object(Agenda, "set_topic_order", fail):
            with self.assertRaisesMessage(
                RuntimeError, "Failed after writing the order"
            ):
                self.client.post(self.url, self.mixed_changes())
        self.assert_unchanged()

    def test_topic_ids_must_belong_to_this_agenda_and_occur_once(self):
        for changes in (
            {"formset-topics-0-id": self.retro_topic.pk},
            {
                "formset-topics-0-id": self.retro_topic.pk,
                "formset-topics-0-DELETE": "on",
            },
            {"formset-topics-0-id": self.second.pk},
            {
                "formset-topics-TOTAL_FORMS": 3,
                "formset-topics-2-id": self.retro_topic.pk,
                "formset-topics-2-subject": "What went well",
                "formset-topics-2-minutes": 10,
            },
        ):
            with self.subTest(changes=changes):
                response = self.client.post(self.url, {**self.data, **changes})
                self.assertContains(response, "Reload the agenda and try again.")
                self.assert_unchanged()

    def test_agenda_permission_alone_does_not_allow_editing_topics(self):
        user = User.objects.create_user("reader")
        user.user_permissions.add(
            Permission.objects.get(
                codename="change_agenda", content_type__app_label="forms"
            )
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assert_unchanged()
