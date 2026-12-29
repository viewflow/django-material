import gc
import weakref
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.paginator import EmptyPage
from django.db import models
from django.db.models import F
from django.db.models.functions import Lower
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import isolate_apps
from django.urls import path

from demo.crud.atlas.models import City, Continent, Country
from material.urls import ReadonlyModelViewset
from material.views import ListModelView, NoCountPaginator, display
from material.views.list import BaseListModelView


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):  # noqa: D101
    def setUp(self):
        self.admin = User.objects.create_superuser("admin", "admin@admin.com", "admin")
        self.assertTrue(self.client.login(username="admin", password="admin"))

    def test_generic_list_view(self):
        response = self.client.get("/user/")
        self.assertEqual(response.status_code, 200)
        self.assertInHTML(
            '<td class="text">admin@admin.com</td>',
            str(response.content),
        )

    def test_number_of_objects_is_under_the_title(self):
        content = self.client.get("/user/").content.decode()
        self.assertRegex(content, r'<h1 id="title">Users</h1>\s+1 item\s+</div>')

        User.objects.create_user("john")
        content = self.client.get("/user/").content.decode()
        self.assertRegex(content, r'<h1 id="title">Users</h1>\s+2 items\s+</div>')

    def test_advance_list_view(self):
        response = self.client.get("/advanced_user/")
        self.assertEqual(response.status_code, 200)
        self.assertInHTML(
            '<td class="text">Admin</td>',
            str(response.content),
        )

        response = self.client.get("/advanced_user/?_orderby=first_name")
        self.assertInHTML(
            '<a href="?_orderby=last_name">Last name</a>', response.content.decode()
        )
        self.assertInHTML(
            '<a href="?_orderby=-first_name">First name</a>', response.content.decode()
        )

    def test_order_links_and_marks(self):
        response = self.client.get("/advanced_user/?_orderby=-first_name,email&page=1")
        content = response.content.decode()

        # one more click takes the column back, a new order starts from page 1
        self.assertIn('data-position="1" data-term="-first_name"', content)
        self.assertIn('data-position="2" data-term="email"', content)
        self.assertIn('href="?_orderby=first_name"', content)
        self.assertIn('href="?_orderby=-email"', content)
        self.assertIn('href="?_orderby=last_name"', content)

    def test_only_visible_sortable_columns_with_an_ordering_get_links(self):
        response = self.client.get("/people/")
        self.assertContains(response, 'href="?_orderby=name"')
        self.assertContains(response, 'href="?_orderby=email"')
        self.assertContains(response, ">Username</th>")
        self.assertContains(response, ">Role</th>")
        self.assertNotContains(response, "aria-sort=")
        self.assertEqual(response.context["object_list"].query.order_by, ("-username",))

    def test_unavailable_sort_preserves_the_application_order(self):
        for term in ("username", "-is_staff", "role", "first_name", "bogus-email"):
            with self.subTest(term=term):
                response = self.client.get("/people/", {"_orderby": term})
                rows = response.context["object_list"]
                self.assertEqual(rows.query.order_by, ("-username",))
                self.assertNotContains(response, "aria-sort=")
                self.assertNotContains(response, 'name="_orderby"')

    def test_mixed_order_keeps_allowed_terms_and_their_positions(self):
        User.objects.create_user("charlie", first_name="anna")
        User.objects.create_user("bob", first_name="Zoe")
        response = self.client.get(
            "/people/?_orderby=username,-name,role,is_staff,email"
        )
        rows = response.context["object_list"]
        self.assertEqual([row.username for row in rows], ["bob", "charlie", "admin"])
        self.assertEqual(
            rows.query.order_by, (Lower("first_name").desc(), "email", "-pk")
        )
        self.assertContains(
            response, 'aria-sort="descending" data-position="1" data-term="-name"'
        )
        self.assertContains(
            response, 'aria-sort="ascending" data-position="2" data-term="email"'
        )
        self.assertContains(response, 'name="_orderby" value="-name,email"')
        self.assertNotContains(response, 'data-term="username"')

    def test_standalone_list_can_disable_all_sort_links(self):
        response = self.client.get("/fixed/?_orderby=-email")
        self.assertEqual(
            response.context["object_list"].query.order_by, ("email", "-pk")
        )
        self.assertNotContains(response, 'href="?_orderby=')
        self.assertNotContains(response, "aria-sort=")

    def test_search_on_list_view_without_search_fields_does_not_500(self):
        # SearchableViewMixin.search_fields defaults to None (UserListView
        # never sets it), so a client-supplied ?_search= must be a no-op
        # rather than a crash.
        response = self.client.get("/user/?_search=admin")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<material-search-app-bar")

    def test_search_filters_when_search_fields_is_set(self):
        User.objects.create_user("nobody", "nobody@example.com", "pwd")

        response = self.client.get("/searchable_user/?_search=admin")

        self.assertEqual(response.status_code, 200)
        self.assertInHTML(
            '<td class="text">admin@admin.com</td>',
            str(response.content),
        )
        self.assertNotIn("nobody@example.com", str(response.content))

    def test_linked_column_on_standalone_view_does_not_500(self):
        # TYPO: get_object_url called self.has_view_perm(...), which
        # doesn't exist (the real method is has_view_permission). Any
        # standalone ListModelView (no viewset) whose model defines
        # get_absolute_url crashed with AttributeError instead of
        # rendering the object link.
        with mock.patch.object(
            User, "get_absolute_url", lambda self: f"/users/{self.pk}/", create=True
        ):
            response = self.client.get("/linked_user/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(f'href="/users/{self.admin.pk}/"', str(response.content))

    def test_object_link_columns_default_does_not_substring_match(self):
        # get_object_link_columns() returned the first column *name as a
        # bare string* when object_link_columns was unset, so
        # `column.attr_name in self.get_object_link_columns` did substring
        # matching ("name" in "username" -> True) instead of an equality
        # check, wrongly linking a column whose name happens to be a
        # substring of the first column's name.
        with mock.patch.object(
            User, "get_absolute_url", lambda self: f"/users/{self.pk}/", create=True
        ):
            response = self.client.get("/linked_substring_user/")

        self.assertEqual(response.status_code, 200)
        content = str(response.content)

        href = f'href="/users/{self.admin.pk}/"'
        self.assertEqual(content.count(href), 1)

    def test_get_object_link_columns_does_not_leak_view_instances(self):
        # get_object_link_columns was @lru_cache(maxsize=None) on the
        # instance method, so `self` was part of the cache key -- every
        # view instance (created fresh per request) was pinned in that
        # never-evicted global cache forever, along with its request and
        # queryset.
        refs = []
        for _ in range(5):
            view = BaseListModelView()
            view.get_object_link_columns
            refs.append(weakref.ref(view))
            del view

        gc.collect()
        alive = sum(1 for r in refs if r() is not None)
        self.assertEqual(alive, 0)


class DisplayTests(SimpleTestCase):
    @override_settings(
        INSTALLED_APPS=[
            app for app in settings.INSTALLED_APPS if app != "django.contrib.admin"
        ]
    )
    def test_view_column_without_admin(self):
        class People(ListModelView):
            model = User
            columns = ("initial",)

            @display(description="First letter", ordering="first_name", empty_value="—")
            def initial(self, user):
                return user.first_name[:1] or None

        view = People()
        view.setup(RequestFactory().get("/", {"_orderby": "-initial"}))
        self.assertEqual(view.list_columns["initial"].header(), "First letter")
        self.assertEqual(view.get_ordering(), ["-first_name"])
        rows = view.get_page_data([User(first_name="Emma"), User()])
        self.assertEqual([row[0][1] for obj, row in rows], ["E", "—"])

    @isolate_apps()
    def test_model_method_and_property_keep_zero_and_false(self):
        class Reading(models.Model):
            class Meta:
                app_label = "tests"

            @property
            @display(description="Score", column_type="numeric", empty_value="—")
            def points(self):
                return self.pk

            @display(boolean=True, empty_value="Unknown")
            def passed(self):
                if self.pk is not None:
                    return self.pk > 0

        view = ListModelView(model=Reading, columns=("points", "passed"))
        points, passed = view.list_columns.values()
        self.assertEqual(points.header(), "Score")
        self.assertEqual(points.column_type(), "numeric")
        self.assertEqual(passed.column_type(), "boolean")
        rows = view.get_page_data([Reading(), Reading(pk=0), Reading(pk=1)])
        missing, zero, one = [[value for col, value in row] for obj, row in rows]
        self.assertEqual(missing, ["—", "Unknown"])
        self.assertEqual(zero[0], "0")
        self.assertEqual(zero[1].icon_name, "close")
        self.assertEqual(one[1].icon_name, "check")


class RelatedColumnTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        continent = Continent.objects.create(
            name="Europe",
            area=1,
            population=2,
            population_density=2,
            hemisphere="NORTH",
        )
        france = Country.objects.create(
            name="France", code="FR", continent=continent, democratic_status=True
        )
        other = Country.objects.create(name="Other", code="AA")
        paris = City.objects.create(name="Paris", population=3, country=france)
        City.objects.create(name="Lyon", population=2, country=france)
        City.objects.create(name="Port", population=1, country=other)
        continent.biggest_city = paris
        continent.save()

    def test_related_fields_keep_their_type_and_share_queries(self):
        view = ListModelView(
            model=City,
            columns=(
                "country__democratic_status",
                "country__continent__area",
                "country__continent__hemisphere",
            ),
        )
        columns = list(view.list_columns.values())
        self.assertEqual(
            [c.column_type() for c in columns], ["boolean", "numeric", "text"]
        )
        self.assertEqual(columns[1].header(), "Area")
        rows = City.objects.order_by("name")
        with self.assertNumQueries(3):
            lyon, paris, port = list(view.get_page_data(rows))
        self.assertEqual(lyon[1][0][1].icon_name, "check")
        self.assertEqual([v for c, v in paris[1][1:]], ["1", "North"])
        self.assertEqual([v for c, v in port[1]], ["", "", ""])
        with self.assertNumQueries(1):
            list(view.get_page_data(rows.select_related("country__continent")))

    def test_ordering_and_links_use_the_full_name(self):
        view = ListModelView(
            model=City,
            columns=("name", "country__name", "country__code"),
            object_link_columns=("country__name",),
            sortable_by=("country__code",),
        )
        view.setup(RequestFactory().get("/", {"_orderby": "country__code"}))
        view.get_object_url = lambda obj: f"/city/{obj.pk}/"
        self.assertEqual(list(view.sortable_columns), ["country__code"])
        self.assertEqual(view.get_ordering(), ["country__code"])
        rows = list(view.get_page_data(view.get_queryset()))
        obj, row = rows[0]
        self.assertEqual(obj.name, "Port")
        self.assertEqual(row[0][1], "Port")
        self.assertEqual(row[1][1], f'<a href="/city/{obj.pk}/">Other</a>')

    def test_missing_reverse_one_to_one_is_empty(self):
        view = ListModelView(model=City, columns=("continent__name",))
        with self.assertNumQueries(2):
            rows = list(view.get_page_data(City.objects.order_by("name")))
        self.assertEqual([row[0][1] for obj, row in rows], ["", "Europe", ""])

    def test_related_id_does_not_load_the_target_object(self):
        view = ListModelView(
            model=City, columns=("country__continent_id", "country__pk")
        )
        with self.assertNumQueries(2):
            rows = list(view.get_page_data(City.objects.order_by("name")))
        self.assertEqual([row[0][1] for obj, row in rows], ["Europe", "Europe", ""])
        self.assertEqual(rows[0][1][1][1], str(rows[0][0].country_id))
        view = ListModelView(model=City, columns=("country__continent",))
        with self.assertNumQueries(3):
            rows = list(view.get_page_data(City.objects.order_by("name")))
        self.assertEqual([row[0][1] for obj, row in rows], ["Europe", "Europe", ""])

    def test_collections_and_non_fields_are_not_columns(self):
        view = ListModelView(model=City)
        for name in (
            "country__cities__name",
            "country__continent__oceans",
            "name__bad",
            "country__missing",
            "country__+__name",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                view.get_column_def(name)


class PaginationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for username, first, last in [
            ("a", "A", "X"),
            ("b", "B", "Y"),
            ("c", "A", "X"),
            ("d", "A", "X"),
            ("e", "A", "Y"),
            ("f", "B", "X"),
        ]:
            User.objects.create(username=username, first_name=first, last_name=last)

    def page(self, number=1, orderby=None, view_class=ListModelView, **kwargs):
        params = {"page": number}
        if orderby is not None:
            params["_orderby"] = orderby
        kwargs.setdefault("columns", ("first_name", "last_name"))
        kwargs.setdefault("paginate_by", 3)
        view = view_class(model=User, **kwargs)
        view.setup(RequestFactory().get("/", params))
        view.object_list = view.get_queryset()
        return view.get_context_data()["object_list"]

    def test_ties_across_pages(self):
        for orderby, expected in [
            (None, "fedcba"),
            ("first_name", "edcafb"),
            ("-first_name", "fbedca"),
            ("first_name,-last_name", "edcabf"),
        ]:
            with self.subTest(orderby=orderby):
                rows = [user.username for n in (1, 2) for user in self.page(n, orderby)]
                self.assertEqual(rows, list(expected))

    def test_no_count_keeps_the_tie_breaker_and_reads_one_extra_row(self):
        for number, expected in ((1, "edc"), (2, "afb")):
            with self.subTest(number=number), self.assertNumQueries(1) as queries:
                rows = self.page(number, "first_name", paginator_class=NoCountPaginator)
                self.assertEqual("".join(row.username for row in rows), expected)
            self.assertIn("LIMIT 4", queries.captured_queries[0]["sql"])

    def test_no_count_full_last_page_and_orphans(self):
        for size, orphans, last in ((3, 0, [4, 5, 6]), (4, 1, [5, 6])):
            paginator = NoCountPaginator(range(1, 7), size, orphans=orphans)
            first, second = paginator.page(1), paginator.page(2)
            self.assertEqual(first.next_page_number(), 2)
            self.assertEqual(second.previous_page_number(), 1)
            self.assertEqual((second.start_index(), second.end_index()), (size + 1, 6))
            self.assertEqual(list(second), last)
            self.assertFalse(second.has_next())
            with self.assertRaises(EmptyPage):
                second.next_page_number()
        page = NoCountPaginator(range(5), 4, orphans=1).page(1)
        self.assertFalse(page.has_other_pages())
        self.assertEqual(list(page), list(range(5)))

    def test_no_count_empty_and_stale_pages(self):
        empty = NoCountPaginator([], 3).page(1)
        self.assertEqual((empty.start_index(), empty.end_index()), (0, 0))
        self.assertFalse(empty.has_other_pages())
        with self.assertRaises(EmptyPage):
            NoCountPaginator([], 3, allow_empty_first_page=False).page(1)
        with self.assertNumQueries(2):
            rows = self.page(3, paginator_class=NoCountPaginator)
            self.assertEqual([u.username for u in rows], ["c", "b", "a"])
        for number in ("last", "abc", 0, -1, 10**40):
            with (
                self.subTest(number=number),
                self.assertNumQueries(0),
                self.assertRaises(Http404),
            ):
                self.page(number, paginator_class=NoCountPaginator)
        with self.assertNumQueries(2), self.assertRaises(Http404):
            self.page(100, paginator_class=NoCountPaginator)

    def test_model_ordering_and_explicitly_cleared_ordering(self):
        with mock.patch.object(User._meta, "ordering", ["-last_name"]):
            self.assertEqual(self.page().query.order_by, ("-last_name", "-pk"))
            page = self.page(queryset=User.objects.order_by())
            self.assertEqual(page.query.order_by, ("-pk",))

    def test_view_and_queryset_ordering(self):
        term = F("last_name").desc(nulls_last=True)
        self.assertEqual(self.page(ordering=term).query.order_by, (term, "-pk"))
        queryset = User.objects.order_by(term)
        self.assertEqual(self.page(queryset=queryset).query.order_by, (term, "-pk"))
        page = self.page(ordering="first_name", queryset=queryset)
        self.assertEqual(page.query.order_by, ("first_name", term, "-pk"))
        self.assertEqual(queryset.query.order_by, (term,))

    def test_sliced_and_distinct_values_queries_keep_their_own_order(self):
        users = User.objects.order_by("first_name")
        page = self.page(queryset=users[:2])
        self.assertEqual(page.query.order_by, ("first_name",))
        self.assertEqual(len(page), 2)
        names = users.values_list("first_name", flat=True).distinct()
        self.assertEqual(list(self.page(queryset=names)), ["A", "B"])

    def test_total_ordering_is_unchanged(self):
        for ordering in [("-username",), ("last_name", F("pk").asc())]:
            with self.subTest(ordering=ordering):
                self.assertEqual(self.page(ordering=ordering).query.order_by, ordering)

    def test_unpaginated_ordering_is_unchanged(self):
        rows = self.page(ordering="first_name", paginate_by=None)
        self.assertEqual(rows.query.order_by, ("first_name",))

    def test_reversing_a_column_preserves_the_original_expression(self):
        class NameView(ListModelView):
            def name(self, obj):
                return obj.first_name

            name.orderby_column = F("first_name").desc(nulls_last=True)

        for param, expected in [("name", "fbe"), ("-name", "edc")]:
            with self.subTest(param=param):
                page = self.page(orderby=param, view_class=NameView, columns=("name",))
                self.assertEqual([user.username for user in page], list(expected))
                term, tie_breaker = page.query.order_by
                self.assertEqual(tie_breaker, "-pk")
                self.assertTrue(
                    term.nulls_first if param == "-name" else term.nulls_last
                )
        self.assertTrue(NameView.name.orderby_column.descending)
        self.assertTrue(NameView.name.orderby_column.nulls_last)


class PeopleViewset(ReadonlyModelViewset):
    model = User
    list_columns = ("username", "name", "email", "role")
    list_sortable_by = ("name", "email", "role", "is_staff")
    list_ordering_fields = ("-username",)
    list_filter_fields = ("is_staff",)

    @display(description="Name", ordering=Lower("first_name"))
    def name(self, obj):
        return obj.first_name

    def role(self, obj):
        return "Staff" if obj.is_staff else "User"


class UserListView(ListModelView):
    model = User
    columns = (
        "first_name",
        "last_name",
        "email",
        "get_full_name",
        "role",
    )
    ordering = "pk"

    def role(self, obj):
        return "Admin" if obj.is_superuser else "User"


class LinkedSubstringUserListView(ListModelView):
    # "name" is a substring of "username", the first (and only intended
    # link) column.
    model = User
    columns = ("username", "name")
    ordering = "pk"

    def name(self, obj):
        return obj.get_full_name() or obj.username


urlpatterns = [
    path("people/", PeopleViewset().urls),
    path("fixed/", UserListView.as_view(sortable_by=(), ordering="email")),
    path(
        "user/",
        ListModelView.as_view(
            model=User,
            columns=("first_name", "last_name", "email", "is_staff"),
            ordering="pk",
        ),
    ),
    path("advanced_user/", UserListView.as_view()),
    path(
        "searchable_user/",
        ListModelView.as_view(
            model=User,
            columns=("first_name", "last_name", "email", "is_staff"),
            search_fields=("username",),
            ordering="pk",
        ),
    ),
    path(
        "linked_user/",
        ListModelView.as_view(
            model=User,
            columns=("username",),
            ordering="pk",
        ),
    ),
    path("linked_substring_user/", LinkedSubstringUserListView.as_view()),
]
