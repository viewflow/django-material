# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

import re
from typing import Any, Iterator, List, Optional, Tuple, Type

from django.contrib import auth
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

__all__ = ("has_object_perm", "viewprop", "DEFAULT", "Icon", "first_not_default")


class MARKER:
    """A named value that can't be mixed up with real data."""

    def __init__(self, marker: str):
        self.marker = marker

    def __iter__(self):
        return iter(())

    def __repr__(self):
        return self.marker


DEFAULT: Any = MARKER("DEFAULT")


def _order_for_pagination(queryset):
    """Complete the effective ordering of a model queryset with -pk if needed."""
    if not isinstance(queryset, models.QuerySet):
        return queryset
    query = queryset.query
    if (
        query.is_sliced
        or query.has_select_fields
        or query.combinator
        or query.distinct_fields
        or query.extra_order_by
        or queryset.totally_ordered
    ):
        return queryset

    # An empty order_by() explicitly clears Meta.ordering.
    ordering = query.order_by
    if not ordering and queryset.ordered:
        ordering = queryset.model._meta.ordering
    return queryset.order_by(*ordering, "-pk")


def first_not_default(*args):
    """
    Return the first argument that is not the `DEFAULT` marker. If all arguments
    are `DEFAULT`, return the last one.
    """
    if not args:
        return None

    for arg in args:
        if arg is not DEFAULT:
            return arg
    return arg


def camel_case_to_underscore(name):
    """
    Convert a camel-cased string to an underscore-separated string.
    For example, 'SomeString' becomes 'some_string'.
    """

    return re.sub(
        "([a-z0-9])([A-Z])", r"\1_\2", re.sub("(.)([A-Z][a-z]+)", r"\1_\2", name)
    ).lower()


def camel_case_to_title(name):
    """
    Convert a camel-cased string to a title-cased string.
    For example, 'SomeString' becomes 'Some String'.
    """

    return re.sub(
        "([a-z0-9])([A-Z])", r"\1 \2", re.sub("(.)([A-Z][a-z]+)", r"\1 \2", name)
    ).capitalize()


def has_object_perm(user, short_perm_name, model, obj=None):
    """
    Check if the user has the specified permission for the given model. If an
    object is provided, and user has no model-wide permission, check if the user
    has the permission for that specific object instance.
    """
    perm_name = f"{model._meta.app_label}.{auth.get_permission_codename(short_perm_name, model._meta)}"
    has_perm = user.has_perm(perm_name)
    if not has_perm and obj is not None:
        has_perm = user.has_perm(perm_name, obj=obj)
    return has_perm


def strip_suffixes(word, suffixes):
    """
    Strip the specified suffixes from the given word.
    Never strip the whole word to an empty string.
    """

    for suffix in suffixes:
        if word != suffix and word.endswith(suffix):
            word = word[: -len(suffix)]
    return word


class viewprop:
    """
    A property that can be overridden.

    The viewprop class is a descriptor that works similarly to the built-in
    `property` decorator but allows its value to be overridden on instances
    of the class it is used in.
    """

    def __init__(self, func: Any):
        self.__doc__ = getattr(func, "__doc__")
        self.fget = func

    def __get__(self, obj: Optional[Any], objtype: Optional[Type[Any]] = None) -> Any:
        if obj is None:
            return self
        if self.fget.__name__ not in obj.__dict__:
            obj.__dict__[self.fget.__name__] = self.fget(obj)
        return obj.__dict__[self.fget.__name__]

    def __set__(self, obj: Any, value: Any) -> None:
        obj.__dict__[self.fget.__name__] = value

    def __repr__(self) -> str:
        return "<view_property func={}>".format(self.fget)


class Icon:
    """
    A Material Symbols icon, https://fonts.google.com/icons

    Attributes:
    -----------
    icon_name : str
        The name of the icon to use.
    class_ : str, optional
        The CSS class to apply to the icon element.
    label : str, optional
        What the icon says, for screen readers. An icon next to a text needs none.
    """

    def __init__(
        self,
        icon_name: str,
        class_: Optional[str] = None,
        label: Optional[str] = None,
    ):
        self.icon_name = icon_name
        self.class_ = class_ or ""
        self.label = label

    def __str__(self) -> str:
        return format_html(
            '<span class="{}" {}>{}</span>',
            f"material-symbols-outlined {self.class_}".strip(),
            (
                format_html('role="img" aria-label="{}"', self.label)
                if self.label
                else mark_safe('aria-hidden="true"')
            ),
            self.icon_name,
        )


def _raster_summary(raster):
    """Show the grid and its projection without exposing GDAL's file name."""
    size = f"{raster.width} × {raster.height} px"
    srid = getattr(raster.srs, "srid", None)
    return f"{size} · SRID {srid}" if srid else size


def _field_data(obj, field):
    """Read one model field without fetching any unrelated objects."""
    # imported here, the module is loaded before the app registry is ready
    from django.contrib.auth.base_user import AbstractBaseUser

    if not field.concrete and not isinstance(field, models.ManyToManyField):
        return None
    if isinstance(obj, AbstractBaseUser) and field.name == "password":
        return None  # never display a password hash

    display = getattr(obj, f"get_{field.name}_display", None)
    value = display() if display else getattr(obj, field.name)
    if field.many_to_many:
        value = value.all()
    elif value is not None and getattr(field, "geom_type", None) == "RASTER":
        value = _raster_summary(value)
    elif value is True:
        value = format_html("{} {}", str(Icon("check")), _("Yes"))
    elif value is False:
        value = format_html("{} {}", str(Icon("close")), _("No"))
    return field, field.verbose_name.capitalize(), value


def _object_fields(opts, names):
    fields = (*opts.fields, *opts.many_to_many)
    if names is None:
        return [
            f
            for f in fields
            if not f.auto_created and not isinstance(f, models.AutoField)
        ]
    if not isinstance(names, (list, tuple)):
        raise ImproperlyConfigured("Use a list or tuple of model field names.")
    by_name = {f.name: f for f in fields}
    for name in names:
        if not isinstance(name, str) or name not in by_name:
            raise ImproperlyConfigured(f"{name!r} is not a field on {opts.label}.")
    return [by_name[name] for name in names]


def get_object_data(
    obj: models.Model, fields=None
) -> Iterator[Tuple[models.Field, str, Any]]:
    """Select fields before reading values, including deferred fields and relations."""
    for field in _object_fields(obj._meta, fields):
        if field.many_to_many and obj.pk is None:
            continue
        if item := _field_data(obj, field):
            yield item


PATH_PARAMETER_COMPONENT_RE = re.compile(
    r"<(?:(?P<converter>[^>:]+):)?(?P<parameter>[^>]+)>"
)


def list_path_components(route: str) -> List[str]:
    """
    Extract keyword arguments from a Django path expression, which are used as
    input parameters for a view function.

    Example Usage:

     >>> list_path_components('/prefix/<str:pk>')
     ['pk']
     >>> list_path_components('<str:pk>/<int:id>')
     ['pk', 'id']
    """
    return [match["parameter"] for match in PATH_PARAMETER_COMPONENT_RE.finditer(route)]
