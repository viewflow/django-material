"""One level of list groups with totals over all matching objects."""

from decimal import Decimal

from django.core.exceptions import FieldDoesNotExist, ImproperlyConfigured
from django.core.paginator import Page
from django.db import models
from django.forms.utils import pretty_name
from django.utils import formats
from django.utils.functional import cached_property

from material.utils import _order_for_pagination


def group_field(model, name):
    try:
        field = model._meta.get_field(name)
    except FieldDoesNotExist:
        field = None
    if not field or not field.concrete or field.many_to_many:
        raise ImproperlyConfigured(
            f"Expected a single-valued model field for group_by, got {name!r}."
        )
    return field


class GroupedListViewMixin:
    """Keep groups together while allowing interactive ordering within them."""

    group_by = None
    group_aggregates = None
    paginate_by_group = False
    groups_collapsed = False
    group_accordion = False

    @cached_property
    def group_field(self):
        return group_field(self.model, self.group_by)

    def get_queryset(self):
        queryset = super().get_queryset()
        if not self.group_by:
            return queryset

        field = self.group_field
        if field.is_relation and self.group_by == field.name:
            queryset = queryset.prefetch_related(field.name)
        ordering = queryset.query.order_by
        if not ordering and queryset.ordered:
            ordering = self.model._meta.ordering
        # A foreign key can order by a non-unique related label. Keep the
        # actual key ahead of the item order even when two labels coincide.
        keys = [self.group_by]
        if field.attname != self.group_by:
            keys.append(field.attname)
        if (
            ordering
            and isinstance(ordering[0], str)
            and ordering[0].removeprefix("-") in keys
        ):
            if ordering[0].startswith("-"):
                keys = ["-" + name for name in keys]
        self.group_ordering = keys
        return _order_for_pagination(queryset.order_by(*keys, *ordering).distinct())

    def _groups(self, keys):
        name = self.group_field.attname
        groups = models.Q(**{f"{name}__in": keys})
        if None in keys:
            groups |= models.Q(**{f"{name}__isnull": True})
        return groups

    def paginate_queryset(self, queryset, page_size):
        if not self.group_by or not self.paginate_by_group:
            return super().paginate_queryset(queryset, page_size)
        # Only the pager deals in keys. Forms, selection and links use objects.
        keys = (
            queryset.order_by(*self.group_ordering)
            .values_list(self.group_field.attname, flat=True)
            .distinct()
        )
        paginator, page, keys, paginated = super().paginate_queryset(keys, page_size)
        rows = queryset.filter(self._groups(list(keys)))
        return paginator, page, rows, paginated

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        paginator = context["paginator"]
        if paginator and paginator.count is not None:
            context["list_result_count"] = (
                self.object_list.count()
                if self.group_by and self.paginate_by_group
                else paginator.count
            )
        return context

    def get_group_totals(self, keys):
        """Aggregate only visible groups, including their rows on other pages."""
        if not self.group_aggregates or not keys:
            return {}
        name = self.group_field.attname
        # A matching object may have several related rows in a filter or
        # search join. Sum each object's value once, even for equal amounts.
        matches = self.object_list.order_by().values("pk")
        totals = (
            self.model._base_manager.using(matches.db)
            .filter(self._groups(keys), pk__in=matches)
            .order_by()
            .values(name)
            .annotate(**self.group_aggregates)
        )
        return {row.pop(name): row for row in totals}

    def format_group_value(self, name, value):
        if isinstance(value, (int, float, Decimal)):
            return formats.number_format(value, force_grouping=True)
        return value

    def get_group_label(self, obj):
        field = self.group_field
        if field.choices:
            return getattr(obj, f"get_{field.name}_display")()
        return getattr(obj, self.group_by)

    def get_grouped_rows(self, page, rows):
        """Attach a header to the first real row of each group on this page."""
        rows = list(rows)
        if not rows:
            return
        field = self.group_field
        totals = self.get_group_totals(
            {field.value_from_object(obj) for obj, _ in rows}
        )

        continued = False
        if (
            not self.paginate_by_group
            and isinstance(page, Page)
            and page.has_previous()
        ):
            offset = page.start_index() - 1
            # Include the pk so DISTINCT cannot collapse equal group keys.
            previous = page.paginator.object_list.values_list(field.attname, "pk")
            continued = any(
                key == field.value_from_object(rows[0][0])
                for key, _ in previous[offset - 1 : offset]
            )

        last = object()
        for obj, cells in rows:
            key = field.value_from_object(obj)
            header = None
            if key != last:
                header = {
                    "key": key,
                    "label": self.get_group_label(obj),
                    "continued": continued,
                    "totals": [
                        (pretty_name(name), self.format_group_value(name, value))
                        for name, value in totals.get(key, {}).items()
                    ],
                }
                last = key
                continued = False
            yield header, obj, cells
