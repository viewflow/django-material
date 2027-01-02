# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

import datetime
import decimal
import sys
from copy import copy
from inspect import getattr_static

from django.contrib.auth.decorators import login_required
from django.core.exceptions import (
    FieldDoesNotExist,
    ImproperlyConfigured,
    ObjectDoesNotExist,
    PermissionDenied,
)
from django.core.paginator import BasePaginator, EmptyPage, Page, Paginator
from django.db import models
from django.db.models.constants import LOOKUP_SEP
from django.forms.utils import pretty_name
from django.utils import formats, timezone
from django.utils.decorators import method_decorator
from django.utils.encoding import force_str
from django.utils.functional import cached_property
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.views import generic
from django.views.decorators.vary import vary_on_headers

from material.utils import Icon, _order_for_pagination, _raster_summary, has_object_perm
from .base import _ViewsetQuerysetMixin
from .columns import Column, column_declarations, column_flags
from .filters import FilterableViewMixin
from .list_edit import EditableListViewMixin
from .list_group import GroupedListViewMixin
from .search import SearchableViewMixin


def display(
    *, description=None, ordering=None, boolean=None, empty_value=None, column_type=None
):
    """Describe a column on a list view, viewset or model method.

    Use a model field path or an ORM expression for ordering. Only None
    gets the empty value. For a model property, put @property above @display.

        @display(description="Area", ordering="area", column_type="numeric")
        def area_km2(self, obj):
            return obj.area
    """

    def decorate(method):
        target = method.fget if isinstance(method, property) else method
        if description is not None:
            target.short_description = description
        if ordering is not None:
            target.orderby_column = ordering
        if boolean is not None:
            target.boolean = boolean
        if empty_value is not None:
            target.empty_value = empty_value
        if column_type is not None:
            target.column_type = column_type
        return method

    return decorate


def _get_method_attr(data_source, method_name, attr_name, default=None):
    attr = getattr(data_source, method_name)
    try:
        return getattr(attr, attr_name)
    except AttributeError:
        if isinstance(attr, property) and hasattr(attr, "fget"):
            return getattr(attr.fget, attr_name, default)
    return default


def orderby_prefix(orderby):
    """Base sort direction declared by a column's ``orderby()`` value.

    Returns ``"-"`` for a descending default and ``""`` otherwise. Works for
    both string orderings (``"-created"``) and query expressions (an
    ``OrderBy`` built with ``.desc()``); a plain expression -- e.g.
    ``Cast("data__price", ...)`` for a JSONField key -- defaults to
    ascending.
    """
    if isinstance(orderby, str):
        return orderby.rpartition("-")[1]
    return "-" if getattr(orderby, "descending", False) else ""


class BaseColumn(object):
    def __init__(self, attr_name):
        self.attr_name = attr_name

    def get_value(self, obj):
        raise NotImplementedError("subclasses must implement this method.")

    def header(self):
        raise NotImplementedError("subclasses must implement this method")

    def column_type(self):
        raise NotImplementedError("subclasses must implement this method")

    def orderby(self):
        raise NotImplementedError("subclasses must implement this method")

    def format_value(self, obj, value):
        if value is None:
            return ""
        elif isinstance(value, datetime.datetime):
            return formats.localize(timezone.template_localtime(value))
        elif isinstance(value, (datetime.date, datetime.time)):
            return formats.localize(value)
        elif isinstance(value, (int, float, decimal.Decimal)):
            return formats.number_format(value)
        elif isinstance(value, (list, tuple)):
            return ", ".join(force_str(v) for v in value)
        else:
            return force_str(value)


class ModelFieldColumn(BaseColumn):
    """
    Retrieve a field value from a model.

    Field verbose name would be use as a label.
    """

    NUMBER_FIELD_TYPES = (
        models.IntegerField,
        models.DecimalField,
        models.FloatField,
    )

    BOOLEAN_FIELD_TYPES = (models.BooleanField, models.NullBooleanField)

    def __init__(self, model_field):
        super().__init__(model_field.name)
        self.model_field = model_field

    def get_value(self, obj):
        return getattr(obj, self.model_field.name)

    def header(self):
        try:
            return self.model_field.verbose_name.capitalize()
        except AttributeError:
            # field is likely a ForeignObjectRel
            return self.model_field.related_model._meta.verbose_name.capitalize()

    def column_type(self):
        if isinstance(self.model_field, ModelFieldColumn.NUMBER_FIELD_TYPES):
            return "numeric"
        elif isinstance(self.model_field, ModelFieldColumn.BOOLEAN_FIELD_TYPES):
            return "boolean"
        return "text"

    def orderby(self):
        return self.attr_name

    def format_value(self, obj, value):
        if getattr(self.model_field, "flatchoices", None):
            return dict(self.model_field.flatchoices).get(value, "")
        elif (
            value is not None
            and getattr(self.model_field, "geom_type", None) == "RASTER"
        ):
            return _raster_summary(value)
        elif isinstance(self.model_field, ModelFieldColumn.BOOLEAN_FIELD_TYPES):
            if value is None:
                return ""  # Icon("remove")
            elif value is True:
                return Icon("check", label=_("Yes"))
            else:
                return Icon("close", label=_("No"))
        else:
            return super().format_value(obj, value)


class _RelatedFieldColumn(ModelFieldColumn):
    """Use the last field for formatting and the whole path for links and ordering."""

    def __init__(self, model, name):
        self.accessors = []
        parts = name.split(LOOKUP_SEP)
        for index, part in enumerate(parts):
            if model is None or not part:
                raise FieldDoesNotExist(name)
            field = model._meta.pk if part == "pk" else model._meta.get_field(part)
            model = field.related_model
            if (
                field.hidden
                or field.many_to_many
                or field.one_to_many
                or (field.is_relation and model is None)
            ):
                raise FieldDoesNotExist(name)
            # Reverse one-to-one relations can have different query and Python names.
            if isinstance(field, models.OneToOneRel):
                self.accessors.append(field.get_accessor_name())
            else:
                self.accessors.append(field.name if index < len(parts) - 1 else part)

        super().__init__(field)
        self.attr_name = name
        # A final foreign key needs its object, but its raw ID does not.
        target = field.is_relation and part == field.name
        self.prefetch = LOOKUP_SEP.join(
            self.accessors if target else self.accessors[:-1]
        )

    def get_value(self, obj):
        for accessor in self.accessors:
            if obj is None:
                return None
            try:
                obj = getattr(obj, accessor)
            except ObjectDoesNotExist:
                return None
        return obj


def _model_column(model, name):
    if LOOKUP_SEP in name:
        return _RelatedFieldColumn(model, name)
    return ModelFieldColumn(model._meta.get_field(name))


class DataSourceColumn(BaseColumn):
    """
    Retrieve attribute value from external data source.

    Data source attribute could be a property or callable.
    For a callable, to get the value it would be called with model
    instance.
    """

    def __init__(self, data_source, attr_name, verbose_name=None):
        super().__init__(attr_name)
        self.verbose_name = verbose_name
        self.data_source = data_source

    def _get_attr_boolean(self):
        return _get_method_attr(self.data_source, self.attr_name, "boolean", False)

    def _get_attr_empty_value(self):
        return _get_method_attr(self.data_source, self.attr_name, "empty_value")

    def get_value(self, obj):
        attr = getattr(self.data_source, self.attr_name)
        return attr(obj) if callable(attr) else attr

    def header(self):
        if self.verbose_name is not None:
            return self.verbose_name
        attr = getattr(self.data_source, self.attr_name)
        if hasattr(attr, "short_description"):
            return attr.short_description
        elif isinstance(attr, property) and hasattr(attr, "fget"):
            if hasattr(attr.fget, "short_description"):
                return attr.fget.short_description
            else:
                return pretty_name(self.attr_name)
        elif callable(attr):
            return "--" if attr.__name__ == "<lambda>" else pretty_name(attr.__name__)
        else:
            return pretty_name(self.attr_name)

    def column_type(self):
        is_boolean = _get_method_attr(self.data_source, self.attr_name, "boolean", None)
        if is_boolean:
            return "boolean"
        return _get_method_attr(self.data_source, self.attr_name, "column_type", "text")

    def orderby(self):
        return _get_method_attr(
            self.data_source, self.attr_name, "orderby_column", None
        )

    def format_value(self, obj, value):
        if value is None:
            return super().format_value(obj, self._get_attr_empty_value())
        if self._get_attr_boolean():
            if value is True:
                return Icon("check", label=_("Yes"))
            return Icon("close", label=_("No"))
        return super().format_value(obj, value)


class ObjectAttrColumn(DataSourceColumn):
    """
    Retrieve attribute value from a model instance.

    If object attribute is a callable, to get the value it would be
    called without any arguments.
    """

    def get_value(self, obj):
        attr = getattr(obj, self.attr_name)
        if callable(attr):
            return attr()
        return attr


def _column_source(spec, model, view, viewset):
    """Resolve an explicit source without invoking a descriptor during checks."""
    name = spec.source
    if spec.kind == "field":
        try:
            return _RelatedFieldColumn(model, name)
        except FieldDoesNotExist:
            raise ImproperlyConfigured(
                f"Column {spec.name!r}: unknown or multi-valued field {name!r} on {model._meta.label}."
            ) from None
    if spec.kind == "annotation":
        # get_queryset(request) can add the annotation at request time.
        return None
    if spec.kind == "value":
        label = getattr(name, "short_description", pretty_name(spec.name))
        return DataSourceColumn(spec, "source", label)
    owner = {"model": model, "view": view, "viewset": viewset}[spec.kind]
    if owner is None or getattr_static(owner, name, None) is None:
        raise ImproperlyConfigured(
            f"Column {spec.name!r}: unknown {spec.kind} attribute {name!r}."
        )
    if spec.kind == "model":
        return ObjectAttrColumn(model, name)
    return DataSourceColumn(owner, name)


class _DeclaredColumn(BaseColumn):
    """Keep the public key separate from a source bound to the current view."""

    def __init__(self, spec, view):
        super().__init__(spec.name)
        self.spec = spec
        self.source = _column_source(spec, view.model, view, view.viewset)
        self.prefetch = getattr(self.source, "prefetch", None)
        self.template_name = spec.template_name
        self.width_classes = spec.width_classes
        self.priority = spec.priority

    def get_value(self, obj):
        if self.source is not None:
            return self.source.get_value(obj)
        try:
            return vars(obj)[self.spec.source]
        except KeyError:
            raise ImproperlyConfigured(
                f"Column {self.attr_name!r}: missing queryset annotation {self.spec.source!r}."
            ) from None

    def header(self):
        if self.spec.description is not None:
            return self.spec.description
        return self.source.header() if self.source else pretty_name(self.attr_name)

    def column_type(self):
        if self.spec.boolean:
            return "boolean"
        if self.spec.column_type is not None:
            return self.spec.column_type
        kind = self.source.column_type() if self.source else "text"
        if kind == "boolean" and self.spec.boolean is False:
            return "text"
        return kind

    def orderby(self):
        if self.spec.ordering is not None:
            return None if self.spec.ordering is False else self.spec.ordering
        return self.source.orderby() if self.source else self.spec.source

    def format_value(self, obj, value):
        if value is None:
            if self.spec.empty_value is None and self.source is not None:
                return self.source.format_value(obj, value)
            return super().format_value(obj, self.spec.empty_value)
        if self.spec.formatter is not None:
            return self.spec.formatter(value)
        if self.spec.boolean is True:
            return (
                Icon("check", label=_("Yes")) if value else Icon("close", label=_("No"))
            )
        if self.source is None or self.spec.boolean is False:
            return super().format_value(obj, value)
        return self.source.format_value(obj, value)


def _column_ordering(ordering, reverse):
    """Apply a requested direction without mutating the column definition."""
    if isinstance(ordering, str):
        if not reverse:
            return ordering
        return ordering[1:] if ordering.startswith("-") else "-" + ordering
    if isinstance(ordering, models.OrderBy):
        return ordering.copy().reverse_ordering() if reverse else ordering
    if hasattr(ordering, "asc"):
        return ordering.desc() if reverse else ordering.asc()
    return ordering


class OrderableListViewMixin(object):
    """Allow interactive ordering by visible column names in sortable_by.

    None allows every column with an ordering. An empty collection disables
    interactive ordering. The application's default ordering is independent.
    """

    ordering = None
    ordering_kwarg = "_orderby"
    sortable_by = None

    @cached_property
    def sortable_columns(self):
        allowed = self.sortable_by
        if isinstance(allowed, str):
            allowed = (allowed,)
        return {
            name: column
            for name, column in self.list_columns.items()
            if (allowed is None or name in allowed) and column.orderby() is not None
        }

    @cached_property
    def requested_ordering(self):
        """Keep the first valid term for each column in request order."""
        terms = {}
        for term in self.request.GET.get(self.ordering_kwarg, "").split(","):
            if not term:
                continue
            column = self.sortable_columns.get(term.removeprefix("-"))
            if column is not None:
                terms.setdefault(column, term)
        return terms

    def get_ordering(self):
        """Use the configured order when no valid columns were requested."""
        if self.requested_ordering:
            return [
                _column_ordering(column.orderby(), term.startswith("-"))
                for column, term in self.requested_ordering.items()
            ]

        ordering = []
        if isinstance(self.ordering, (list, tuple)):
            ordering.extend(self.ordering)
        elif isinstance(self.ordering, str) or hasattr(
            self.ordering, "resolve_expression"
        ):
            ordering.append(self.ordering)

        # Without a view ordering the queryset already has its own order.
        if ordering and isinstance(self.queryset, models.QuerySet):
            ordering.extend(self.queryset.query.order_by)
        return ordering

    def paginate_queryset(self, queryset, page_size):
        """Break ties on the final queryset, after filtering and custom ordering.

        Keep expressions and directions as declared. Append -pk unless Django
        recognizes a total order. Random ordering remains random. Sliced and
        combined queries, projections, distinct(*fields) and extra(order_by=...)
        must provide their own stable ordering.
        """
        return super().paginate_queryset(_order_for_pagination(queryset), page_size)

    @cached_property
    def columns_order(self):
        """Sort directions for the interactive headers, in priority order."""
        ordering = {}
        if self.requested_ordering:
            for column, term in self.requested_ordering.items():
                descending = orderby_prefix(column.orderby()) == "-"
                if term.startswith("-"):
                    descending = not descending
                ordering[column] = "desc" if descending else "asc"
            return ordering

        # Search can replace the default order with relevance.
        queryset = getattr(self, "object_list", None)
        raw_ordering = (
            queryset.query.order_by
            if isinstance(queryset, models.QuerySet)
            else self.get_ordering()
        )
        for term in raw_ordering:
            if not isinstance(term, str):
                continue
            name = term.removeprefix("-")
            direction = "desc" if term.startswith("-") else "asc"
            for column in self.sortable_columns.values():
                value = column.orderby()
                if isinstance(value, str) and value.removeprefix("-") == name:
                    ordering.setdefault(column, direction)
        return ordering


class BulkActionsMixin(object):
    bulk_actions = None

    def get_bulk_actions(self, *actions):
        if self.viewset is not None and hasattr(self.viewset, "get_list_bulk_actions"):
            actions = self.viewset.get_list_bulk_actions(self.request) + actions
        if self.bulk_actions:
            actions = self.bulk_actions + actions
        return actions


class _ListPaginator(Paginator):
    def page(self, number):
        # A save or deletion can remove the last page while its form is open.
        if isinstance(number, int):
            number = min(number, self.num_pages)
        return super().page(number)


class _NoCountPage(Page):
    def __init__(self, rows, number, paginator):
        self._has_next = len(rows) > paginator.per_page + paginator.orphans
        if self._has_next:
            del rows[paginator.per_page :]
        super().__init__(rows, number, paginator)

    def has_next(self):
        return self._has_next

    def next_page_number(self):
        if not self.has_next():
            raise EmptyPage(self.paginator.error_messages["no_results"])
        return self.number + 1

    def start_index(self):
        return super().start_index() if self else 0

    def end_index(self):
        return (self.number - 1) * self.paginator.per_page + len(self)


class NoCountPaginator(BasePaginator):
    """Previous and next pages from a bounded slice, without a total or last page.

    Set paginator_class on a list view or pass it in list_view_kwargs on a
    viewset. Page numbers still use offsets, so deep pages can be expensive.
    """

    count = num_pages = None

    def validate_number(self, number):
        return self._validate_number(number, sys.maxsize // self.per_page)

    def _rows(self, number):
        start = (number - 1) * self.per_page
        return list(self.object_list[start : start + self.per_page + self.orphans + 1])

    def page(self, number):
        number = self.validate_number(number)
        rows = self._rows(number)
        # A save or deletion may have removed the last page. Retry once.
        if number > 1 and len(rows) <= self.orphans:
            number -= 1
            rows = self._rows(number)
        if (number > 1 and len(rows) <= self.orphans) or (
            not rows and not self.allow_empty_first_page
        ):
            raise EmptyPage(self.error_messages["no_results"])
        return _NoCountPage(rows, number, self)


class BaseListModelView(_ViewsetQuerysetMixin, generic.ListView):
    viewset = None
    columns = None
    object_link_columns = None
    paginate_by = 25
    paginator_class = _ListPaginator

    page_actions = None

    empty_value_display = ""

    def has_view_permission(self, user, obj=None):
        if self.viewset is not None:
            return self.viewset.has_view_permission(user, obj=obj)
        else:
            return has_object_perm(
                user, "view", self.model, obj=obj
            ) or has_object_perm(user, "change", self.model, obj=obj)

    def get_columns(self):
        if self.columns is None:
            return ["__str__"]
        return self.columns

    @cached_property
    def column_declarations(self):
        return column_declarations(self.get_columns())

    @cached_property
    def get_object_link_columns(self):
        return column_flags(self.column_declarations, self.object_link_columns, "link")

    def get_column_def(self, attr_name):
        opts = self.model._meta

        # object printable string representation
        if attr_name == "__str__":
            return ObjectAttrColumn(
                self.model, attr_name, opts.verbose_name.capitalize()
            )

        # a method from view or viewset
        data_sources = [self, self.viewset] if self.viewset is not None else [self]
        for data_source in data_sources:
            if hasattr(data_source, attr_name):
                return DataSourceColumn(data_source, attr_name)

        # an object field
        try:
            return _model_column(self.model, attr_name)
        except FieldDoesNotExist:
            pass

        # a method from object
        if hasattr(self.model, attr_name):
            return ObjectAttrColumn(self.model, attr_name)

        raise ValueError(f"Unknown column {attr_name!r} on {opts.label}")

    def get_object_url(self, obj):
        if self.viewset is not None and hasattr(self.viewset, "get_object_url"):
            return self.viewset.get_object_url(self.request, obj)
        else:
            if hasattr(obj, "get_absolute_url") and self.has_view_permission(
                self.request.user, obj
            ):
                return obj.get_absolute_url()

    @cached_property
    def list_columns(self):
        return {
            name: (
                _DeclaredColumn(item, self)
                if isinstance(item, Column)
                else self.get_column_def(name)
            )
            for name, item in self.column_declarations.items()
        }

    def format_value(self, obj, column, value):
        result = column.format_value(obj, value)
        if column.attr_name in self.get_object_link_columns:
            url = self.get_object_url(obj)
            if url:
                result = format_html('<a href="{}">{}</a>', url, result)
        return result

    def get_page_data(self, page):
        """Formatted page data for a table.

        Each row pairs the object with (column, value) cells. An editable
        cell contains a bound field instead of a formatted value.
        """
        # Batch missing relations on this page only. Django skips objects already
        # loaded by the application's select_related() or prefetch_related().
        paths = [
            column.prefetch
            for column in self.list_columns.values()
            if getattr(column, "prefetch", None)
        ]
        if paths:
            page = list(page)
            models.prefetch_related_objects(page, *paths)
        edit_forms = getattr(self, "edit_forms", None)
        for obj in page:
            form = edit_forms.get(obj.pk) if edit_forms else None
            row = []
            for name, column in self.list_columns.items():
                if form is not None and name in self.editable_columns:
                    value = form[name]
                else:
                    value = self.format_value(obj, column, column.get_value(obj))
                row.append((column, value))
            yield obj, row

    def get_page_actions(self, *actions):
        if self.viewset is not None and hasattr(self.viewset, "get_list_page_actions"):
            actions = self.viewset.get_list_page_actions(self.request) + actions
        if self.page_actions:
            actions = self.page_actions + actions
        return actions

    def get_template_names(self):
        """
        Return a list of template names to be used for the view.

        If `self.template_name` undefined, uses::
             [<app_label>/<model_label>_list.html,
              'material/views/list.html']
        """
        if self.template_name is None:
            opts = self.model._meta
            return [
                "{}/{}{}.html".format(
                    opts.app_label, opts.model_name, self.template_name_suffix
                ),
                "material/views/list.html",
            ]
        return [self.template_name]

    def dispatch(self, request, *args, **kwargs):
        if not self.has_view_permission(self.request.user):
            raise PermissionDenied

        return super().dispatch(request, *args, **kwargs)


@method_decorator(login_required, name="dispatch")
class ListModelView(
    EditableListViewMixin,
    BulkActionsMixin,
    GroupedListViewMixin,
    OrderableListViewMixin,
    SearchableViewMixin,
    FilterableViewMixin,
    BaseListModelView,
):
    """Render a list of objects.

    In columns, follow foreign keys and one-to-one fields with __, for
    example ("name", "country__code"). Use a method for a collection.

    Customize a display cell in <app>/<model>_list.html. Select the column
    by column.attr_name. The formatted value can already include a link to
    the object, so use the row object directly for a file link::

        {% extends "material/views/list.html" %}
        {% block list-cell-value %}
          {% if column.attr_name != "invoice" %}
            {{ block.super }}
          {% elif obj.invoice %}
            <a href="{{ obj.invoice.url }}" hx-boost="false">{{ obj.invoice.name }}</a>
          {% endif %}
        {% endblock %}

    To expand a row, supply a template in the list-row-detail block.
    Omit the template for rows with no extra information. The disclosure
    also shows any columns hidden on a narrow screen::

        {% block list-row-detail %}
          {% if obj.notes %}
            <template data-row-detail="Notes">{{ obj.notes }}</template>
          {% endif %}
        {% endblock %}

    Use max_show_all to let users see small results on one page, and
    show_full_result_count to include the size of the unfiltered list.
    Both require a paginator with a count and are off by default.

    Embed independent read-only tables in another Material page. Each src
    is a normal list URL, including any initial filters and ordering::

        {% include "material/includes/table.html" with src=cities_url title="Cities" %}
    """

    max_show_all = 0
    show_full_result_count = False
    table_only = False

    @method_decorator(vary_on_headers("X-Material-Table"))
    def get(self, request, *args, **kwargs):
        if request.headers.get("X-Material-Table") == "1":
            # Keep the normal queryset, permission checks and pagination. Only
            # the full page has forms for editing rows and running actions.
            self.table_only = True
            self.template_name = "material/views/list.html#table"
            self.editable_columns = ()
        return super().get(request, *args, **kwargs)

    def paginate_queryset(self, queryset, page_size):
        result = super().paginate_queryset(queryset, page_size)
        paginator, _, _, paginated = result
        self.can_show_all = (
            paginated
            and not (self.group_by and self.paginate_by_group)
            and self.max_show_all > 0
            and paginator.count is not None
            and paginator.count <= self.max_show_all
        )
        self.showing_all = self.can_show_all and self.request.GET.get("_all") == "1"
        if self.showing_all:
            # Keep the bound even if rows arrive between the count and the SELECT.
            return paginator, None, paginator.object_list[: self.max_show_all], False
        return result

    @cached_property
    def full_result_count(self):
        if not self.show_full_result_count or not (
            (self.search_enabled() and self.get_search_term())
            or (self.period and self.period.value)
            or self.has_active_filters
        ):
            return None
        # Reapply the same view and FilterSet restrictions without input.
        view = copy(self)
        view.filterset_data = {}
        view.filterset_initial = None
        view.get_search_term = lambda: None
        return view.get_queryset().count()
