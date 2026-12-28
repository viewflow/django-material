from django.conf import settings
from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.contrib.auth.models import Group, User
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import path

from demo.branding.sites import DemoSite
from demo.forms.models import Agenda
from material.contrib.history import AdminHistoryMixin
from material.urls import (
    Application,
    DetailViewMixin,
    ModelViewset,
    Site,
    Viewset,
    menu_path,
    route,
)


class Meetings(AdminHistoryMixin, DetailViewMixin, ModelViewset):
    model = Agenda
    title = "Meetings"

    def get_queryset(self, request):
        return Agenda.objects.exclude(meeting="Archived")

    def has_view_permission(self, user, obj=None):
        return user.is_staff and (obj is None or obj.meeting != "Confidential")


class Teams(AdminHistoryMixin, ModelViewset):
    model = Group


def home(request, **kwargs):
    return HttpResponse("Custom home")


class Planning(Application):
    title = "Planning"
    app_name = "work"
    viewsets = [Meetings(), Teams()]
    calendar_path = menu_path("calendar/", home, name="calendar")


class Offices(Viewset):
    app_name = "offices"
    office_path = route(
        "<int:office>/", DemoSite(app_name="office", viewsets=[Planning()])
    )


class CustomSite(Site):
    index_path = path("", home, name="index")


urlpatterns = [
    path("office/", Offices().urls),
    path(
        "central/",
        DemoSite(
            app_name="central", viewsets=[Planning(permission="forms.change_agenda")]
        ).urls,
    ),
    path("default/", Site(app_name="default", viewsets=[Meetings()]).urls),
    path("custom/", CustomSite(app_name="custom").urls),
]


@override_settings(
    ROOT_URLCONF=__name__, INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS]
)
class IndexTests(TestCase):
    def setUp(self):
        self.editor = User.objects.create_superuser("editor")
        self.reader = User.objects.create_user("reader")
        self.client.force_login(self.editor)

    def test_nested_and_standalone_sites_build_their_own_links(self):
        for prefix in ("/office/7/", "/central/"):
            with self.subTest(prefix=prefix):
                page = self.client.get(prefix)
                self.assertInHTML(
                    f'<material-navigation-item icon="home" label="Home" href="{prefix}" active></material-navigation-item>',
                    page.content.decode(),
                )
                for target in ("work/", "work/agenda/", "work/calendar/"):
                    self.assertContains(page, f'href="{prefix}{target}"')
                self.assertNotContains(page, "Recent actions")
                page = self.client.get(prefix, {"_search": "AGENDA plan"})
                self.assertContains(page, 'label="Meetings"')
                self.assertNotContains(page, "Calendar")

    def test_application_and_model_permissions_are_independent(self):
        self.client.force_login(self.reader)
        page = self.client.get("/office/2/")
        self.assertContains(page, "Calendar")
        self.assertNotContains(page, "Meetings")
        self.assertNotContains(self.client.get("/central/"), "Planning")

    def test_recent_objects_use_current_labels_and_access_and_only_my_edits(self):
        def edit(title, user=None):
            obj = Agenda.objects.create(meeting=title)
            LogEntry.objects.log_actions(
                user_id=(user or self.editor).pk, queryset=[obj], action_flag=CHANGE
            )
            return obj

        meeting = edit("Original")
        second = edit("Second")
        LogEntry.objects.log_actions(
            user_id=self.editor.pk, queryset=[meeting], action_flag=CHANGE
        )
        meeting.meeting = "Renamed"
        meeting.save()
        edit("Archived")
        edit("Confidential")
        edit("Another editor", self.reader)
        edit("Gone").delete()
        removed = edit("Removed")
        LogEntry.objects.log_actions(
            user_id=self.reader.pk, queryset=[removed], action_flag=DELETION
        )
        pk = removed.pk
        removed.delete()
        Agenda.objects.create(pk=pk, meeting="Replacement")

        page = self.client.get("/office/7/")
        self.assertEqual(
            [obj for _, obj, _, _ in page.context["recent"]], [meeting, second]
        )
        self.assertContains(
            page, f'href="/office/7/work/agenda/{meeting.pk}/detail/"', count=1
        )
        self.assertContains(page, "Renamed")
        self.assertNotContains(page, "Original")
        self.assertNotContains(
            self.client.get("/office/7/", {"_search": "plan"}), "Recent actions"
        )
        self.client.force_login(self.reader)
        self.assertNotContains(self.client.get("/office/7/"), "Another editor")

    def test_default_and_custom_indexes_are_preserved(self):
        self.assertRedirects(
            self.client.get("/default/"),
            "/default/agenda/",
            fetch_redirect_response=False,
        )
        self.assertNotContains(self.client.get("/default/agenda/"), 'icon="home"')
        self.assertContains(self.client.get("/custom/"), "Custom home")

    def test_recents_merge_models_by_time_and_limit_the_whole_list(self):
        meetings = [Agenda.objects.create(meeting=f"Review {i}") for i in range(6)]
        team = Group.objects.create(name="Support")
        for obj in [*meetings, team, meetings[0]]:
            LogEntry.objects.log_actions(
                user_id=self.editor.pk, queryset=[obj], action_flag=CHANGE
            )
        page = self.client.get("/central/")
        self.assertEqual(
            [obj for _, obj, _, _ in page.context["recent"]],
            [meetings[0], team, meetings[5], meetings[4], meetings[3]],
        )
        self.assertContains(page, f'href="/central/work/group/{team.pk}/change/"')
