from django_filters import FilterSet, ModelChoiceFilter, RangeFilter
from django_filters.widgets import LinkWidget

from .models import Ocean, Sea


class SeaFilterSet(FilterSet):
    ocean = ModelChoiceFilter(queryset=Ocean.objects.all(), widget=LinkWidget)
    parent = ModelChoiceFilter(
        queryset=Sea.objects.filter(
            pk__in=Sea.objects.filter(parent__isnull=False).values("parent")
        )
    )
    area = RangeFilter(label="Area (km²)")
