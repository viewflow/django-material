# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from urllib.parse import urlsplit

from django.contrib.admin.utils import quote, unquote
from django.core.exceptions import FieldDoesNotExist, ImproperlyConfigured
from django.db.models import ForeignKey
from django.http import QueryDict
from django.urls import path, register_converter
from django.utils.translation import gettext_lazy as _

from material.urls import AppMenuMixin, Viewset, ViewsetMeta
from material.utils import DEFAULT, Icon, first_not_default, has_object_perm, viewprop
from material.views import (
    Action,
    CreateModelView,
    DeleteBulkActionView,
    DeleteModelView,
    DetailModelView,
    ListModelView,
    UpdateModelView,
)


class _ModelPKConverter:
    """Keep the primary key in one path segment, even when it contains a slash."""

    regex = "[^/]+"

    def to_url(self, value):
        value = str(value)
        # Browsers normalize dot segments and action/delete/ is the bulk action.
        if (
            value in (".", "..", "action")
            or value.startswith("~")
            or "/" in value
            or "\\" in value
        ):
            return "~" + quote(value)
        return value

    def to_python(self, value):
        # Only marked segments use admin quoting. SKU_2F144 is a literal key.
        return unquote(value[1:]) if value.startswith("~") else value


register_converter(_ModelPKConverter, "material_pk")


class BaseModelViewset(Viewset):
    """Mount a child on the parent's detail viewset with its foreign key::

        cities_path = route("<int:country_pk>/cities/", CityViewset(parent_field="country"))

    The route parameter identifies the parent. Keep the foreign key in the
    ModelForm for uniqueness checks. The view sets it and hides the input.
    A path such as "country__continent" keeps the country input visible
    and limits its choices to the current continent.
    """

    model = DEFAULT
    queryset = DEFAULT
    parent_field = None
    form_related_fields = ()

    def get_related_viewset(self, request, field):
        """Choose a sibling for a bound field enabled in form_related_fields.

        Override to choose a specific mount when the model has several routes.
        """
        matches = [
            child
            for child in getattr(self.parent, "children", ())
            if getattr(child, "model", None) is field.field.queryset.model
            and not child.extra_kwargs
        ]
        if len(matches) == 1:
            return matches[0]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        assert self.model is not DEFAULT, "No model specified for {}".format(self)

    def __getattribute__(self, name):
        attr = super(BaseModelViewset, self).__getattribute__(name)
        if name == "title" and attr is None:
            return self.model._meta.verbose_name_plural.capitalize()
        elif name == "app_name" and attr is None:
            return self.model._meta.object_name.lower()
        return attr

    def _get_urls(self):
        if self.parent_field:
            model = self.model
            for name in self.parent_field.split("__"):
                try:
                    field = model._meta.get_field(name)
                except FieldDoesNotExist:
                    field = None
                if not isinstance(field, ForeignKey) or field.name != name:
                    raise ImproperlyConfigured(
                        f"parent_field must follow foreign keys, got {self.parent_field!r}."
                    )
                model = field.related_model
            if (
                not hasattr(self.parent, "detail_view_class")
                or model is not self.parent.model
                or len(self.extra_kwargs or ()) != 1
                or "pk" in self.extra_kwargs
            ):
                raise ImproperlyConfigured(
                    "parent_field requires a foreign key to the parent detail "
                    "viewset and a route with one parameter distinct from pk."
                )
        return super()._get_urls()

    def filter_kwargs(self, view_class, /, *defaults, **kwargs):
        common = {
            "model": self.model,
            "viewset": self,
            "queryset": DEFAULT if hasattr(self, "get_queryset") else self.queryset,
        }
        return super().filter_kwargs(view_class, common, *defaults, **kwargs)

    @property
    def index_path(self):
        return path("", self.list_view, name="index")

    """
    List
    """
    list_view_class = ListModelView
    list_columns = DEFAULT
    # A tuple of columns to edit together on one page. Use ordinary model
    # fields outside list_object_link_columns, e.g. ("quantity", "available").
    list_editable = DEFAULT
    list_optimistic_locking = DEFAULT
    list_group_by = DEFAULT
    list_group_aggregates = DEFAULT
    list_paginate_by_group = DEFAULT
    list_groups_collapsed = DEFAULT
    list_group_accordion = DEFAULT
    list_paginate_by = DEFAULT
    list_object_link_columns = DEFAULT
    list_page_actions = DEFAULT
    list_filterset_class = DEFAULT
    list_filterset_initial = DEFAULT
    list_filter_fields = DEFAULT
    list_filter_counts = DEFAULT
    list_date_hierarchy = None
    list_search_fields = DEFAULT
    list_ordering_fields = DEFAULT
    list_sortable_by = DEFAULT

    def has_view_permission(self, user, obj=None):
        if has_object_perm(user, "view", self.model, obj=obj):
            return True
        if hasattr(self, "has_change_permission"):
            return self.has_change_permission(user, obj=obj)
        return False

    def get_list_page_actions(self, request, *actions):
        return (*self.list_page_actions, *actions)

    def get_success_url(self, request, obj=None):
        url = self.reverse(
            "index", kwargs=self.get_route_kwargs(request.resolver_match)
        )
        # The browser supplies the list parameters, never the destination.
        if query := request.POST.get("_list_query"):
            parts = urlsplit(url)
            params = QueryDict(query, mutable=True)
            params.update(QueryDict(parts.query))
            return parts._replace(query=params.urlencode()).geturl()
        return url

    def get_list_view_kwargs(self, **kwargs):
        defaults = {
            "columns": self.list_columns,
            "editable": self.list_editable,
            "optimistic_locking": self.list_optimistic_locking,
            "group_by": self.list_group_by,
            "group_aggregates": self.list_group_aggregates,
            "paginate_by_group": self.list_paginate_by_group,
            "groups_collapsed": self.list_groups_collapsed,
            "group_accordion": self.list_group_accordion,
            "paginate_by": self.list_paginate_by,
            "object_link_columns": self.list_object_link_columns,
            "filterset_class": self.list_filterset_class,
            "filterset_initial": self.list_filterset_initial,
            "filter_fields": self.list_filter_fields,
            "filter_counts": self.list_filter_counts,
            "search_fields": self.list_search_fields,
            "ordering": self.list_ordering_fields,
            "sortable_by": self.list_sortable_by,
        }
        options = {**self.list_view_kwargs, **kwargs}
        return self.filter_kwargs(self.list_view_class, defaults, **options)

    @viewprop
    def list_view_kwargs(self):
        return {}

    @viewprop
    def list_view(self):
        return self.list_view_class.as_view(**self.get_list_view_kwargs())

    @property
    def list_path(self):
        return path("", self.list_view, name="list")


class ListBulkActionsMixin(metaclass=ViewsetMeta):
    list_bulk_actions = DEFAULT

    def get_list_bulk_actions(self, request, *actions):
        if self.list_bulk_actions is not DEFAULT:
            actions = (*self.list_bulk_actions, *actions)
        return actions


class CreateViewMixin(metaclass=ViewsetMeta):
    create_view_class = CreateModelView
    create_form_layout = DEFAULT
    create_form_class = DEFAULT
    create_form_widgets = DEFAULT

    def has_add_permission(self, user):
        return has_object_perm(user, "add", self.model)

    def get_create_view_kwargs(self, **kwargs):
        defaults = {
            "form_class": first_not_default(
                self.create_form_class, getattr(self, "form_class", DEFAULT)
            ),
            "form_widgets": first_not_default(
                self.create_form_widgets, getattr(self, "form_widgets", DEFAULT)
            ),
            "layout": first_not_default(
                self.create_form_layout, getattr(self, "form_layout", DEFAULT)
            ),
        }
        options = {**self.create_view_kwargs, **kwargs}
        return self.filter_kwargs(self.create_view_class, defaults, **options)

    def get_list_page_actions(self, request, *actions):
        if self.has_add_permission(request.user):
            add_action = Action(
                name=_("Add new"),
                url=self.reverse(
                    "add", kwargs=self.get_route_kwargs(request.resolver_match)
                ),
                icon=Icon("add"),
                fab=True,
            )
            actions = (add_action, *actions)
        return super().get_list_page_actions(request, *actions)

    @viewprop
    def create_view_kwargs(self):
        return {}

    @viewprop
    def create_view(self):
        return self.create_view_class.as_view(**self.get_create_view_kwargs())

    @property
    def create_path(self):
        return path("add/", self.create_view, name="add")


class UpdateViewMixin(metaclass=ViewsetMeta):
    update_view_class = UpdateModelView
    update_page_actions = DEFAULT

    update_form_layout = DEFAULT
    update_form_class = DEFAULT
    update_form_widgets = DEFAULT

    form_layout = DEFAULT
    form_class = DEFAULT
    form_widgets = DEFAULT

    def has_change_permission(self, user, obj=None):
        return has_object_perm(user, "change", self.model, obj=obj)

    def get_update_view_kwargs(self, **kwargs):
        defaults = {
            "form_class": first_not_default(self.update_form_class, self.form_class),
            "form_widgets": first_not_default(
                self.update_form_widgets, self.form_widgets
            ),
            "layout": first_not_default(self.update_form_layout, self.form_layout),
        }
        options = {**self.update_view_kwargs, **kwargs}
        return self.filter_kwargs(self.update_view_class, defaults, **options)

    @viewprop
    def update_view_kwargs(self):
        return {}

    @viewprop
    def update_view(self):
        return self.update_view_class.as_view(**self.get_update_view_kwargs())

    @property
    def update_path(self):
        return path("<material_pk:pk>/change/", self.update_view, name="change")

    def get_update_page_actions(self, request, obj, *actions):
        if self.update_page_actions is not DEFAULT:
            actions = (*self.update_page_actions, *actions)
        return actions


class ModelViewset(
    ListBulkActionsMixin,
    CreateViewMixin,
    UpdateViewMixin,
    AppMenuMixin,
    BaseModelViewset,
):
    """List/Create/Update/Delete for a model."""

    # "continue", "add_another" and "save_as_new". The last one submits
    # edits to create_form_class. Include only the fields and inline formsets
    # that may be copied there. Omitted fields use their model defaults.
    form_save_actions = ()
    # Repeat the Save button and its permitted actions beside the page title.
    save_on_top = False

    def get_object_url(self, request, obj):
        if self.has_change_permission(request.user, obj):
            kwargs = self.get_route_kwargs(request.resolver_match, pk=obj.pk)
            return self.reverse("change", kwargs=kwargs)


class DeleteViewMixin(metaclass=ViewsetMeta):
    delete_view_class = DeleteModelView
    delete_confirmation_max_display = 25

    def has_delete_permission(self, user, obj=None):
        return has_object_perm(user, "delete", self.model, obj=obj)

    """
    Bulk delete
    """
    bulk_delete_view_class = DeleteBulkActionView

    def get_bulk_delete_view_kwargs(self, **kwargs):
        defaults = {
            "filterset_class": self.list_filterset_class,
            "filterset_initial": self.list_filterset_initial,
            "filter_fields": self.list_filter_fields,
            "search_fields": self.list_search_fields,
        }
        options = {**self.bulk_delete_view_kwargs, **kwargs}
        return self.filter_kwargs(self.bulk_delete_view_class, defaults, **options)

    @viewprop
    def bulk_delete_view_kwargs(self):
        return {}

    @viewprop
    def bulk_delete_view(self):
        return self.bulk_delete_view_class.as_view(**self.get_bulk_delete_view_kwargs())

    @property
    def bulk_delete_path(self):
        return path("action/delete/", self.bulk_delete_view, name="bulk_delete")

    def get_list_bulk_actions(self, request, *actions):
        if self.has_delete_permission(request.user):
            bulk_delete_action = Action(
                name=_("Delete"),
                url=self.reverse(
                    "bulk_delete", kwargs=self.get_route_kwargs(request.resolver_match)
                ),
                icon=Icon("delete"),
            )
            actions = (bulk_delete_action, *actions)
        return super().get_list_bulk_actions(request, *actions)

    """
    Delete single object
    """

    def get_delete_view_kwargs(self, **kwargs):
        options = {**self.delete_view_kwargs, **kwargs}
        return self.filter_kwargs(self.delete_view_class, **options)

    @viewprop
    def delete_view_kwargs(self):
        return {}

    @viewprop
    def delete_view(self):
        return self.delete_view_class.as_view(**self.get_delete_view_kwargs())

    @property
    def delete_path(self):
        return path("<material_pk:pk>/delete/", self.delete_view, name="delete")

    def get_update_page_actions(self, request, obj, *actions):
        if self.has_delete_permission(
            request.user, obj=obj
        ) and self.has_view_permission(request.user, obj=obj):
            actions = (
                Action(
                    name=_("Delete"),
                    url=self.reverse(
                        "delete",
                        kwargs=self.get_route_kwargs(request.resolver_match, pk=obj.pk),
                    ),
                    icon=Icon("delete"),
                ),
                *actions,
            )
        return super().get_update_page_actions(request, obj, *actions)


class DetailViewMixin(metaclass=ViewsetMeta):
    def get_object_url(self, request, obj):
        if self.has_view_permission(request.user, obj):
            kwargs = self.get_route_kwargs(request.resolver_match, pk=obj.pk)
            return self.reverse("detail", kwargs=kwargs)

    def get_success_url(self, request, obj=None):
        if (
            obj is not None
            and obj.pk is not None
            and self.has_view_permission(request.user, obj)
        ):
            kwargs = self.get_route_kwargs(request.resolver_match, pk=obj.pk)
            return self.reverse("detail", kwargs=kwargs)
        return super().get_success_url(request, obj)

    """
    Detail
    """
    detail_view_class = DetailModelView
    detail_fields = DEFAULT
    detail_layout = DEFAULT
    detail_page_actions = DEFAULT
    detail_page_object_actions = DEFAULT

    def get_detail_view_kwargs(self, **kwargs):
        defaults = {
            "fields": self.detail_fields,
            "layout": self.detail_layout,
        }
        options = {**self.detail_view_kwargs, **kwargs}
        return self.filter_kwargs(self.detail_view_class, defaults, **options)

    @viewprop
    def detail_view_kwargs(self):
        return {}

    @viewprop
    def detail_view(self):
        return self.detail_view_class.as_view(**self.get_detail_view_kwargs())

    @property
    def detail_path(self):
        return path("<material_pk:pk>/detail/", self.detail_view, name="detail")

    def get_detail_page_actions(self, request, obj, *actions):
        if hasattr(self, "has_delete_permission") and self.has_delete_permission(
            request.user,
            obj=obj,
        ):
            actions = (
                Action(
                    name=_("Delete"),
                    url=self.reverse(
                        "delete",
                        kwargs=self.get_route_kwargs(request.resolver_match, pk=obj.pk),
                    ),
                    icon=Icon("delete"),
                ),
                *actions,
            )
        if self.detail_page_actions is not DEFAULT:
            actions = (*self.detail_page_actions, *actions)
        return actions

    def get_detail_page_object_actions(self, request, obj, *actions):
        if self.detail_page_object_actions is not DEFAULT:
            return (*self.detail_page_object_actions, *actions)
        return actions


class ReadonlyModelViewset(
    DetailViewMixin, ListBulkActionsMixin, AppMenuMixin, BaseModelViewset
):
    """
    Readonly model viewset with List and object details view only
    """
