from urllib.parse import parse_qs, urlsplit

import django_filters as filters
from django import forms
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.auth.models import Group, User
from django.db.models import Count
from django.http import QueryDict
from django.test import RequestFactory, TestCase
from django_filters import ChoiceFilter, FilterSet, ModelChoiceFilter
from django_filters.filterset import filterset_factory
from django_filters.widgets import LinkWidget, QueryArrayWidget

from material.forms.renderers import FormLayout
from material.views import ListModelView


class FilterWidgetTests(TestCase):
    def render(self, field, data=None):
        class Search(FilterSet):
            term = field

        form = Search(data, queryset=User.objects.all(), prefix="q").form
        (control,) = FormLayout().render_form(form)
        return control

    def test_range_controls_use_their_own_names_labels_and_values(self):
        for kind, tag, suffixes, value in (
            (filters.RangeFilter, "textfield", ("min", "max"), "1.50"),
            (filters.NumericRangeFilter, "textfield", ("min", "max"), "0"),
            (
                filters.DateFromToRangeFilter,
                "date-field",
                ("after", "before"),
                "2027-01-04",
            ),
            (filters.TimeRangeFilter, "time-field", ("after", "before"), "11:15"),
            (
                filters.DateTimeFromToRangeFilter,
                "datetime-field",
                ("after", "before"),
                "2027-01-04T11:15",
            ),
            (
                filters.IsoDateTimeFromToRangeFilter,
                "datetime-field",
                ("after", "before"),
                "2027-01-04T11:15",
            ),
        ):
            with self.subTest(kind=kind):
                names = [f"q-term_{suffix}" for suffix in suffixes]
                group = self.render(
                    kind(label="Range", help_text="Inclusive"), {names[1]: value}
                )
                self.assertEqual(group.findtext("legend"), "Range")
                self.assertEqual(group.findtext("p"), "Inclusive")
                first, last = group.findall(f".//material-{tag}")
                self.assertEqual([first.get("name"), last.get("name")], names)
                self.assertEqual(
                    [first.get("label"), last.get("label")], ["From", "To"]
                )
                self.assertIsNone(first.get("value"))
                self.assertEqual(last.get("value"), value)
                self.assertNotEqual(first.get("id"), last.get("id"))

    def test_invalid_endpoint_and_explicit_offset_are_not_lost(self):
        group = self.render(
            filters.IsoDateTimeFromToRangeFilter(label="Departure"),
            {"q-term_after": "2027-01-04T11:15:30+05:00", "q-term_before": "bad"},
        )
        start, end = group.findall(".//material-textfield")
        self.assertEqual(start.get("value"), "2027-01-04T11:15:30+05:00")
        self.assertEqual(end.get("value"), "bad")
        self.assertEqual(group.findtext("p[@role='alert']"), "Enter a valid date/time.")
        self.assertEqual(group.get("aria-invalid"), "true")
        self.assertIsNone(group.find(".//*[@error]"))
        self.assertIsNone(group.find(".//*[@error-text]"))

    def test_lookup_choices_retain_the_operator(self):
        group = self.render(
            filters.LookupChoiceFilter(
                field_class=forms.DecimalField,
                lookup_choices=[("gt", "More than"), ("lt", "Less than")],
                label="Price",
            ),
            {"q-term": "20", "q-term_lookup": "lt"},
        )
        value = group.find(".//material-textfield[@name='q-term']")
        lookup = group.find(".//material-select[@name='q-term_lookup']")
        self.assertEqual((value.get("label"), value.get("value")), ("Value", "20"))
        self.assertEqual(lookup.get("label"), "Condition")
        self.assertEqual(lookup.find("material-option[@selected]").get("value"), "lt")

    def test_query_array_select_preserves_choices_including_commas(self):
        field = filters.MultipleChoiceFilter(
            choices=[("a,b", "First"), ("c", "Second")], widget=QueryArrayWidget
        )
        for key in ("q-term", "q-term[]"):
            control = self.render(field, QueryDict(f"{key}=c&{key}=a%2Cb"))
            self.assertEqual(control.tag, "material-select")
            self.assertIn("multiple", control.attrib)
            self.assertEqual(control.get("name"), "q-term")
            self.assertEqual(
                [o.get("value") for o in control.findall("material-option[@selected]")],
                ["a,b", "c"],
            )

    def test_generated_in_filters_accept_multiple_models_dates_and_numbers(self):
        first = User.objects.create(username="alice")
        second = User.objects.create(username="bob")
        LogEntry.objects.create(user=first, action_flag=ADDITION)
        Search = filterset_factory(
            LogEntry,
            fields={
                "user": ["in"],
                "action_time": ["in"],
                "id": ["in"],
            },
        )
        search = Search(QueryDict(f"user__in={first.pk},{second.pk}"))
        self.assertEqual(search.qs.count(), 1)
        users, dates, numbers = FormLayout().render_form(search.form)
        self.assertEqual(users.get("data-csv"), "user__in")
        self.assertIn("multiple", users.attrib)
        self.assertEqual(len(users.findall("material-option[@selected]")), 2)
        self.assertIsNone(users.get("help-text"))
        self.assertIsNotNone(dates.find("./div/material-datetime-field"))
        self.assertIsNotNone(
            numbers.find("./div/material-textfield[@inputmode='decimal']")
        )

    def test_csv_range_uses_two_typed_controls_with_one_parameter(self):
        Search = filterset_factory(
            User, fields={"id": ["range"], "date_joined": ["range"]}
        )
        search = Search(
            QueryDict("id__range=0,12&date_joined__range=bad,2026-01-01T12:00")
        )
        numbers, dates = FormLayout().render_form(search.form)
        self.assertEqual(numbers.get("data-csv"), "id__range")
        start, end = numbers.findall(".//material-textfield[@name='id__range']")
        self.assertEqual((start.get("value"), end.get("value")), ("0", "12"))
        self.assertEqual((start.get("label"), end.get("label")), ("From", "To"))
        self.assertNotEqual(start.get("id"), end.get("id"))
        self.assertEqual(dates.find(".//material-textfield").get("value"), "bad")
        self.assertEqual(
            dates.find(".//material-datetime-field").get("value"), "2026-01-01T12:00"
        )
        self.assertIsNotNone(dates.find("p[@role='alert']"))
        bad = self.render(filters.BaseRangeFilter(), {"q-term": "a,b,c"})
        self.assertEqual(bad.get("value"), "a,b,c")
        self.assertIn("error", bad.attrib)

    def test_boolean_in_values_are_split_before_boolean_conversion(self):
        request = RequestFactory().get("/", {"is_staff__in": "true,false"})
        view = ListModelView(model=User, filter_fields={"is_staff": ["in"]})
        view.setup(request)
        view.object_list = view.get_queryset()
        self.assertEqual(view.filter_form.cleaned_data["is_staff__in"], [True, False])
        (control,) = FormLayout().render_form(view.filter_form)
        self.assertEqual(len(control.findall("material-option[@selected]")), 2)

    def test_duration_keeps_the_sign_fraction_and_explicit_zero(self):
        for value, parts in (
            ("-P2DT3H4M0.000001S", ["2", "3", "4", "0.000001"]),
            ("27:25:30", ["1", "3", "25", "30"]),
            ("0", ["", "", "", "0"]),
            ("", ["", "", "", ""]),
        ):
            group = self.render(filters.DurationFilter(), {"q-term": value})
            self.assertEqual(group.get("data-duration"), "q-term")
            self.assertEqual(
                [c.get("value") for c in group.findall(".//material-textfield")],
                parts,
            )
            self.assertEqual(
                "checked" in group.find("material-checkbox").attrib,
                value.startswith("-"),
            )
        bad = self.render(filters.DurationFilter(), {"q-term": "oops"})
        self.assertEqual(bad.get("value"), "oops")
        self.assertEqual(bad.get("error-text"), "Enter a valid duration.")

    def test_ordering_preserves_priority_and_declared_choices(self):
        ordering = filters.OrderingFilter(
            fields=(("username", "login"), "email"),
            choices=[("login", "Login"), ("-email", "Email descending")],
        )
        for value in ("-email", "-email,login"):
            group = self.render(ordering, {"q-term": value})
            self.assertEqual(group.get("data-csv"), "q-term")
            controls = group.findall("./div/material-select")
            self.assertEqual(
                [c.find("material-option[@selected]").get("value") for c in controls],
                value.split(","),
            )
            self.assertEqual(
                [o.text for o in controls[0]], ["Login", "Email descending"]
            )

    def test_link_choices_keep_other_filters_and_reset_pagination(self):
        group = self.render(
            ChoiceFilter(widget=LinkWidget, choices=[("a", "First"), ("b", "Second")]),
            QueryDict("q-term=b&team=1&team=2&page=3"),
        )
        all_items, first, second = group.findall(".//material-chip")
        self.assertEqual(all_items.get("label"), "All")
        self.assertEqual(
            parse_qs(urlsplit(first.get("href")).query),
            {"q-term": ["a"], "team": ["1", "2"]},
        )
        self.assertEqual(second.get("aria-current"), "true")
        self.assertEqual(group.find("input[@name='q-term']").get("value"), "b")


class LogFilters(FilterSet):
    author = ModelChoiceFilter(
        field_name="user",
        to_field_name="username",
        queryset=lambda request: User.objects.filter(is_staff=request.user.is_staff),
    )

    class Meta:
        model = LogEntry
        fields = ("author", "action_flag", "user__is_active")


class FilterCountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create(username="alice", is_staff=True)
        bob = User.objects.create(username="bob", is_staff=True, is_active=False)
        User.objects.create(username="carol", is_staff=True)
        private = User.objects.create(username="private")
        cls.alice.groups.add(
            Group.objects.create(name="A"), Group.objects.create(name="B")
        )
        for user, action, name in (
            (cls.alice, ADDITION, "Order 1"),
            (cls.alice, CHANGE, "Order 1"),
            (cls.alice, DELETION, "Customer 1"),
            (bob, ADDITION, "Order 2"),
            (private, ADDITION, "Order 3"),
        ):
            LogEntry.objects.create(user=user, action_flag=action, object_repr=name)

    def view(self, params, filterset_class=LogFilters, **kwargs):
        request = RequestFactory().get("/", params)
        request.user = self.alice
        view = ListModelView(
            model=LogEntry,
            queryset=LogEntry.objects.filter(user__is_staff=True),
            filterset_class=filterset_class,
            search_fields=("object_repr", "user__groups__name"),
            **kwargs,
        )
        view.setup(request)
        view.object_list = view.get_queryset()
        return view

    def test_each_choice_matches_the_list_with_only_that_filter_replaced(self):
        params = {"_search": "Order", "author": "alice", "action_flag": str(ADDITION)}
        view = self.view(params, filter_counts=("author", "action_flag"))
        root = FormLayout().render_form(view.filter_form)
        for name, expected in (
            ("author", {"": 2, "alice": 1, "bob": 1, "carol": 0}),
            ("action_flag", {"": 2, "1": 1, "2": 1, "3": 0}),
        ):
            select = root.find(f".//material-select[@name='{name}']")
            options = select.findall("material-option")
            self.assertEqual({o.get("value") for o in options}, set(expected))
            for option in options:
                value = option.get("value")
                with self.subTest(name=name, value=value):
                    self.assertEqual("selected" in option.attrib, value == params[name])
                    count = int(option.findtext("span[@slot='trailing']"))
                    self.assertEqual(count, expected[value])
                    listing = self.view({**params, name: value})
                    self.assertEqual(count, listing.object_list.count())

    def test_initial_and_false_values_do_not_restrict_their_own_counts(self):
        for params in ({}, {"user__is_active": "false"}):
            with self.subTest(params=params):
                view = self.view(
                    params,
                    filter_counts=("user__is_active",),
                    filterset_initial={"user__is_active": "true"},
                )
                root = FormLayout().render_form(view.filter_form)
                select = root.find(".//material-select[@name='user__is_active']")
                self.assertEqual(
                    {o.get("value"): o.findtext("span") for o in select},
                    {"unknown": "4", "true": "3", "false": "1"},
                )
                self.assertEqual(view.object_list.count(), 1 if params else 3)

    def test_an_aggregate_search_condition_is_applied_per_object(self):
        def search(request, queryset, term):
            return queryset.annotate(groups=Count("user__groups")).filter(
                groups__gte=int(term)
            )

        view = self.view(
            {"_search": "2", "action_flag": str(CHANGE)},
            get_search_results=search,
            filter_counts=("action_flag",),
        )
        counts = view.filter_form.fields["action_flag"].widget.choice_counts
        self.assertEqual(counts, {"": 3, "1": 1, "2": 1, "3": 1})

    def test_explicit_null_is_distinct_from_clearing_the_filter(self):
        class ObjectFilters(FilterSet):
            target = ChoiceFilter(
                field_name="object_id",
                choices=[("42", "Order")],
                null_label="Missing",
                null_value="missing",
                empty_label="Any object",
            )
            other = ChoiceFilter(
                field_name="object_id",
                choices=[("42", "Order")],
                exclude=True,
            )

        LogEntry.objects.filter(action_flag=CHANGE).update(object_id="42")
        view = self.view(
            {"target": "missing"},
            filterset_class=ObjectFilters,
            filter_counts=("target", "other"),
        )
        with self.assertNumQueries(1):
            root = FormLayout().render_form(view.filter_form)
        target = root.find(".//material-select[@name='target']")
        self.assertEqual(
            {o.get("label"): o.findtext("span") for o in target},
            {"Any object": "4", "Missing": "3", "Order": "1"},
        )
        self.assertEqual(view.object_list.count(), 3)
        self.assertIsNone(root.find(".//material-select[@name='other']//span"))

    def test_one_grouped_query_per_enabled_filter_regardless_of_choice_count(self):
        for size in (3, 103):
            if size > 3:
                User.objects.bulk_create(
                    User(username=f"staff-{i}", is_staff=True) for i in range(size - 3)
                )
            for names, queries in (((), 1), (("author",), 2)):
                with (
                    self.subTest(size=size, names=names),
                    self.assertNumQueries(queries),
                ):
                    view = self.view({}, filter_counts=names)
                    root = FormLayout().render_form(view.filter_form)
                    select = root.find(".//material-select[@name='author']")
                    self.assertEqual(len(select), size + bool(names))
                    self.assertEqual(
                        len(select.findall(".//span")), len(select) if names else 0
                    )
