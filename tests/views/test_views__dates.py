from datetime import datetime

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import path
from django.utils import timezone

from material.contrib.import_export import ExportViewsetMixin
from material.urls import DeleteViewMixin, ModelViewset


class VisitViewset(ExportViewsetMixin, DeleteViewMixin, ModelViewset):
    model = User
    list_columns = ("username", "last_login")
    list_paginate_by = 1
    list_date_hierarchy = "last_login"
    list_search_fields = ("username",)
    list_filter_fields = ("is_staff",)
    list_filter_counts = ("is_staff",)
    list_view_kwargs = {"show_full_result_count": True}

    def get_queryset(self, request):
        return User.objects.exclude(pk=request.user.pk).filter(is_active=True)


urlpatterns = [path("visits/", VisitViewset().urls)]


@override_settings(ROOT_URLCONF=__name__)
class DateHierarchyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin")
        for name, stamp in (
            ("team-one", "2024-03-01T07:59:59Z"),
            ("team-two", "2024-03-01T08:00:00Z"),
            ("team-three", "2025-01-01T07:59:59Z"),
            ("team-four", "2025-01-01T08:00:00Z"),
            ("team-hidden", "2023-07-01T12:00:00Z"),
            ("team-staff", "2022-07-01T12:00:00Z"),
            ("other", "2021-07-01T12:00:00Z"),
            ("team-never", None),
        ):
            User.objects.create(
                username=name,
                last_login=datetime.fromisoformat(stamp) if stamp else None,
                is_active=name != "team-hidden",
                is_staff=name == "team-staff",
            )

    def setUp(self):
        self.client.force_login(self.admin)
        self.enterContext(timezone.override("America/Los_Angeles"))

    def test_periods_use_visible_matches_across_pages_and_reset_the_page(self):
        query = "_search=team&is_staff=false&_orderby=username"
        response = self.client.get(f"/visits/?{query}&page=2")
        view = response.context["view"]
        self.assertEqual(view.date_choices, [("2025", "2025"), ("2024", "2024")])
        self.assertEqual(response.context["paginator"].count, 5)
        self.assertContains(
            response,
            'data-href="?_search=team&amp;is_staff=false&amp;_orderby=username&amp;_date=2024"',
        )
        year = self.client.get(f"/visits/?{query}&_date=2024")
        self.assertEqual(
            year.context["view"].date_choices,
            [("2024-02", "February"), ("2024-03", "March"), ("2024-12", "December")],
        )
        self.assertContains(year, 'name="_date" value="2024"')
        self.assertContains(year, "3 of 7")
        self.assertContains(
            year, 'data-href="?_search=team&amp;is_staff=false&amp;_orderby=username"'
        )
        self.assertContains(year, "_date=2024&amp;page={page}")

    def test_day_and_month_boundaries_use_the_active_time_zone(self):
        february = self.client.get("/visits/?_date=2024-02")
        self.assertEqual(
            february.context["view"].date_choices, [("2024-02-29", "February 29")]
        )
        day = self.client.get("/visits/?_date=2024-02-29")
        self.assertEqual(day.context["object_list"][0].username, "team-one")
        self.assertEqual(day.context["view"].date_choices, [])
        self.assertContains(day, 'data-href="?_date=2024"')
        self.assertContains(day, 'data-href="?_date=2024-02"')
        self.assertContains(day, 'data-href="?"')
        with timezone.override("UTC"):
            march = self.client.get("/visits/?_date=2024-03-01")
            self.assertEqual(march.context["paginator"].count, 2)

    def test_missing_and_empty_dates_allow_clearing_the_period(self):
        missing = self.client.get("/visits/?_search=never")
        self.assertContains(missing, "team-never")
        self.assertNotContains(missing, 'id="date-hierarchy"')
        empty = self.client.get("/visits/?_search=never&_date=2024-01")
        self.assertContains(empty, "Nothing found")
        self.assertContains(empty, 'data-href="?_search=never"')
        self.assertContains(empty, 'data-href="?_search=never&amp;_date=2024"')

    def test_spring_clock_change_ends_the_day_after_23_hours(self):
        for name, stamp in (
            ("midnight", "2024-03-10T08:00:00Z"),
            ("evening", "2024-03-11T06:59:59Z"),
            ("tomorrow", "2024-03-11T07:00:00Z"),
        ):
            User.objects.create(username=name, last_login=datetime.fromisoformat(stamp))
        response = self.client.get("/visits/?_date=2024-03-10")
        self.assertCountEqual(
            response.context["view"].object_list.values_list("username", flat=True),
            ["midnight", "evening"],
        )

    def test_extreme_years_do_not_overflow_in_utc(self):
        for zone, year in (("Asia/Almaty", "0001"), ("America/Los_Angeles", "9999")):
            with self.subTest(zone=zone), timezone.override(zone):
                self.assertContains(
                    self.client.get("/visits/", {"_date": year}), "Nothing found"
                )

    def test_invalid_dates_cannot_broaden_a_bulk_action(self):
        for period in ("0000", "2024-13", "2025-02-29", "2024-1", "2024-02-01-extra"):
            with self.subTest(period=period):
                response = self.client.post(
                    f"/visits/action/delete/?_date={period}",
                    {"select_all": "1", "_confirm": "1"},
                )
                self.assertEqual(response.status_code, 404)
        self.assertEqual(User.objects.count(), 9)

    def test_export_and_delete_use_the_selected_period(self):
        data = {"select_all": "1", "_confirm": "1"}
        response = self.client.post(
            "/visits/export/?_date=2024", {**data, "file_format": "0"}
        )
        for name in ("one", "two", "three"):
            self.assertContains(response, f"team-{name}", status_code=201)
        self.assertNotContains(response, "team-four", status_code=201)
        url = "/visits/action/delete/?_date=2024-03"
        confirm = self.client.post(url, {"select_all": "1"})
        self.assertContains(confirm, "1 object will be deleted")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(User.objects.filter(username="team-two").exists())
        self.assertEqual(User.objects.count(), 8)
