"""Order of `declared_patterns`, and the index redirect that follows it."""

from django.urls import path, reverse
from django.views.generic import TemplateView
from django.test import TestCase, override_settings

from material.urls import IndexViewMixin, Viewset, ViewsetMeta


def _page(name):
    return path(
        f"{name}/", TemplateView.as_view(template_name="material/base.html"), name=name
    )


class BulkActionsMixin(metaclass=ViewsetMeta):
    """Stands in for a mixin contributing paths the app should not land on."""

    bulk_path = _page("bulk")


class App(BulkActionsMixin, IndexViewMixin, Viewset):
    app_name = "app"

    inbox_path = _page("inbox")
    queue_path = _page("queue")


class SubclassedApp(App):
    """A subclass declaring no paths of its own -- the interesting case."""

    app_name = "subclassed"


class SubclassWithOwnPath(App):
    app_name = "own"

    first_path = _page("first")


class DropsAPath(App):
    app_name = "drops"

    inbox_path = None


class RedeclaresDroppedPath(DropsAPath):
    app_name = "redeclares"

    inbox_path = _page("inbox2")


urlpatterns = [
    path("app/", App().urls),
    path("subclassed/", SubclassedApp().urls),
    path("own/", SubclassWithOwnPath().urls),
    path("drops/", DropsAPath().urls),
    path("redeclares/", RedeclaresDroppedPath().urls),
]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):
    def test_own_paths_come_before_inherited_ones(self):
        """Own paths first; inherited ones in reverse base order.

        ``App`` lists ``BulkActionsMixin`` before ``IndexViewMixin``, so
        ``index_path`` lands ahead of ``bulk_path`` -- the order the collection
        has always produced, kept here so it can't drift unnoticed.
        """
        self.assertEqual(
            ["inbox_path", "queue_path", "index_path", "bulk_path"],
            list(App.declared_patterns),
        )

    def test_subclass_keeps_the_parents_order(self):
        """A subclass declaring no paths must not reshuffle the parent's.

        Collecting the order from the MRO instead put the mixin paths first,
        which silently moved the app's index redirect to the bulk-action url.
        """
        self.assertEqual(
            list(App.declared_patterns), list(SubclassedApp.declared_patterns)
        )

    def test_subclass_own_path_wins_the_first_position(self):
        self.assertEqual(
            "first_path", next(iter(SubclassWithOwnPath.declared_patterns))
        )
        self.assertEqual(
            ["first_path", "inbox_path", "queue_path", "index_path", "bulk_path"],
            list(SubclassWithOwnPath.declared_patterns),
        )

    def test_path_set_to_none_is_dropped(self):
        self.assertNotIn("inbox_path", DropsAPath.declared_patterns)
        self.assertEqual(
            ["queue_path", "index_path", "bulk_path"],
            list(DropsAPath.declared_patterns),
        )

    def test_dropped_path_can_be_redeclared(self):
        self.assertIn("inbox_path", RedeclaresDroppedPath.declared_patterns)
        self.assertEqual("/redeclares/inbox2/", reverse("redeclares:inbox2"))

    def test_index_redirect_matches_the_parent(self):
        self.assertRedirects(self.client.get("/app/"), "/app/inbox/")
        self.assertRedirects(self.client.get("/subclassed/"), "/subclassed/inbox/")

    def test_index_redirect_follows_an_own_path(self):
        self.assertRedirects(self.client.get("/own/"), "/own/first/")
