"""Declarations shared by list views and Django's configuration checks."""

from django.core.exceptions import ImproperlyConfigured


class Column:
    """Declare a list column with one explicit source and an optional public name.

    Column("population") reads a model field. Use field="country__name"
    for a path, model="label" for a model property or method, view="country"
    or viewset="map" for a method taking the row, annotation="rank" for a
    queryset annotation, or value=callable for a function taking the row.
    A callable needs an explicit name. Other sources supply the default name.

    Display options override @display. Use ordering=False to disable sorting.
    A formatter receives the raw value. A cell template receives obj, column
    and the formatted value. Widths are hints in the 12/8/4 grid. A higher
    priority keeps a column visible longer when the table gets narrower.
    """

    def __init__(
        self,
        name=None,
        *,
        field=None,
        model=None,
        view=None,
        viewset=None,
        annotation=None,
        value=None,
        description=None,
        ordering=None,
        boolean=None,
        empty_value=None,
        column_type=None,
        formatter=None,
        template_name=None,
        link=None,
        editable=None,
        priority=0,
        desktop=None,
        tablet=None,
        mobile=None,
    ):
        sources = dict(
            field=field,
            model=model,
            view=view,
            viewset=viewset,
            annotation=annotation,
            value=value,
        )
        selected = [(key, val) for key, val in sources.items() if val is not None]
        if len(selected) > 1:
            raise ValueError(f"Column {name!r} needs exactly one source.")
        self.kind, self.source = selected[0] if selected else ("field", name)
        if self.kind == "value":
            if not callable(value):
                raise TypeError("Column value must be callable.")
            if name is None:
                raise ValueError("A callable column needs an explicit name.")
        elif not isinstance(self.source, str) or not self.source:
            raise ValueError("A column source must be a nonempty name.")
        self.name = self.source if name is None else name
        if (
            not isinstance(self.name, str)
            or not self.name
            or self.name.startswith("-")
            or "," in self.name
        ):
            raise ValueError("Supply a column name without a comma or leading minus.")
        if formatter is not None and not callable(formatter):
            raise TypeError("Column formatter must be callable.")
        self.description = description
        self.ordering = ordering
        self.boolean = boolean
        self.empty_value = empty_value
        self.column_type = column_type
        self.formatter = formatter
        self.template_name = template_name
        self.link = link
        self.editable = editable
        if type(priority) is not int:
            raise ValueError(f"Column {self.name!r}: priority must be an integer.")
        self.priority = priority
        classes = []
        for device, span, limit in (
            ("desktop", desktop, 12),
            ("tablet", tablet, 8),
            ("mobile", mobile, 4),
        ):
            if span is not None:
                if type(span) is not int or not 1 <= span <= limit:
                    raise ValueError(
                        f"Column {self.name!r}: {device} must be 1 to {limit}."
                    )
                classes.append(f"mf-{device}-{span}")
        self.width_classes = " ".join(classes)


def column_declarations(columns):
    """Index declarations without looking up any row values or methods."""
    result = {}
    for item in columns:
        name = item.name if isinstance(item, Column) else item
        if not isinstance(name, str):
            raise ImproperlyConfigured(
                f"Expected a column name or Column, got {item!r}."
            )
        if name in result and (
            isinstance(item, Column) or isinstance(result[name], Column)
        ):
            raise ImproperlyConfigured(f"Duplicate list column {name!r}.")
        result[name] = item
    return result


def column_flags(columns, names, flag):
    """Apply per-column overrides to the view defaults, keeping form field order."""
    if names is None:
        names = list(columns)[:1] if flag == "link" else ()
    elif isinstance(names, str):
        names = (names,)
    result = list(names)
    for name, item in columns.items():
        if isinstance(item, Column):
            enabled = getattr(item, flag)
            if enabled is True and name not in result:
                result.append(name)
            elif enabled is False and name in result:
                result.remove(name)
    return result
