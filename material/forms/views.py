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


def get_dependent_queryset(field, parent_field, parent_value):
    """
    What a `DependentModelSelect` has to offer for a value of the other field.
    """
    try:
        parent = parent_field.to_python(parent_value)
    except (ValidationError, ValueError, TypeError, OverflowError):
        parent = None  # invalid input from the client

    if parent in parent_field.empty_values:
        return None
    allowed = field.queryset
    if allowed is getattr(field.widget, "dependent_queryset", None):
        allowed = field.widget.allowed_queryset
    choices = field.widget.queryset(getattr(parent, "pk", parent))
    return choices.filter(pk__in=allowed.values("pk"))


def get_dependent_select_options(field, field_name, parent_field, parent_value):
    """
    The `material-option` tags for a value of the other field.
    """
    queryset = get_dependent_queryset(field, parent_field, parent_value)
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


def get_bound_field(field_name, form, path=""):
    """Resolve a control's HTML name to its declaration path and actual row."""
    for name, nested in getattr(form, "forms", {}).items():
        if field_name.startswith(f"{nested.prefix}-"):
            return get_bound_field(field_name, nested, f"{path}{name}.")

    for name, formset in getattr(form, "formsets", {}).items():
        if field_name.startswith(f"{formset.prefix}-"):
            row, _, tail = field_name[len(formset.prefix) + 1 :].partition("-")
            if row == "__prefix__":
                nested = formset.empty_form
            elif re.fullmatch(r"[0-9]{1,9}", row):
                index = int(row)
                if index < len(formset.forms):
                    nested = formset.forms[index]
                elif index < formset.max_num and getattr(formset, "can_add", True):
                    nested = formset.empty_form
                else:
                    return None, None
            else:
                return None, None
            return get_bound_field(nested.add_prefix(tail), nested, f"{path}{name}.")

    name = field_name.removeprefix(form.add_prefix(""))
    if name in form.fields and form.add_prefix(name) == field_name:
        return path + name, form[name]
    return None, None


def get_field(field_name: str, form):
    _, bound = get_bound_field(field_name, form)
    return bound.field if bound is not None else None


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
        _, bound = get_bound_field(field_name, form)
        field = bound.field if bound is not None else None
        parent_name = getattr(getattr(field, "widget", None), "depends_on", None)
        if parent_name is None:
            raise Http404("No such field")

        parent = bound.form[parent_name]
        parent_field = parent.field
        value = (
            parent.value() if parent_field.disabled else self.request.GET.get("value")
        )
        return HttpResponse(
            get_dependent_select_options(field, field_name, parent_field, value)
        )
