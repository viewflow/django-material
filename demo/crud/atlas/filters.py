from django_filters import BaseInFilter, FilterSet, ModelChoiceFilter, RangeFilter
from django_filters.widgets import LinkWidget

from .models import Ocean, Sea


class OceanFilterSet(FilterSet):
    area = RangeFilter(label="Area (km²)")


class ParentSeaFilter(BaseInFilter, ModelChoiceFilter):
    pass


class SeaFilterSet(FilterSet):
    ocean = ModelChoiceFilter(queryset=Ocean.objects.all(), widget=LinkWidget)
    parent = ParentSeaFilter(
        label="Parent seas",
        queryset=Sea.objects.filter(
            pk__in=Sea.objects.filter(parent__isnull=False).values("parent")
        ),
    )
    area = RangeFilter(label="Area (km²)")
