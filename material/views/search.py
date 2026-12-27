from django.contrib.admin.utils import lookup_spawns_duplicates
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db.models import Q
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
    """
    Search the same queryset for lists and bulk actions.
    """

    search_fields = None

    def search_enabled(self):
        return self.search_fields is not None

    def get_search_term(self):
        return self.request.GET.get("_search")

    def get_queryset(self):
        queryset = super().get_queryset()
        search_term = self.get_search_term()
        if self.search_enabled() and search_term is not None:
            queryset = get_search_results(queryset, self.search_fields, search_term)
        return queryset
