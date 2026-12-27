"""Calendar periods for a list and its bulk actions."""

import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db.models import DateField, DateTimeField
from django.http import Http404
from django.utils import timezone
from django.utils.formats import date_format, get_format
from django.utils.text import capfirst


class DateHierarchy:
    """A year, month or day in the active time zone."""

    levels = ("year", "month", "day")
    titles = ("Y", "YEAR_MONTH_FORMAT", "DATE_FORMAT")
    parts = ("Y", "F", "j")
    lengths = (4, 7, 10)

    def __init__(self, field, value):
        if not isinstance(field, DateField):
            raise ImproperlyConfigured(
                "date_hierarchy requires a DateField or DateTimeField"
            )
        self.field = field
        self.label = capfirst(field.verbose_name)
        self.value = value
        self.depth = 0
        if value:
            if not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}){0,2}", value):
                raise Http404
            self.depth = self.lengths.index(len(value)) + 1
            try:
                self.date = date.fromisoformat(value + "-01" * (3 - self.depth))
            except ValueError as error:
                raise Http404 from error

    def _start(self, day):
        if isinstance(self.field, DateTimeField):
            zone = timezone.get_current_timezone() if settings.USE_TZ else None
            return datetime.combine(day, time.min, tzinfo=zone)
        return day

    def filter(self, queryset):
        """Use local midnights so a day need not be 24 hours long."""
        first = last = self.date
        if self.depth == 1:
            last = first.replace(month=12, day=31)
        elif self.depth == 2:
            last = first.replace(day=monthrange(first.year, first.month)[1])

        bounds = {}
        if first > date.min:
            bounds[f"{self.field.name}__gte"] = self._start(first)
        if last < date.max:
            bounds[f"{self.field.name}__lt"] = self._start(last + timedelta(days=1))
        return queryset.filter(**bounds)

    @property
    def title(self):
        if self.depth:
            return date_format(self.date, self.titles[self.depth - 1])

    @property
    def crumb(self):
        if self.depth:
            return date_format(self.date, self.parts[self.depth - 1])

    @property
    def parents(self):
        for level in range(self.depth - 1):
            yield self.value[: self.lengths[level]], date_format(
                self.date, self.parts[level]
            )

    def choices(self, queryset):
        """Only fetch the next level, from the final filtered and searched rows."""
        depth = self.depth
        if depth == len(self.levels):
            return []
        if isinstance(self.field, DateTimeField):
            dates = queryset.datetimes
        else:
            dates = queryset.dates
        periods = dates(
            self.field.name, self.levels[depth], order="ASC" if depth else "DESC"
        )
        # Use the inflected month name when it follows a day (e.g. 1 августа).
        label = ("Y", "F", get_format("MONTH_DAY_FORMAT").replace("F", "E"))[depth]
        return [
            (period.isoformat()[: self.lengths[depth]], date_format(period, label))
            for period in periods
        ]
