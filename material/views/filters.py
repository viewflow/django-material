from copy import copy
from itertools import zip_longest

from django import forms
from django.contrib.admin.utils import lookup_spawns_duplicates
from django.core.validators import EMPTY_VALUES
from django.db.models import Count
from django.utils.functional import cached_property
from django.utils.translation import gettext
from django_filters import BaseInFilter, BooleanFilter, ChoiceFilter, ModelChoiceFilter
from django_filters.fields import BaseCSVField
from django_filters.filterset import filterset_factory
from django_filters.widgets import CSVWidget

from material.utils import viewprop
from .dates import DateHierarchy


def _choice_counts(queryset, field_name, field):
    """Group distinct records once, including those with no matching option."""
    if queryset.query.group_by:
        # Keep HAVING conditions on the original groups, before regrouping by choice.
        queryset = queryset.model._base_manager.using(queryset.db).filter(
            pk__in=queryset.values("pk")
        )
    if isinstance(field, forms.ModelChoiceField):
        field_name += "__" + (field.to_field_name or "pk")
    counts = dict(
        queryset.order_by()
        .values_list(field_name)
        .annotate(_count=Count("pk", distinct=True))
    )
    total = sum(counts.values())
    if isinstance(field.widget, forms.NullBooleanSelect):
        return {
            "unknown": total,
            "true": counts.get(True, 0),
            "false": counts.get(False, 0),
        }
    null_count = counts.pop(None, 0)
    if getattr(field, "null_label", None) is not None:
        counts[field.null_value] = null_count
    counts[""] = total
    return {str(value): n for value, n in counts.items()}


class FilterableViewMixin(object):
    """
    A mixin that provides a way to show and handle a FilterSet in a request.
    """

    filterset_class = None
    filterset_initial = None
    filterset_data = None
    filter_fields = None
    filter_counts = ()
    strict_filter = True
    period = None

    @viewprop
    def date_hierarchy(self):
        """Set list_date_hierarchy on the viewset shared by lists and bulk actions."""
        return getattr(self.viewset, "list_date_hierarchy", None)

    @cached_property
    def date_choices(self):
        return self.period.choices(self.object_list)

    def get_filterset_class(self):
        """
        Returns the filterset class to use in this view
        """
        if self.filterset_class:
            return self.filterset_class
        elif self.filter_fields:
            return filterset_factory(model=self.model, fields=self.filter_fields)

    def get_filterset_kwargs(self, filterset_class):
        """
        Returns the keyword arguments for instantiating the filterset.
        """
        kwargs = {}

        if self.viewset is not None and hasattr(self.viewset, "get_filterset_kwargs"):
            kwargs = self.viewset.get_filterset_kwargs(self.request)

        # filterset initial
        data = self.request.GET if self.filterset_data is None else self.filterset_data
        data = data or None
        if self.filterset_initial:
            if data is None:
                data = self.filterset_initial
            else:
                data = data.copy()
                for key, value in self.filterset_initial.items():
                    if key not in data:
                        if isinstance(value, (list, tuple, set)):
                            data.setlist(key, value)
                        else:
                            data[key] = value

        return {
            **kwargs,
            "data": data,
            "request": self.request,
        }

    def get_filterset(self, filterset_class, queryset):
        """
        Returns an instance of the filterset to be used in this view.
        """
        kwargs = self.get_filterset_kwargs(filterset_class)
        filterset = filterset_class(queryset=queryset, **kwargs)
        for flt in filterset.filters.values():
            # NullBooleanSelect coerces the entire CSV string before it can be split.
            if isinstance(flt, BaseInFilter) and isinstance(
                flt.field.widget, forms.NullBooleanSelect
            ):
                flt.field.widget = CSVWidget(attrs=flt.field.widget.attrs)
        return filterset

    def is_strict_filter(self):
        return self.strict_filter

    def filterset_invalid(self, filterset):
        """Keep the bound form and its errors without dropping a constraint."""
        if self.is_strict_filter():
            return filterset.queryset.none()
        return filterset.qs

    @cached_property
    def has_active_filters(self):
        """CSV fields validate each value separately, but inherit scalar has_changed."""
        if self.filterset is None:
            return False
        form = self.filterset.form
        if not any(isinstance(field, BaseCSVField) for field in form.fields.values()):
            return form.has_changed()
        for bound in form:
            field = bound.field
            if isinstance(field, BaseCSVField):
                initial = bound.initial
                if not isinstance(initial, (tuple, list)):
                    initial = [] if initial is None else [initial]
                if any(
                    field.has_changed(a, b)
                    for a, b in zip_longest(initial, bound.data or [])
                ):
                    return True
            elif field.has_changed(bound.initial, bound.data):
                return True
        return False

    @cached_property
    def filter_form(self):
        """Set list_filter_counts on a viewset (filter_counts on a list view)
        to the names of single-choice, related or yes/no filters to count.
        Only exact matches on single-valued fields can share a GROUP BY.
        """
        form = self.filterset.form
        for name in self.filter_counts:
            flt = self.filterset.filters[name]
            field = form.fields[name]
            widget = field.widget
            if (
                type(flt) not in (ChoiceFilter, ModelChoiceFilter, BooleanFilter)
                or flt.lookup_expr != "exact"
                or flt.method
                or flt.exclude
                or type(widget) not in (forms.Select, forms.NullBooleanSelect)
                or lookup_spawns_duplicates(
                    self.object_list.model._meta, flt.field_name
                )
            ):
                continue

            queryset = self.object_list
            if form[name].data not in EMPTY_VALUES:
                # Replay the same scope, other filters and search without
                # changing this form or reapplying an initial selection.
                view = copy(self)
                view.filterset_data = self.filterset.data.copy()
                view.filterset_data[form.add_prefix(name)] = ""
                queryset = view.get_queryset()

            widget.choice_counts = _choice_counts(queryset, flt.field_name, field)
            if isinstance(widget, forms.NullBooleanSelect):
                widget.choices = [
                    (key, gettext("All") if key == "unknown" else label)
                    for key, label in widget.choices
                ]
        return form

    def get_queryset(self):
        queryset = super().get_queryset()
        self.filterset, filterset_class = None, self.get_filterset_class()
        if filterset_class is not None:
            self.filterset = self.get_filterset(filterset_class, queryset=queryset)
            if self.filterset.is_bound and not self.filterset.is_valid():
                queryset = self.filterset_invalid(self.filterset)
            else:
                queryset = self.filterset.qs
        if self.date_hierarchy:
            data = (
                self.request.GET if self.filterset_data is None else self.filterset_data
            )
            field = queryset.model._meta.get_field(self.date_hierarchy)
            self.period = DateHierarchy(field, data.get("_date", ""))
            if self.period.value:
                queryset = self.period.filter(queryset)
        return queryset
