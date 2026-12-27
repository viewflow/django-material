from django.contrib.admin.utils import lookup_spawns_duplicates
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db.models import Q, QuerySet
from django.db.models.constants import LOOKUP_SEP
from django.utils.text import smart_split, unescape_string_literal


def _search_lookup(opts, field_name):
    """Return the ORM lookup and whether it prepares a typed search value."""
    if field_name.startswith("^"):
        return "%s__istartswith" % field_name[1:], False
    elif field_name.startswith("="):
        return "%s__iexact" % field_name[1:], False
    elif field_name.startswith("@"):
        return "%s__search" % field_name[1:], False

    # Use field_name if it includes a lookup.
    lookup_fields = field_name.split(LOOKUP_SEP)

    # Go through the fields, following all relations.
    prev_field = None
    for path_part in lookup_fields:
        if path_part == "pk":
            path_part = opts.pk.name
        try:
            field = opts.get_field(path_part)
        except FieldDoesNotExist:
            # Use valid query lookups.
            if prev_field and (lookup := prev_field.get_lookup(path_part)):
                return field_name, lookup.prepare_rhs
        else:
            prev_field = field
            if hasattr(field, "path_infos"):
                # Update opts to follow the relation.
                opts = field.path_infos[-1].to_opts

    # Otherwise, use the field with icontains.
    return "%s__icontains" % field_name, False


def get_search_results(queryset, search_fields, search_term):
    """Match every term, with alternatives for fields accepting that term."""
    if not search_fields or not search_term:
        return queryset

    opts = queryset.model._meta
    lookups = [_search_lookup(opts, str(field)) for field in search_fields]
    terms = []
    for bit in smart_split(search_term):
        if bit.startswith(('"', "'")) and bit[0] == bit[-1]:
            bit = unescape_string_literal(bit)
        alternatives = []
        for lookup, prepare_rhs in lookups:
            if prepare_rhs:
                try:
                    # Let the ORM prepare the value without executing a query.
                    queryset.filter(**{lookup: bit})
                except (ValidationError, ValueError, OverflowError):
                    continue
            alternatives.append((lookup, bit))
        if not alternatives:
            return queryset.none()
        terms.append(Q.create(alternatives, connector=Q.OR))

    # One filter() reuses the same join for all terms on a related model.
    queryset = queryset.filter(*terms)
    if any(lookup_spawns_duplicates(opts, lookup) for lookup, _ in lookups):
        queryset = queryset.distinct()
    return queryset


class SearchableViewMixin(object):
    """Search the same queryset for lists and bulk actions.

    Define get_search_results(self, request, queryset, search_term) on the
    viewset or standalone view to replace field-based search. Return an
    unsliced queryset of the same model, optionally ordered by relevance.
    Return queryset.none() for no matches. Search errors stop the action.
    """

    search_fields = None
    get_search_results = None

    @property
    def _custom_search(self):
        viewset = getattr(self, "viewset", None)
        return self.get_search_results or getattr(viewset, "get_search_results", None)

    def search_enabled(self):
        return self.search_fields is not None or self._custom_search is not None

    def get_search_term(self):
        return self.request.GET.get("_search")

    def get_queryset(self):
        queryset = super().get_queryset()
        search_term = self.get_search_term()
        if not search_term or not self.search_enabled():
            return queryset

        search = self._custom_search
        if search is None:
            return get_search_results(queryset, self.search_fields, search_term)

        results = search(self.request, queryset, search_term)
        if not isinstance(results, QuerySet) or results.model is not queryset.model:
            raise TypeError(
                "get_search_results() must return a queryset of the same model"
            )
        # An external index may return hits outside the filtered, permitted rows.
        results = results.filter(pk__in=queryset).distinct()
        # A column selected by the user takes precedence over relevance.
        if getattr(self, "ordering_kwarg", None) in self.request.GET:
            ordering = self.get_ordering()
            if ordering:
                results = results.order_by(*ordering)
        return results
