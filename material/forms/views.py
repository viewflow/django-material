# Copyright (c) 2017-2024, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

"""
Suggestions for `AjaxModelSelect` and options for `DependentModelSelect`.

The fields ask the page they are on, with a query parameter. The page answers
instead of drawing itself, so it has already checked the permissions and has
the form.
"""

import re
import sys
from copy import deepcopy
from xml.etree import ElementTree

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.forms import ModelChoiceField
from django.http import Http404, HttpResponse, JsonResponse

from material.utils import _order_for_pagination
from .renderers import append_options


def get_ajax_suggestions(field, query, max_results=25, *, offset=0):
    """Return a stable slice of the choices allowed by this form field."""
    lookups = getattr(field.widget, "lookups", None)

    if not isinstance(field, ModelChoiceField) or lookups is None:
        return []

    search = Q()
    for lookup in lookups:
        search |= Q(**{lookup: query})

    matches = field.queryset.filter(search)
    if not matches.query.distinct:
        matches = matches.distinct()
    matches = _order_for_pagination(matches)
    return [
        {
            "value": str(field.prepare_value(obj)),
            "label": str(field.label_from_instance(obj)),
        }
        for obj in matches[offset : offset + max_results]
    ]


def get_dependent_queryset(widget, parent_field, parent_value):
    """
    What a `DependentModelSelect` has to offer for a value of the other field.
    """
    try:
        parent = parent_field.to_python(parent_value)
    except (ValidationError, ValueError, TypeError):
        parent = None  # invalid input from the client

    if parent in parent_field.empty_values:
        return None
    return widget.queryset(getattr(parent, "pk", parent))


def get_dependent_select_options(field, field_name, parent_field, parent_value):
    """
    The `material-option` tags for a value of the other field.
    """
    queryset = get_dependent_queryset(field.widget, parent_field, parent_value)
    if queryset is None:
        return ""

    field = deepcopy(field)
    field.queryset = queryset
    root = ElementTree.Element("material-select")
    append_options(root, field.widget.optgroups(field_name, []))
    return "".join(
        ElementTree.tostring(option, encoding="unicode", method="html")
        for option in root
    )


def get_field(field_name: str, form):
    """
    The field by its name on the page, also from a nested form and a formset.
    """
    for nested in getattr(form, "forms", {}).values():
        if field_name.startswith(f"{nested.prefix}-"):
            return get_field(field_name, nested)

    for formset in getattr(form, "formsets", {}).values():
        if field_name.startswith(f"{formset.prefix}-"):
            nested = formset.empty_form
            row = rf"^{re.escape(formset.prefix)}-\d+-"
            return get_field(re.sub(row, f"{nested.prefix}-", field_name), nested)

    if form.prefix:
        field_name = field_name.removeprefix(f"{form.prefix}-")
    return form.fields.get(field_name)


class FieldRequestMixin:
    """
    A base for the views that answer their own fields.
    """

    def get(self, request, *args, **kwargs):
        # A form wizard starts again on GET, a question of a field is no reason
        if hasattr(self, "steps") and {"_autocomplete", "_options"} & {*request.GET}:
            return self.render()
        return super().get(request, *args, **kwargs)


class FormAjaxCompleteMixin(FieldRequestMixin):
    """
    Answers the `AjaxModelSelect` and `AjaxMultipleModelSelect` widgets.
    """

    def render_to_response(self, context, **response_kwargs):
        if self.request.method != "GET" or "_autocomplete" not in self.request.GET:
            return super().render_to_response(context, **response_kwargs)

        field = get_field(self.request.GET["_autocomplete"], context["form"])
        if field is None:
            raise Http404("No such field")
        size = getattr(field.widget, "page_size", 25)
        try:
            page = int(self.request.GET.get("page", 1))
        except ValueError:
            raise Http404("Invalid page")
        if page < 1 or page * size >= sys.maxsize:
            raise Http404("Invalid page")

        # Probe one extra match instead of counting the entire queryset.
        rows = get_ajax_suggestions(
            field, self.request.GET.get("q", ""), size + 1, offset=(page - 1) * size
        )
        data = {"results": rows[:size]}
        if len(rows) > size:
            data["pagination"] = {"more": True}
        return JsonResponse(data)


class FormDependentSelectMixin(FieldRequestMixin):
    """
    Answers the `DependentModelSelect` widget.
    """

    def render_to_response(self, context, **response_kwargs):
        if self.request.method != "GET" or "_options" not in self.request.GET:
            return super().render_to_response(context, **response_kwargs)

        form, field_name = context["form"], self.request.GET["_options"]
        field = get_field(field_name, form)
        parent_name = getattr(getattr(field, "widget", None), "depends_on", None)
        if parent_name is None:
            raise Http404("No such field")

        prefix = field_name.rpartition("-")[0]
        parent_field = get_field(
            f"{prefix}-{parent_name}" if prefix else parent_name, form
        )
        value = self.request.GET.get("value")
        return HttpResponse(
            get_dependent_select_options(field, field_name, parent_field, value)
        )
