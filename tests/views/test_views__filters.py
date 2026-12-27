from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.auth.models import Group, User
from django.db.models import Count
from django.test import RequestFactory, TestCase
from django_filters import ChoiceFilter, FilterSet, ModelChoiceFilter

from material.forms.renderers import FormLayout
from material.views import ListModelView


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
