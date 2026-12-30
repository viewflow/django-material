# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from django.urls import NoReverseMatch, path
from django.utils.functional import cached_property

from cburls import IndexViewMixin, Viewset
from material.theme import theme_css
from material.utils import Icon, camel_case_to_title, strip_suffixes


class AppMenuMixin:
    """A route that can be listed in an Application menu.

    On a viewset or application, set menu_count to a number or implement
    menu_count(self, request). Return None to omit the badge and 0 to show zero.
    """

    title = None
    icon: Icon | str = Icon("view_carousel")
    boost_disabled = False
    menu_count = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if isinstance(self.icon, str):
            self.icon = Icon(self.icon)

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)

        if name == "title" and attr is None:
            class_title = camel_case_to_title(
                strip_suffixes(
                    self.__class__.__name__, ["Viewset", "Admin", "App", "Flow"]
                )
            )
            if not class_title:
                raise ValueError("Application item needs a title")
            return class_title + "s"

        return attr

    def has_view_permission(self, user, obj=None):
        if hasattr(super(), "has_view_permission"):
            return super().has_view_permission(user, obj=obj)
        return True


class MenuItem:
    """A page of an application in its menu, see `menu_path`."""

    def __init__(self, url_name, title, icon, menu_count=None):
        self.url_name = url_name
        self.title = title
        self.icon = Icon(icon) if isinstance(icon, str) else icon
        self.menu_count = menu_count

    def has_view_permission(self, user, obj=None):
        return True


def menu_path(
    route,
    view,
    kwargs=None,
    name=None,
    *,
    title=None,
    icon="web_asset",
    menu_count=None,
):
    """
    Django's `path` for a page to list in the menu of its application.
    On a Site, declare `index_path` with it to put a home link above the menus.
    A menu_count callable receives the request when the item is visible.

    .. code-block:: python

        class DocsApp(Application):
            urlpatterns = [
                menu_path("", AboutView.as_view(), name="index", title="About"),
                menu_path("api/", ApiView.as_view(), name="api", icon="code"),
            ]
    """
    url_pattern = path(route, view, kwargs=kwargs, name=name)
    title = title or name.replace("_", " ").capitalize()
    url_pattern.menu_item = MenuItem(name, title, icon, menu_count)
    return url_pattern


class Application(IndexViewMixin, Viewset):
    title = ""
    icon: Icon | str = Icon("view_module")
    boost_disabled = False
    menu_count = None
    menu_template_name = "material/includes/app_menu.html"
    base_template_name = "material/base_page.html"
    permission = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if isinstance(self.icon, str):
            self.icon = Icon(self.icon)

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)

        if name == "title" and attr is not None and not attr:
            title = camel_case_to_title(
                strip_suffixes(
                    self.__class__.__name__,
                    ["Application", "Viewset", "Admin", "App", "Flow"],
                )
            )
            if not title:
                raise ValueError("Application needs a title")
            return title

        return attr

    def _get_resolver_extra(self):
        return {"viewset": self, "app": self}

    def get_context_data(self, request):
        return {}

    def has_view_permission(self, user, obj=None):
        if self.permission is not None:
            if callable(self.permission):
                return self.permission(user)
            return user.is_authenticated and user.has_perm(self.permission)
        return True

    def menu_items(self):
        """Show the application's own index before its child viewsets."""
        pages = [
            pattern.menu_item
            for pattern in self._urls_cache or ()
            if hasattr(pattern, "menu_item")
        ]
        yield from (page for page in pages if page.url_name == "index")
        for viewset in self._children:
            if isinstance(viewset, AppMenuMixin):
                yield viewset
        yield from (page for page in pages if page.url_name != "index")


BRAND_AREAS = ("menu", "bar")


class Site(IndexViewMixin, Viewset):
    """
    Applications under one menu.

    With `primary_color="#rrggbb"`, the colour of the brand, the site gets a
    colour scheme of its own, a light and a dark one, the way Google makes them
    from a colour. `secondary_color` is for the less prominent parts, by default
    it follows the primary one, `tertiary_color` is an accent for the main action
    of a page.

    `neutral_color` tints the surfaces independently of the primary colour.
    `brand_areas` names the parts of a page that are filled with the colour of
    the brand: "menu" and "bar". `logo` is a static file.
    """

    title = None
    icon = Icon("view_comfy")
    boost_disabled = False
    menu_count = None
    menu_template_name = "material/includes/site_menu.html"
    logo = None
    primary_color = None
    secondary_color = None
    tertiary_color = None
    neutral_color = None
    brand_areas = ()
    permission = None

    def __init__(self, *, title=None, **kwargs):
        super().__init__(**kwargs)

        if isinstance(self.icon, str):
            self.icon = Icon(self.icon)

        if title is not None:
            self.title = title

        if self.title is None:
            # pluralize class name
            self.title = camel_case_to_title(
                strip_suffixes(self.__class__.__name__, ["Site"])
            )
            if not self.title:
                self.title = "Django Material"

        if isinstance(self.brand_areas, str):
            self.brand_areas = (self.brand_areas,)
        for area in self.brand_areas:
            if area not in BRAND_AREAS:
                raise ValueError(f"No {area!r} in brand_areas, only {BRAND_AREAS}")

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)

        if name == "title" and attr is None:
            title = camel_case_to_title(
                strip_suffixes(self.__class__.__name__, ["Site"])
            )
            if not title:
                title = "Django Material"
            return title

        return attr

    def _get_resolver_extra(self):
        return {"viewset": self, "site": self}

    @property
    def theme_css(self):
        colors = (
            self.primary_color,
            self.secondary_color,
            self.tertiary_color,
            self.neutral_color,
        )
        if any(colors) or self.brand_areas:
            return theme_css(*colors)

    def get_branding(self, request):
        """
        The site to take the title, the logo and the colours from: this one or its
        parent. Override it for a brand that depends on the user.
        """
        if isinstance(self.parent, Site) and not (self.logo or self.theme_css):
            return self.parent.get_branding(request)
        return self

    def menu_items(self):
        for viewset in self._children:
            if isinstance(viewset, (Site, Application)):
                yield viewset

    def has_view_permission(self, user, obj=None):
        if self.permission is not None:
            return user.has_perm(self.permission)
        return True

    def register(self, app_class):
        app = app_class()
        app._parent = self
        self.viewsets.append(app)
        return app_class

    @cached_property
    def _viewset_models(self):
        result = {}

        queue = list(self._children)
        while queue:
            viewset = queue.pop(0)
            if (
                hasattr(viewset, "model")
                and hasattr(viewset, "get_object_url")
                and viewset.model not in result
            ):
                result[viewset.model] = viewset
            for child_viewset in viewset._children:
                if isinstance(child_viewset, Viewset):
                    queue.append(child_viewset)
        return result

    def get_absolute_url(self, request, obj):
        """Return the object's Material URL or None if access is denied.

        The first matching viewset in a breadth-first search chooses the page.
        If the model has several mounts, call the desired viewset's
        get_object_url(request, obj) directly. Missing routes raise NoReverseMatch.
        """
        model = type(obj)
        if model in self._viewset_models:
            viewset = self._viewset_models[model]
            if viewset.parent.has_view_permission(request.user):
                return viewset.get_object_url(request, obj)
        else:
            raise NoReverseMatch("Viewset for {} not found".format(model.__name__))
