from django.views.generic import TemplateView
from django.urls import include, path, reverse
from django.test import TestCase, override_settings
from material.urls import route, IndexViewMixin, Viewset


class NestedViewset(IndexViewMixin, Viewset):
    app_name = "nested"

    page_path = path(
        "page/", TemplateView.as_view(template_name="material/base.html"), name="page"
    )
    route_path = route("test/", Viewset())


class InheritedViewset(NestedViewset):
    app_name = "nested"

    page_path = path(
        "page2/", TemplateView.as_view(template_name="material/base.html"), name="page"
    )


class RootViewset(Viewset):
    app_name = "root"

    index_path = path(
        "", TemplateView.as_view(template_name="material/base.html"), name="index"
    )
    nested_path = route("test/", NestedViewset())
    nested2_path = route("nested2/", NestedViewset(app_name="nested2"))

    # check here that route_url mounted second time successfully
    nested3_path = route("inherited/", InheritedViewset(app_name="nested2"))


urlconfig = RootViewset()

urlpatterns = [path("", urlconfig.urls)]


@override_settings(ROOT_URLCONF=__name__)
class Test(TestCase):  # noqa: D101
    def test_repeated_mounts_keep_separate_grandchildren(self):
        second = RootViewset()
        second.urls
        first_parent = urlconfig.nested_path.viewset
        second_parent = second.nested_path.viewset
        self.assertIs(first_parent.route_path.viewset.parent, first_parent)
        self.assertIs(second_parent.route_path.viewset.parent, second_parent)

    def test_created_urls(self):
        self.assertEqual("/", reverse("root:index"))

        self.assertEqual("/test/", reverse("root:nested:index"))
        self.assertEqual("/test/page/", reverse("root:nested:page"))

        self.assertEqual("/nested2/", reverse("root:nested2:index"))
        self.assertEqual("/nested2/page/", reverse("root:nested2:page"))

    def test_urlconf_resolve(self):
        self.assertEqual("/", urlconfig.reverse("index"))
        self.assertEqual("/test/", urlconfig.nested_path.viewset.reverse("index"))
        self.assertEqual("/test/page/", urlconfig.nested_path.viewset.reverse("page"))

    def test_auto_redirect(self):
        response = self.client.get(reverse("root:nested:index"))
        self.assertRedirects(response, "/test/page/")

    def test_outer_namespaces_follow_the_active_urlconf(self):
        child = urlconfig.nested_path.viewset
        pages = [path("docs/", urlconfig.urls)]

        class Portal:
            app_name = "portal"
            urlpatterns = [path("team/", include((pages, "team")))]

        class URLs:
            urlpatterns = [path("ui/", include(Portal))]

        with self.settings(ROOT_URLCONF=URLs):
            self.assertEqual(child.reverse("page"), "/ui/team/docs/test/page/")
        self.assertEqual(child.reverse("page"), "/test/page/")

    def test_explicit_parent_namespace_selects_the_mount(self):
        pages = NestedViewset(parent_namespace="second")
        patterns = [path("docs/", pages.urls)]

        class URLs:
            urlpatterns = [
                path("one/", include((patterns, "first"))),
                path("two/", include((patterns, "second"))),
            ]

        with self.settings(ROOT_URLCONF=URLs):
            self.assertEqual(pages.reverse("page"), "/two/docs/page/")
