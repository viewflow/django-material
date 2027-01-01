# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

"""
Form fields as `material-*` tags, and the layouts that put them on a page.

A widget renderer turns the context of a Django widget into the attributes of
a tag, `WIDGET_RENDERERS` says which one a widget has. To change the tag of one
field, pass it with the widget::

    forms.CheckboxInput(attrs={"tag": "material-switch"})

Widgets with their own template or render method keep their Django markup.
Register the widget in `MATERIAL["WIDGET_RENDERERS"]` to use a Material
renderer instead. Subclasses that just customize attrs inherit the usual tag.

For a custom text input, override the widget's `format_value()` to convert
the initial value to editable text. For example, django-taggit's `TagField`
already supplies a widget that quotes tag names in a queryset. Pass it the
queryset itself and use `{% render form.tags %}` in a Material template.
"""

import html
import json
import posixpath
import re
from collections import defaultdict
from contextlib import contextmanager
from copy import copy
from datetime import datetime, timedelta
from functools import lru_cache
from typing import List, Optional, Type, Union
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree import ElementTree

from django import forms
from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.core.validators import EMPTY_VALUES, URLValidator
from django.db.models import EmailField, Model, QuerySet, URLField
from django.db.models import fields as model_fields
from django.db.models.fields.files import FieldFile
from django.forms.utils import pretty_name
from django.template import Context
from django.template.base import render_value_in_context
from django.template.defaultfilters import urlize
from django.urls import NoReverseMatch
from django.utils import timezone
from django.utils.formats import get_format, sanitize_separators
from django.utils.html import format_html, format_html_join, strip_tags
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.safestring import mark_safe
from django.utils.text import capfirst
from django.utils.translation import gettext, gettext_lazy
from django_filters import widgets as filter_widgets
from django_filters.fields import BaseRangeField

from material.utils import MARKER, _field_data

from . import widgets

AUTO = MARKER("AUTO")
_validate_https = URLValidator(schemes=["https"])


def _help_link(bound_field):
    """A separate link next to plain help text. Only root paths and HTTPS URLs."""
    attrs = bound_field.field.widget.attrs
    url, label = attrs.get("help-link"), attrs.get("help-link-label")
    if not url or not label or not bound_field.help_text:
        return None
    url, label = str(url), str(label).strip()
    if not label or re.search(r'[\s\x00-\x1f\x7f\\<>"\x60]|%(?![0-9a-fA-F]{2})', url):
        return None
    if not url.startswith("/"):
        try:
            _validate_https(url)
            parts = urlsplit(url)
            if parts.username is not None or parts.port == 0:
                return None
        except (ValidationError, ValueError):
            return None
    elif url.startswith("//"):
        return None
    link = ElementTree.Element(
        "a", {"href": url, "target": "_blank", "rel": "noopener noreferrer"}
    )
    link.text = label
    return link


def _attributes(attrs):
    """HTML attributes from the `attrs` of a widget."""
    return {
        key: key if value is True else str(value)
        for key, value in attrs.items()
        if value is not False
        and value is not None
        and key not in ("help-link", "help-link-label")
    }


def _is_hidden_widget(widget):
    if widget.is_hidden:
        return True
    if isinstance(widget, forms.MultiWidget):
        # Parts can be hidden after construction, just like standalone inputs.
        return all(_is_hidden_widget(part) for part in widget.widgets)
    return (
        isinstance(widget, forms.widgets.Input) and widget.attrs.get("type") == "hidden"
    )


def _is_hidden(bound_field):
    return _is_hidden_widget(bound_field.field.widget)


def _plain_text(value, is_html=False):
    """A label or a help text for an attribute, where markup has no meaning."""
    value = str(value)
    if is_html or hasattr(value, "__html__"):
        value = re.sub(r"(<(?:li|p|br|div)\b)", r" \1", value)
        value = " ".join(html.unescape(strip_tags(value)).split())
    return value


class WidgetRenderer:
    """
    Base class for rendering form widgets.

    To put a link beside a field's plain help text, use widget attributes,
    e.g. `forms.CheckboxInput(attrs={"help-link": "/terms/", "help-link-label": _("Terms")})`.
    Only root-relative paths and absolute HTTPS URLs open in a new tab.

    Attributes:
        tag (str): Default HTML tag used for rendering the widget.
        root (ElementTree.Element): The element the widget is added to.
        bound_field (forms.BoundField): The bound field associated with the widget.
        layout_node (Optional[LayoutNode]): Optional layout node for custom layout handling.
        field (forms.Field), widget (forms.Widget), label (str): Same as in the
            bound field, or one part of them for a `forms.MultiWidget`.
    """

    tag = "material-textfield"
    show_messages = True

    def __init__(
        self,
        root: ElementTree.Element,
        bound_field: forms.BoundField,
        layout_node: Optional["LayoutNode"] = None,
    ):
        self.root = root
        self.bound_field = bound_field
        self.layout_node = layout_node
        self.field = bound_field.field
        self.widget = bound_field.field.widget
        self.label = bound_field.label

    def format_value(self, value):
        if isinstance(value, (tuple, list)):
            return ",".join(f"{item}" for item in value)
        return f"{value}"

    def is_required(self):
        """
        Django has no `required` for a widget where the browser would check it
        in the wrong way. The tags know better.
        """
        return self.field.required and self.bound_field.form.use_required_attribute

    def create_root(self, context):
        widget = context["widget"]
        tag = widget["attrs"].pop("tag", self.tag)

        attrs = _attributes(widget["attrs"])
        attrs["name"] = widget["name"]
        # Django also uses TextInput for localized numbers.
        if tag == "material-textfield" and isinstance(self.field, forms.IntegerField):
            decimal = isinstance(self.field, (forms.DecimalField, forms.FloatField))
            attrs.setdefault("inputmode", "decimal" if decimal else "numeric")
        if widget["value"] is not None:
            attrs["value"] = self.format_value(widget["value"])
        if self.label:
            attrs["label"] = _plain_text(self.label)
        if self.bound_field.errors:
            attrs["error"] = "error"
            if self.show_messages:
                attrs["error-text"] = " ".join(self.bound_field.errors)
        if self.show_messages and self.bound_field.help_text:
            attrs["help-text"] = _plain_text(self.bound_field.help_text, is_html=True)

        return ElementTree.SubElement(self.root, tag, attrs)

    def render(self, template_name, context, request=None):
        root = self.create_root(context)
        self.append_help_link(root)
        return root

    def append_help_link(self, root):
        if root is None or not root.get("help-text"):
            return
        link = _help_link(self.bound_field)
        if link is not None:
            link.set("slot", "help-link")
            root.append(link)

    @staticmethod
    def get_renderer(widget: forms.Widget) -> "Type[WidgetRenderer]":
        if (
            isinstance(widget, forms.widgets.Input)
            and not isinstance(widget, forms.HiddenInput)
            and _is_hidden_widget(widget)
        ):
            # SplitHiddenDateTimeWidget uses ordinary date and time inputs.
            return HiddenInputRenderer
        return WidgetRenderer._get_renderer_for_class(type(widget))

    @staticmethod
    @lru_cache(maxsize=None)
    def _get_renderer_for_class(
        widget_class: "Type[forms.Widget]",
    ) -> "Type[WidgetRenderer]":
        from material.conf import settings

        for klass in widget_class.__mro__:
            if klass in settings.WIDGET_RENDERERS:
                return settings.WIDGET_RENDERERS[klass]
            # Importing django.contrib.gis.forms would load GDAL for every project.
            if (
                klass.__module__ == "django.contrib.gis.forms.widgets"
                and klass.__name__ == "OpenLayersWidget"
            ):
                return OpenLayersRenderer
            # A third-party widget can replace its parent's HTML entirely.
            # Stop before e.g. a custom Select inherits SelectRenderer.
            if klass.__module__ not in (
                forms.widgets.__name__,
                filter_widgets.__name__,
            ) and ("template_name" in vars(klass) or "render" in vars(klass)):
                return DjangoWidgetRenderer

        return InputRenderer


class DjangoWidgetRenderer(WidgetRenderer):
    """Keep a widget's own HTML inside a Material field with messages."""

    def render_widget(self, name, value, attrs, *, context=None):
        slot = _WidgetElement()
        if _is_hidden_widget(self.widget):
            self.root.append(slot)
            root = slot
        else:
            if "id" in self.widget.attrs:
                attrs.setdefault("id", self.widget.attrs["id"])
            with _group(self, {"widget": {"attrs": attrs}}) as root:
                root.append(slot)
            # The widget owns its ID. Connect its input to the group caption
            # when the widget provides a label target.
            widget_id = root.attrib.pop("id", None)
            label_for = widget_id and self.widget.id_for_label(widget_id)
            legend = root.find("legend")
            if label_for and legend is not None:
                label = ElementTree.SubElement(legend, "label", {"for": label_for})
                label.text, legend.text = legend.text, None
            if self.bound_field.errors:
                root.set("aria-invalid", "true")
                attrs["aria-invalid"] = "true"
            if attrs.get("disabled"):
                root.set("disabled", "disabled")
            if "aria-describedby" not in self.widget.attrs and root.get(
                "aria-describedby"
            ):
                attrs["aria-describedby"] = root.get("aria-describedby")

        renderer = self.bound_field.form.renderer
        if context is not None and type(self.widget).render is forms.Widget.render:
            # MultiWidget has already formatted the value and built the context.
            slot.html = mark_safe(
                renderer.render(context["widget"]["template_name"], context)
            )
        else:
            slot.html = self.widget.render(name, value, attrs=attrs, renderer=renderer)
        return root

    def create_root(self, context):
        # A MultiWidget provides a separate name and ID for each part.
        part = context["widget"]
        return self.render_widget(
            part["name"], part["value"], part["attrs"], context=context
        )


class OpenLayersRenderer(WidgetRenderer):
    """Use GeoDjango's projected GeoJSON and map options with its own Media."""

    def create_root(self, context):
        widget = context["widget"]
        attrs = widget["attrs"]
        options = {
            key: attrs[key]
            for key in (
                "base_layer",
                "geom_name",
                "map_srid",
                "default_lat",
                "default_lon",
                "default_zoom",
            )
            if key in attrs
        }
        label = _plain_text(self.label or widget["name"])
        with _group(self, context) as group:
            if self.bound_field.errors:
                group.set("aria-invalid", "true")
            if attrs.get("disabled"):
                group.set("disabled", "disabled")
            host = ElementTree.SubElement(
                group, "mf-geometry", {"data-options": json.dumps(options)}
            )
            ElementTree.SubElement(
                host, "div", {"role": "region", "aria-label": label, "tabindex": "0"}
            )
            raw = ElementTree.SubElement(
                host, "textarea", {"name": widget["name"], "aria-label": label}
            )
            raw.text = context["serialized"]
            if attrs.get("display_raw"):
                raw.set("data-raw", "")
            as_text = attrs["geom_name"] != "Point" and "data-raw" not in raw.attrib
            if not attrs.get("disabled"):
                actions = ElementTree.SubElement(host, "div", {"class": "mf-map-tools"})
                button = {"type": "button", "variant": "text"}
                if as_text:
                    edit = {"icon": "edit_note", "aria-expanded": "false"}
                    ElementTree.SubElement(
                        actions, "material-button", {**button, **edit}
                    ).text = gettext("Edit as text")
                clear = ElementTree.SubElement(
                    actions, "material-button", {**button, "icon": "delete"}
                )
                clear.text = gettext("Clear")
                if not raw.text:
                    clear.set("disabled", "disabled")
            # The same value for those who can't draw on a map
            if attrs["geom_name"] == "Point":
                fields = ElementTree.SubElement(host, "div", {"class": "mf-map-point"})
                # The map is in Web Mercator, it ends at 85 degrees
                for text, limit in (
                    (gettext("Latitude"), "85"),
                    (gettext("Longitude"), "180"),
                ):
                    number = {"min": "-" + limit, "max": limit, "step": "0.01"}
                    field = ElementTree.SubElement(
                        fields,
                        "material-number-field",
                        {"label": text, "decimals": "6", **number},
                    )
                    if attrs.get("disabled"):
                        field.set("disabled", "disabled")
            elif as_text and not attrs.get("disabled"):
                ElementTree.SubElement(
                    host,
                    "material-textarea",
                    {
                        "label": "GeoJSON",
                        "help-text": gettext("In degrees, longitude first."),
                        "error-text": gettext(
                            "Enter valid GeoJSON of the type %(type)s."
                        )
                        % {"type": attrs["geom_name"]},
                        "rows": "8",
                        "hidden": "hidden",
                    },
                )
        return group


class CheckboxRenderer(WidgetRenderer):
    """
    Renderer for checkbox widgets.
    """

    tag = "material-checkbox"


class InputRenderer(WidgetRenderer):
    """
    Renderer for input widgets.
    """

    def create_root(self, context):
        root = super().create_root(context)
        root.attrib["type"] = context["widget"].get("type", "text")
        return root


class DurationRenderer(InputRenderer):
    """Edit an elapsed time without wrapping at midnight or rounding seconds."""

    def create_root(self, context):
        widget = context["widget"]
        try:
            duration = self.field.to_python(widget["value"])
        except ValidationError:
            return super().create_root(context)

        negative = duration is not None and duration < timedelta()
        elapsed = abs(duration or timedelta())
        hours, remainder = divmod(elapsed.seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        seconds_text = f"{seconds}.{elapsed.microseconds:06d}".rstrip("0").rstrip(".")
        # An explicit zero is a filter value. Empty units alone clear the filter.
        if seconds_text == "0" and duration != timedelta():
            seconds_text = ""
        units = (
            (gettext("Days"), elapsed.days or ""),
            (gettext("Hours"), hours or ""),
            (gettext("Minutes"), minutes or ""),
            (gettext("Seconds"), seconds_text),
        )
        with _group(self, context) as group:
            group.set("data-duration", widget["name"])
            group.set("data-invalid", str(self.field.error_messages["invalid"]))
            if self.bound_field.errors:
                group.set("aria-invalid", "true")
            common = {"disabled": ""} if widget["attrs"].get("disabled") else {}
            row = ElementTree.SubElement(group, "div", {"class": "mf-duration"})
            for index, (label, value) in enumerate(units):
                attrs = {
                    **common,
                    "name": widget["name"],
                    "label": label,
                    "inputmode": "decimal" if index == 3 else "numeric",
                    "value": str(value),
                }
                if group_id := widget["attrs"].get("id"):
                    attrs["id"] = f"{group_id}_{index}"
                ElementTree.SubElement(row, "material-textfield", attrs)
            sign = ElementTree.SubElement(
                group, "material-checkbox", {**common, "label": gettext("Negative")}
            )
            if negative:
                sign.set("checked", "")
        return group


class SlugInputRenderer(InputRenderer):
    """Connect a blank slug to fields in the same new form or formset row."""

    def create_root(self, context):
        root = super().create_root(context)
        if "maxlength" in root.attrib:
            root.set("max-length", root.attrib.pop("maxlength"))
        form = self.bound_field.form
        instance = getattr(form, "instance", None)
        if form.is_bound or root.get("value") or self.field.disabled:
            return root
        if isinstance(instance, Model) and not instance._state.adding:
            return root
        root.set(
            "data-slug-from",
            " ".join(form.add_prefix(name) for name in self.widget.sources),
        )
        if getattr(self.field, "allow_unicode", False):
            root.set("data-slug-unicode", "")
        return root


class NumberInputRenderer(WidgetRenderer):
    """Use the stepper only when it can round-trip the field's values."""

    def _can_step(self):
        field = self.field
        if field.localize:
            return False
        if isinstance(field, forms.DecimalField):
            # JS Number preserves 15 significant decimal digits. Steps below
            # 0.000001 become 1e-7 etc., which the stepper reads as zero places.
            return (
                field.max_digits is not None
                and field.max_digits <= 15
                and field.decimal_places is not None
                and field.decimal_places <= 6
            )
        if isinstance(field, forms.FloatField):
            return True
        if isinstance(field, forms.IntegerField):
            # Both ends must be in JavaScript's safe integer range, even
            # when the form starts empty or with a small value.
            return (
                field.min_value is not None
                and field.max_value is not None
                and -(2**53) < field.min_value <= field.max_value < 2**53
            )
        return True

    def create_root(self, context):
        widget = context["widget"]
        if widget.get("type") == "range":
            self.tag = "material-slider"
            if self.field.localize:
                widget["value"] = sanitize_separators(widget["value"])
        # The stepper rounds its display. Keep rejected amounts exactly as entered.
        elif (
            widget["attrs"].get("step") != "any"
            and self._can_step()
            and not (widget["value"] and self.bound_field.errors)
        ):
            self.tag = "material-number-field"
        return super().create_root(context)


class FileInputRenderer(WidgetRenderer):
    """
    Renderer for file input widgets.
    """

    tag = "material-file-field"

    def create_root(self, context):
        # The saved file, if the widget can clear it
        saved, context["widget"]["value"] = context["widget"]["value"], None

        root = super().create_root(context)
        if saved:
            root.attrib["current-name"] = posixpath.basename(str(saved))
            root.attrib["current-url"] = saved.url
        if self.is_required():
            root.attrib["required"] = "required"
        return root


class HiddenInputRenderer(WidgetRenderer):
    """
    Renderer for hidden input widgets.
    """

    tag = "input"

    def create_root(self, context):
        widget = context["widget"]
        attrs = {**_attributes(widget["attrs"]), "type": "hidden"}
        attrs.pop("required", None)
        attrs["name"] = widget["name"]
        if widget["value"] is not None:
            attrs["value"] = self.format_value(widget["value"])
        return ElementTree.SubElement(self.root, self.tag, attrs)


class MultipleHiddenInputRenderer(HiddenInputRenderer):
    """
    Renderer for multiple hidden input widgets.
    """

    def create_root(self, context):
        parent = self.root
        self.root = ElementTree.SubElement(self.root, "div")

        for subwidget in context["widget"]["subwidgets"]:
            super().create_root({"widget": subwidget})

        root, self.root = self.root, parent
        return root


class PasswordInputRenderer(InputRenderer):
    """
    Renderer for password input widgets.
    """

    def create_root(self, context):
        context["widget"]["attrs"].setdefault("password-toggle", True)
        return super().create_root(context)


class TextareaRenderer(WidgetRenderer):
    """
    Renderer for textarea widgets.
    """

    tag = "material-textarea"

    def create_root(self, context):
        attrs = context["widget"]["attrs"]
        # The size of all Django textareas. The field grows with the text.
        if attrs.get("cols") == "40" and attrs.get("rows") == "10":
            del attrs["cols"], attrs["rows"]
            attrs["auto-resize"] = True
        return super().create_root(context)


class RichTextRenderer(WidgetRenderer):
    """Render HTML as the value of the built-in editor."""

    tag = "material-rich-text"


class JSONFieldRenderer(WidgetRenderer):
    """
    Renderer for JSON editor widgets.
    """

    tag = "material-json-field"


class TotalCounterRenderer(InputRenderer):
    """Keep the submitted field inside the element that calculates its value."""

    def create_root(self, context):
        attrs = context["widget"]["attrs"]
        options = _attributes(
            {key: attrs.pop(key, None) for key in ("expression", "round")}
        )
        attrs["readonly"] = True
        parent = self.root
        self.root = ElementTree.SubElement(parent, "mf-total-counter", options)
        field = super().create_root(context)
        self.root = parent
        return field


def _picker_time_zone():
    """Use the same clock as Django's datetime fields, including per-request overrides."""
    if not django_settings.USE_TZ:
        return "local"
    zone = timezone.get_current_timezone()
    if name := getattr(zone, "key", None):
        return name
    offset = zone.utcoffset(None)
    if offset is None:
        return timezone.get_current_timezone_name()
    if not offset:
        return "UTC"
    minutes = int(offset.total_seconds() / 60)
    hours, remainder = divmod(abs(minutes), 60)
    return f"{'+' if minutes >= 0 else '-'}{hours:02}:{remainder:02}"


class DateInputRenderer(WidgetRenderer):
    """
    Renderer for date input widgets.

    The field keeps the value in the ISO format and posts it the same way. What
    it can't show or post goes to a text field: a field with own
    `input_formats` and no ISO format in them, a time with seconds, a wrong
    date that has to be corrected.
    """

    tag = "material-date-field"
    iso_format = "%Y-%m-%d"
    format_key = "DATE_INPUT_FORMATS"

    def get_formats(self):
        """The formats set in the widget and the field, and all known ones."""
        custom = [getattr(self.widget, "format", None) or ""]
        if "input_formats" in vars(self.field):
            custom.extend(self.field.input_formats or [])
        custom = [item for item in custom if item]
        return custom, [self.iso_format, *custom, *get_format(self.format_key)]

    def accepts_iso(self):
        formats = getattr(self.field, "input_formats", None)
        return not formats or self.iso_format in formats

    def parse(self, value, formats):
        for item in formats:
            try:
                return datetime.strptime(value, item)
            except ValueError:
                continue

    def create_root(self, context):
        widget = context["widget"]
        custom, known = self.get_formats()
        value = self.parse(str(widget["value"]), known) if widget["value"] else None

        if (
            not self.accepts_iso()
            or (widget["value"] and value is None)
            or (value and (value.second or value.microsecond))
        ):
            widget["attrs"].setdefault(
                "placeholder", self.date_format_placeholder(known[1])
            )
            widget["attrs"].setdefault("tag", WidgetRenderer.tag)
            return super().create_root(context)

        widget["value"] = value.strftime(self.iso_format) if value else None
        if custom and not re.search(r"%[^dmbYHIMSp]", custom[0]):
            widget["attrs"].setdefault("format", custom[0])
        return self.create_picker(context)

    def create_picker(self, context):
        context["widget"]["attrs"]["time-zone"] = _picker_time_zone()
        return super().create_root(context)

    def date_format_placeholder(self, date_format):
        i18n = {
            "%Y": gettext("YYYY"),
            "%m": gettext("MM"),
            "%d": gettext("DD"),
            "%H": gettext("HH"),
            "%I": gettext("HH"),
            "%M": gettext("MM"),
            "%S": gettext("SS"),
            "%p": gettext("AM/PM"),
        }
        return re.sub(r"%.", lambda m: i18n.get(m.group(), m.group()), date_format)


class TimeInputRenderer(DateInputRenderer):
    """
    Renderer for time input widgets.
    """

    tag = "material-time-field"
    iso_format = "%H:%M"
    format_key = "TIME_INPUT_FORMATS"


class DateTimeInputRenderer(DateInputRenderer):
    """
    Renderer for datetime input widgets.
    """

    tag = "material-datetime-field"
    iso_format = "%Y-%m-%dT%H:%M"
    format_key = "DATETIME_INPUT_FORMATS"

    def accepts_iso(self):
        return True  # `forms.DateTimeField` always does

    def create_root(self, context):
        if django_settings.USE_TZ:
            context["widget"]["attrs"]["data-time-zone"] = _picker_time_zone()
        return super().create_root(context)


class InlineCalendarRenderer(DateInputRenderer):
    """
    Renderer for inline calendar widgets.

    The calendar is not a form field, `django-material.js` puts its date into
    the hidden one.
    """

    tag = "material-calendar"

    def create_picker(self, context):
        name, value = context["widget"]["name"], context["widget"]["value"] or ""
        with _group(self, context) as root:
            hidden = {"type": "hidden", "name": name, "value": value}
            ElementTree.SubElement(root, "input", hidden)
            attrs = {"dense": "dense", "value": value, "time-zone": _picker_time_zone()}
            ElementTree.SubElement(root, self.tag, attrs)
        return root


class SelectRenderer(WidgetRenderer):
    """
    Renderer for select widgets.
    """

    tag = "material-select"

    def create_root(self, context):
        context["widget"]["value"] = None  # the selected options say it
        root = super().create_root(context)

        has_blank = append_options(
            root,
            context["widget"]["optgroups"],
            getattr(self.widget, "choice_counts", None),
        )
        if self.is_required():
            root.attrib["required"] = "required"
        elif has_blank:
            root.attrib["clearable"] = "clearable"
        return root


class SelectMultipleRenderer(SelectRenderer):
    """Use two searchable lists for a finite set of choices with
    `forms.SelectMultiple(attrs={"tag": "material-transfer"})`.

    Works with MultipleChoiceField and ModelMultipleChoiceField. The component
    translates both panel titles. Override them with `available-label` and
    `chosen-label` in attrs. For large querysets use AjaxMultipleModelSelect.
    """


class SelectDateRenderer(WidgetRenderer):
    """Render Django's subwidgets in locale order, even for an invalid date."""

    def create_root(self, context):
        widget = context["widget"]
        name = widget["name"]
        parts = {
            self.widget.day_field % name: (gettext("Day"), 2),
            self.widget.month_field % name: (gettext("Month"), 4),
            self.widget.year_field % name: (gettext("Year"), 2),
        }
        with _group(self, context) as root:
            if aria_label := widget["attrs"].get("aria-label"):
                root.set("aria-label", str(aria_label))
            row = ElementTree.SubElement(root, "div", {"class": "mf-row mf-date"})
            for part in widget["subwidgets"]:
                label, tablet = parts[part["name"]]
                spans = _span_class(desktop=4, tablet=tablet, mobile=4)
                cell = ElementTree.SubElement(row, "div", {"class": spans})
                renderer = SelectRenderer(cell, self.bound_field)
                renderer.label = label
                select = renderer.create_root({"widget": part})
                # These describe the whole date on the fieldset.
                for attr in ("aria-label", "help-text", "error-text"):
                    select.attrib.pop(attr, None)
        return root


class DependentSelectRenderer(SelectRenderer):
    """
    Renderer for dependent select widgets, `django-material.js` asks the server
    for the new options.
    """

    def create_root(self, context):
        root = super().create_root(context)
        # all fields of a form in a formset have the same prefix
        prefix = root.attrib["name"].removesuffix(self.bound_field.name)
        root.attrib["data-depends-on"] = f"{prefix}{self.widget.depends_on}"
        return root


class CheckboxSelectMultipleRenderer(WidgetRenderer):
    """Give each named group a legend. Set the widget's columns to 2 or 3 for a grid."""

    tag = "material-checkbox"

    def create_root(self, context):
        columns = str(context["widget"]["attrs"].get("columns", 1))

        def choice_grid(group):
            if columns not in ("2", "3"):
                return group
            spans = _span_class(desktop=12 // int(columns), tablet=4, mobile=4)
            return ElementTree.SubElement(
                group, "div", {"class": f"mf-row mf-choices {spans}"}
            )

        with _group(self, context) as root:
            # An error on a checkbox blocks submission even after it is checked.
            if self.bound_field.errors:
                root.set("aria-invalid", "true")
            items = choice_grid(root)
            for name, options, _ in context["widget"]["optgroups"]:
                parent = items
                if name is not None and (label := _plain_text(name)):
                    group = ElementTree.SubElement(
                        items, "fieldset", {"class": "mf-group"}
                    )
                    _append_title(group, label, "legend", "label-large")
                    parent = choice_grid(group)
                for option in options:
                    attrs = _attributes(option["attrs"])
                    attrs.pop("columns", None)
                    attrs["name"] = option["name"]
                    attrs["value"] = str(option["value"])
                    attrs["label"] = _plain_text(option["label"])
                    ElementTree.SubElement(parent, attrs.pop("tag", self.tag), attrs)
        return root


class RadioSelectRenderer(WidgetRenderer):
    """
    Renderer for radio select widgets.
    """

    tag = "material-radio-group"

    def create_root(self, context):
        root = super().create_root(context)
        for _, options, _ in context["widget"]["optgroups"]:
            for option in options:
                attrs = {"value": str(option["value"])}
                attrs["label"] = _plain_text(option["label"])
                if option["attrs"].get("disabled"):
                    attrs["disabled"] = "disabled"
                ElementTree.SubElement(root, "material-radio", attrs)
        return root


class AjaxModelSelectRenderer(WidgetRenderer):
    """
    Renderer for AJAX model select widgets.

    The field asks the same page for the suggestions, see `FormAjaxCompleteMixin`.
    """

    tag = "material-autocomplete"

    def get_selected(self):
        try:
            value = self.field.to_python(self.bound_field.value())
        except ValidationError:
            return []
        return [] if value is None else [value]

    def create_root(self, context):
        context["widget"]["value"] = None  # the selected options say it
        root = super().create_root(context)
        root.attrib["src"] = "?" + urlencode({"_autocomplete": root.attrib["name"]})
        if not self.field.required:
            root.attrib["clearable"] = "clearable"
        for item in self.get_selected():
            attrs = {
                "value": str(self.field.prepare_value(item)),
                "selected": "selected",
            }
            option = ElementTree.SubElement(root, "material-option", attrs)
            option.text = str(self.field.label_from_instance(item))
        return root


class AjaxMultipleModelSelectRenderer(AjaxModelSelectRenderer):
    """
    Renderer for AJAX multiple model select widgets.
    """

    def get_selected(self):
        try:
            return self.field.to_python(self.bound_field.value())
        except ValidationError:
            return []

    def create_root(self, context):
        context["widget"]["attrs"]["multiple"] = True
        return super().create_root(context)


class FormWidgetRenderer(WidgetRenderer):
    """
    Renderer for form widgets.
    """

    def render(self, template_name, context, request=None):
        form = context["widget"]["value"]
        root = ElementTree.SubElement(self.root, "fieldset", {"class": "mf-fieldset"})
        _append_title(root, self.bound_field.label, tag="legend")

        layout = getattr(form, "layout", None) or FormLayout()
        root.append(layout.render_form(form))
        return root


class FormSetWidgetRenderer(WidgetRenderer):
    """Render the forms and an empty row for `django-material.js`."""

    def get_fields(self, form):
        excluded = {"DELETE"}
        if self.bound_field.value().can_order:
            excluded.add("ORDER")
        return [
            field
            for field in form
            if field.name not in excluded and not _is_hidden(field)
        ]

    def get_layout(self, form):
        layout = getattr(form, "layout", None)
        if layout is not None:
            return layout

        names = [field.name for field in self.get_fields(form)]
        size = next(size for size in (4, 3, 2, 1) if len(names) % size == 0)
        return Layout(*(Row(*names[i : i + size]) for i in range(0, len(names), size)))

    def append_order(self, row, fields, form, label):
        order = form["ORDER"]
        # Keep a custom ordering widget or one placed explicitly in the layout.
        for field in fields.iter():
            if field.get("name") == order.html_name:
                if field.get("type") != "hidden":
                    return
                break
        else:
            attrs = {"type": "hidden", "name": order.html_name, "hidden": ""}
            if order.value() is not None:
                attrs["value"] = str(order.value())
            ElementTree.SubElement(fields, "input", attrs)
            FormLayout().append_errors(order.errors, fields)
        ElementTree.SubElement(
            row,
            "material-icon-button",
            {
                "type": "button",
                "variant": "standard",
                "icon": "drag_indicator",
                "data-order": order.html_name,
                "aria-haspopup": "menu",
                "aria-label": f"{order.label} {label}",
            },
        )

    def append_actions(self, row, fields, form, label):
        url = getattr(form, "formset_edit_url", None)
        if url and url_has_allowed_host_and_scheme(str(url), allowed_hosts=set()):
            ElementTree.SubElement(
                row,
                "material-icon-button",
                {
                    "variant": "standard",
                    "icon": "edit",
                    "href": str(url),
                    "target": "_blank",
                    "data-edit-row": gettext("Edit"),
                    "aria-label": f"{gettext('Edit')} {label}",
                },
            )
        if "DELETE" not in form.fields or form.fields["DELETE"].disabled:
            return

        delete = form["DELETE"]
        # An explicit layout can supply its own deletion control.
        if any(field.get("name") == delete.html_name for field in fields.iter()):
            return

        attrs = {"type": "checkbox", "hidden": "", "name": delete.html_name}
        if delete.value():
            attrs["checked"] = ""
        ElementTree.SubElement(row, "input", attrs)
        ElementTree.SubElement(
            row,
            "material-icon-button",
            {
                "type": "button",
                "variant": "standard",
                "icon": "close",
                "data-remove": "",
                "aria-label": f"{gettext('Delete')} {label}",
            },
        )

    def create_body(self, root, formset):
        is_cards = isinstance(self.layout_node, FormSet)
        attrs = {"class": "mf-forms mf-row" if is_cards else "mf-forms"}
        return ElementTree.SubElement(root, "div", attrs)

    def render_form(self, root, form, number=""):
        if isinstance(self.layout_node, FormSet):
            attrs = {"variant": "outlined", "class": self.layout_node.card_class()}
            root = ElementTree.SubElement(root, "material-card", attrs)
        label = f"{_plain_text(self.bound_field.label)} {number}".strip()
        attrs = {"role": "group", "aria-label": label, "class": "mf-formset-row"}
        row = ElementTree.SubElement(root, "div", attrs)
        fields = self.get_layout(form).render_form(form)
        if self.bound_field.value().can_order:
            self.append_order(row, fields, form, label)
        row.append(fields)
        self.append_actions(row, fields, form, label)

    def render(self, template_name, context, request=None):
        formset = context["widget"]["value"]
        attrs = {"class": "mf-fieldset", "data-formset": formset.prefix}
        root = ElementTree.SubElement(self.root, "fieldset", attrs)
        _append_title(root, self.bound_field.label, tag="legend")

        FormLayout().append_errors(formset.non_form_errors(), root)
        FormLayout().append_hidden_fields(formset.management_form, root)

        self.can_add = getattr(formset, "can_add", True) and formset.max_num != 0
        forms_root = self.create_body(root, formset)
        ElementTree.SubElement(root, "span", {"class": "mf-spoken", "role": "status"})
        rows = formset
        if formset.can_order:
            forms_root.attrib["class"] += " mf-ordered"
            if formset.is_bound:
                # ordered_forms is unavailable after a validation error and
                # omits both blank and pending-deletion rows.
                def position(form):
                    value = form.cleaned_data.get("ORDER", form["ORDER"].initial)
                    return (value is None, value)

                rows = sorted(formset, key=position)
        for number, form in enumerate(rows, 1):
            self.render_form(forms_root, form, number)

        if not self.can_add:
            return root
        self.render_form(ElementTree.SubElement(root, "template"), formset.empty_form)

        attrs = {"type": "button", "variant": "text", "icon": "add"}
        button = ElementTree.SubElement(root, "material-button", attrs)
        button.text = gettext("Add")
        button.set(
            "aria-label", f"{button.text} {_plain_text(self.bound_field.label)}".strip()
        )
        return root


class TabularFormSetWidgetRenderer(FormSetWidgetRenderer):
    """One column per visible field, with the same controls as stacked forms."""

    def create_body(self, root, formset):
        wrapper = ElementTree.SubElement(root, "div", {"class": "mf-table-scroll"})
        table = ElementTree.SubElement(
            wrapper,
            "table",
            {"class": "mf-tabular", "aria-label": _plain_text(self.label)},
        )
        header = ElementTree.SubElement(ElementTree.SubElement(table, "thead"), "tr")

        def control_heading(title):
            attrs = {"scope": "col", "class": "mf-control", "aria-label": title}
            ElementTree.SubElement(header, "th", attrs)

        if formset.can_order:
            control_heading(gettext("Order"))
        self.columns = {}
        empty = formset.empty_form
        for field in self.get_fields(empty):
            label = _plain_text(field.label or field.name)
            ElementTree.SubElement(header, "th", {"scope": "col"}).text = label
            attrs = {"data-column": label}
            if isinstance(field.field, forms.IntegerField):
                attrs["class"] = "mf-number"
            self.columns[field.name] = attrs
        if not self.columns:
            ElementTree.SubElement(header, "th", {"scope": "col"})
        edit = any(getattr(form, "formset_edit_url", None) for form in formset)
        self.actions = (
            edit
            or (self.can_add and "DELETE" in empty.fields)
            or any(
                "DELETE" in form.fields and not form.fields["DELETE"].disabled
                for form in formset
            )
        )
        if self.actions:
            control_heading(gettext("Actions") if edit else gettext("Delete"))
        return ElementTree.SubElement(table, "tbody", {"class": "mf-forms"})

    def render_cell(self, layout, cell, field, number):
        if _is_hidden(field):
            return
        layout.append_field(cell, field)
        # Replace the field label with the column heading. Keep option labels
        # and the individual parts of multi-widgets intact.
        title = cell.get("data-column")
        for control in cell:
            if control.get("name") == field.html_name:
                control.attrib.pop("label", None)
            elif control.get("class") == "mf-group":
                if (legend := control.find("legend")) is not None:
                    control.remove(legend)
            else:
                continue
            if "aria-label" not in control.attrib:
                control.set("data-row-label", title)
                control.set("aria-label", f"{title} {number}".strip())

    def render_form(self, root, form, number=""):
        if root.tag == "template":
            root = ElementTree.SubElement(
                ElementTree.SubElement(root, "table"), "tbody"
            )
        label = f"{_plain_text(self.label)} {number}".strip()
        row = ElementTree.SubElement(
            root, "tr", {"class": "mf-formset-row", "aria-label": label}
        )
        formset = self.bound_field.value()
        if formset.can_order:
            handle = ElementTree.SubElement(row, "td", {"class": "mf-control"})

        layout = FormLayout()
        cells = {
            name: ElementTree.SubElement(row, "td", attrs)
            for name, attrs in self.columns.items()
        }
        # A table row may contain only cells, including for the hidden inputs.
        first = next(iter(cells.values()), None)
        if first is None:
            first = ElementTree.SubElement(row, "td", {"data-column": ""})
        layout.append_non_field_errors(form, first)
        layout.append_hidden_fields(form, first)
        if formset.can_order:
            self.append_order(handle, first, form, label)
        for name, cell in cells.items():
            self.render_cell(layout, cell, form[name], number)
        if self.actions:
            self.append_actions(
                ElementTree.SubElement(row, "td", {"class": "mf-control"}),
                first,
                form,
                label,
            )


class MultiValueRender(WidgetRenderer):
    """Render each part of a MultiWidget with its own widget renderer."""

    spans = None
    labels = None

    def part_labels(self, fields, fallback):
        """Prefer field labels, then configured labels and named widget suffixes."""
        labels = list(self.labels or [None] * len(self.widget.widgets))
        unnamed = []
        for index, suffix in enumerate(self.widget.widgets_names):
            if fields and fields[index].label:
                labels[index] = fields[index].label
            elif not labels[index] and suffix and not suffix[1:].isdigit():
                labels[index] = pretty_name(suffix[1:])
            if not labels[index] and not _is_hidden_widget(self.widget.widgets[index]):
                unnamed.append(index)
        for number, index in enumerate(unnamed, 1):
            labels[index] = fallback if len(unnamed) == 1 else f"{fallback} {number}"
        return labels

    def render(self, template_name, context, request=None):
        attrs = {"class": "mf-parts", "role": "group"}
        label = context["widget"]["attrs"].get("aria-label") or self.label
        if label:
            attrs["aria-label"] = _plain_text(label)
        root = ElementTree.SubElement(self.root, "div", attrs)
        parts = self.widget.widgets
        fields = getattr(self.field, "fields", None)
        labels = self.part_labels(
            fields, self.label or label or pretty_name(self.bound_field.name)
        )
        # Equal flex weights work for any number of parts, including five.
        sizes = _children_sizes(self.spans) if self.spans else [1] * len(parts)
        show_messages = self.show_messages
        for index, part in enumerate(context["widget"]["subwidgets"]):
            widget = parts[index]
            hidden = _is_hidden_widget(widget)
            attrs = (
                {"hidden": "hidden"}
                if hidden
                else {"class": f"mf-desktop-{sizes[index]}"}
            )
            cell = ElementTree.SubElement(root, "div", attrs)
            renderer = self.get_renderer(widget)(cell, self.bound_field)
            renderer.field = fields[index] if fields else self.field
            renderer.widget, renderer.label = widget, labels[index]
            renderer.show_messages = show_messages and not hidden
            if not hidden:
                show_messages = False
            # Django copies the parent's attrs to all descendants. The shared
            # aria-label names the group, not each of its controls.
            if "aria-label" not in widget.attrs:
                part["attrs"].pop("aria-label", None)
            renderer.render(part["template_name"], {"widget": part}, request)
        return root


class SplitDateTimeRenderer(MultiValueRender):
    """
    Renderer for a date and a time next to each other.
    """

    labels = [None, gettext_lazy("Time")]

    def render(self, template_name, context, request=None):
        if django_settings.USE_TZ:
            time = context["widget"]["subwidgets"][1]
            time["attrs"]["data-time-zone"] = _picker_time_zone()
        return super().render(template_name, context, request)


class FilterRangeRenderer(WidgetRenderer):
    """Keep django-filter's suffixed names and label each end of the range."""

    labels = (gettext_lazy("From"), gettext_lazy("To"))

    def render(self, template_name, context, request=None):
        with _group(self, context) as root:
            if self.bound_field.errors:
                root.set("aria-invalid", "true")
            if aria_label := context["widget"]["attrs"].get("aria-label"):
                root.set("aria-label", str(aria_label))
            row = ElementTree.SubElement(
                root, "div", {"class": "mf-row mf-filter-pair"}
            )
            fields = getattr(self.field, "fields", None) or [self.field] * 2
            for field, widget, part, label in zip(
                fields,
                self.widget.widgets,
                context["widget"]["subwidgets"],
                self.labels,
            ):
                # DateRangeWidget uses plain text inputs for dates, times and datetimes.
                if type(widget) is forms.TextInput and isinstance(
                    self.widget, filter_widgets.DateRangeWidget
                ):
                    widget = field.widget
                cell = ElementTree.SubElement(
                    row, "div", {"class": _span_class(6, 4, 4)}
                )
                renderer = WidgetRenderer.get_renderer(widget)(cell, self.bound_field)
                renderer.field, renderer.widget, renderer.label = field, widget, label
                control = renderer.create_root({"widget": part})
                # MultiValueField reports a single error list for the pair.
                for attr in ("aria-label", "help-text", "error", "error-text"):
                    control.attrib.pop(attr, None)
        return root


class FilterLookupRenderer(FilterRangeRenderer):
    labels = (gettext_lazy("Value"), gettext_lazy("Condition"))


class FilterValuesRenderer(WidgetRenderer):
    """Edit each value separately while keeping django-filter's query format."""

    def render_values(self, attrs, value):
        field = self.bound_field
        name = field.html_name
        if field.help_text == gettext("Multiple values may be separated by commas."):
            self.bound_field = copy(field)
            self.bound_field.help_text = ""
        if isinstance(self.field, BaseRangeField):
            return self.render_range(attrs, value)
        if isinstance(
            self.field,
            (forms.ModelChoiceField, forms.MultipleChoiceField, forms.NullBooleanField),
        ) or (
            isinstance(self.field, forms.ChoiceField)
            and isinstance(self.widget, filter_widgets.QueryArrayWidget)
        ):
            choices = (
                forms.NullBooleanSelect().choices[1:]
                if isinstance(self.field, forms.NullBooleanField)
                else self.field.choices
            )
            widget = forms.SelectMultiple(attrs=self.widget.attrs, choices=choices)
            if not isinstance(self.widget, filter_widgets.QueryArrayWidget):
                attrs["data-csv"] = name
            widget.render(
                name,
                value,
                attrs,
                renderer=SelectMultipleRenderer(self.root, self.bound_field),
            )
            return

        # OrderingFilter uses a single-choice field for each priority. A
        # multiple select would lose that order when rendering the options.
        if isinstance(self.field, forms.ChoiceField):
            self.widget = forms.Select(
                attrs=self.widget.attrs, choices=self.field.choices
            )
        values = value if isinstance(value, (list, tuple)) else [value]
        attrs = self.widget.build_attrs(self.widget.attrs, attrs)
        with _group(self, {"widget": {"attrs": attrs}}) as root:
            if not isinstance(self.widget, filter_widgets.QueryArrayWidget):
                root.set("data-csv", name)
            root.set("data-filter-values", "")
            if field.errors:
                root.set("aria-invalid", "true")
            for index, item in enumerate(values or [None], 1):
                self.append_value(root, attrs, item, index, single=len(values) <= 1)
            if not attrs.get("disabled"):
                template = ElementTree.SubElement(root, "template")
                self.append_value(template, attrs, None, 0)
                button = ElementTree.SubElement(
                    root,
                    "material-button",
                    {
                        "type": "button",
                        "variant": "text",
                        "icon": "add",
                        "aria-label": f"{gettext('Add')} {_plain_text(self.label)}",
                    },
                )
                button.text = gettext("Add")

    def render_range(self, attrs, value):
        name = self.bound_field.html_name
        values = value if isinstance(value, (list, tuple)) else [value]
        if len(values) > 2:
            # Keep all the submitted text available to correct a malformed range.
            self.widget.render(
                name, values, attrs, renderer=InputRenderer(self.root, self.bound_field)
            )
            return
        # BaseRangeField always installs CSVWidget, even for dates and numbers.
        widget = (
            forms.Select(choices=self.field.choices)
            if isinstance(self.field, forms.ChoiceField)
            else forms.TextInput
        )
        for field_type in (
            forms.DateTimeField,
            forms.DateField,
            forms.TimeField,
            forms.IntegerField,
        ):
            if isinstance(self.field, field_type):
                widget = field_type.widget
                break
        pair = forms.MultiWidget([widget, widget], attrs=self.widget.attrs)
        context = pair.get_context(name, values, attrs)
        for part in context["widget"]["subwidgets"]:
            part["name"] = name
            if any(v not in EMPTY_VALUES for v in values):
                part["attrs"]["required"] = True
        renderer = FilterRangeRenderer(self.root, self.bound_field)
        renderer.widget = pair
        group = renderer.render(None, context)
        group.set("data-csv", name)
        if self.field.required:
            group.set("data-required", "")
        return group

    def append_value(self, root, attrs, value, index, *, single=False):
        row = ElementTree.SubElement(root, "div", {"class": "mf-filter-value"})
        ordered = isinstance(self.widget, forms.Select)
        label = f"{gettext('Order') if ordered else gettext('Value')} {index}"
        part_attrs = attrs.copy()
        if "id" in attrs:
            part_attrs["id"] = f"{attrs['id']}_{index}"
        context = self.widget.get_context(self.bound_field.html_name, value, part_attrs)
        renderer = self.get_renderer(self.widget)(row, self.bound_field)
        renderer.label = label
        control = renderer.create_root(context)
        # With more than one priority the row already has a remove button.
        if ordered and not single:
            control.attrib.pop("clearable", None)
        for attr in ("aria-label", "help-text", "error", "error-text", "required"):
            control.attrib.pop(attr, None)
        if not attrs.get("disabled"):
            actions = [("close", gettext("Delete"))]
            if ordered:
                actions.insert(0, ("arrow_upward", gettext("Move up")))
            for icon, action in actions:
                ElementTree.SubElement(
                    row,
                    "material-icon-button",
                    {
                        "type": "button",
                        "variant": "standard",
                        "icon": icon,
                        "aria-label": f"{action} {label}",
                    },
                )


class FilterLinksRenderer(WidgetRenderer):
    """Link to each choice and keep the current value when submitting other filters."""

    def render(self, template_name, context, request=None):
        widget = context["widget"]
        name = widget["name"]
        data = self.bound_field.form.data.copy()
        data.pop("page", None)
        with _group(self, context) as root:
            links = ElementTree.SubElement(root, "div", {"class": "mf-filter-links"})
            for _, options, _ in widget["optgroups"]:
                for option in options:
                    key = str(option["value"])
                    label = _plain_text(option["label"])
                    if not key and label == model_fields.BLANK_CHOICE_DASH[0][1]:
                        label = gettext("All")
                    data[name] = key
                    chip = {
                        "variant": "filter",
                        "label": label,
                        "href": "?" + urlencode(data, doseq=True),
                    }
                    if option["selected"]:
                        chip["selected"] = ""
                        chip["aria-current"] = "true"
                        if not widget["attrs"].get("disabled"):
                            ElementTree.SubElement(
                                root,
                                "input",
                                {"type": "hidden", "name": name, "value": key},
                            )
                    if widget["attrs"].get("disabled"):
                        chip["disabled"] = ""
                    ElementTree.SubElement(links, "material-chip", chip)
        return root


def append_options(root: ElementTree.Element, optgroups, counts=None):
    """
    Append the choices of a select.

    Return True for Django's blank choice so the field has a clear button.
    With counts the menu also shows this choice to let users see the total.
    """
    blank_labels = ("---------", str(getattr(model_fields, "BLANK_CHOICE_LABEL", "")))
    has_blank = False
    for name, options, _ in optgroups:
        parent = root
        if name:
            attrs = {"label": str(name)}
            parent = ElementTree.SubElement(root, "material-optgroup", attrs)
        for option in options:
            label = _plain_text(option["label"])
            if option["value"] in ("", None) and label in blank_labels:
                has_blank = True
                if counts is None:
                    continue
                label = gettext("All")
            attrs = {**_attributes(option["attrs"]), "value": str(option["value"])}
            element = ElementTree.SubElement(parent, "material-option", attrs)
            if counts is None:
                element.text = label
            else:
                element.set("label", label)
                trailing = ElementTree.SubElement(element, "span", {"slot": "trailing"})
                trailing.text = str(counts.get(attrs["value"], 0))
    return has_blank


def _span_class(desktop: int, tablet: int, mobile: int):
    """
    How many columns of a row the element takes, see `.mf-row`. Not a `style`, a
    strict Content Security Policy forbids it.
    """
    return f"mf-desktop-{desktop} mf-tablet-{tablet} mf-mobile-{mobile}"


def _append_title(root, text, tag, typescale="title-medium"):
    if text:
        attrs = {"class": f"md-typescale-{typescale}"}
        ElementTree.SubElement(root, tag, attrs).text = str(text)


@contextmanager
def _group(renderer, context):
    """A caption, several tags, and a help or an error under them."""
    field = renderer.bound_field
    group = ElementTree.SubElement(renderer.root, "fieldset", {"class": "mf-group"})
    label = _plain_text(renderer.label)
    if label and renderer.is_required():
        label += " *"
    _append_title(group, label, "legend", "body-medium")

    yield group

    link = _help_link(field)
    group_id = context["widget"]["attrs"].get("id")
    if group_id:
        group.set("id", group_id)
    if not renderer.show_messages:
        return
    descriptions = []

    def describe(paragraph, suffix):
        if group_id or link is not None:
            name = f"{group_id or field.html_name}_{suffix}"
            paragraph.set("id", name)
            descriptions.append(name)

    if field.errors:
        error = ElementTree.SubElement(
            group, "p", {"class": "mf-support mf-error", "role": "alert"}
        )
        error.text = " ".join(field.errors)
        describe(error, "error" if link is not None else "text")
    if field.help_text and (not field.errors or link is not None):
        hint = ElementTree.SubElement(group, "p", {"class": "mf-support"})
        hint.text = _plain_text(field.help_text, is_html=True)
        describe(hint, "text")
        if link is not None:
            hint.text += " "
            hint.append(link)
    if descriptions:
        group.set("aria-describedby", " ".join(descriptions))


class FormLayout:
    """
    Default form layout for rendering Django forms into HTML
    """

    def append_errors(self, errors, root: ElementTree.Element):
        """
        Append the messages that don't belong to one visible field.
        """
        if errors:
            attrs = {"class": "mf-errors", "role": "alert", "tabindex": "-1"}
            wrapper = ElementTree.SubElement(root, "div", attrs)
            for error in errors:
                ElementTree.SubElement(wrapper, "p").text = str(error)

    def append_non_field_errors(self, form: forms.Form, root: ElementTree.Element):
        """
        Collect and append any non-field-specific error messages from the form
        to the XML structure.
        """
        errors = list(form.non_field_errors())
        for bound_field in form:
            if _is_hidden(bound_field):
                errors.extend(bound_field.errors)
        self.append_errors(errors, root)

    def append_hidden_fields(self, form: forms.Form, root: ElementTree.Element):
        """
        Find and append hidden fields from the form to the XML structure.
        """
        hidden_fields = [field for field in form if _is_hidden(field)]
        if hidden_fields:
            wrapper = ElementTree.SubElement(root, "div", {"hidden": "hidden"})
            for bound_field in hidden_fields:
                self.append_field(wrapper, bound_field)

    def append_visible_fields(self, form: forms.Form, root: ElementTree.Element):
        """
        Find and append visible fields from the form to the XML structure.
        """
        for bound_field in form:
            if not _is_hidden(bound_field):
                self.append_field(root, bound_field)

    def append_field(
        self,
        root: ElementTree.Element,
        bound_field: forms.BoundField,
        renderer_class=None,
        layout_node=None,
    ):
        """
        Append a single form field to the XML structure, applying the appropriate widget renderer.
        """
        widget = bound_field.field.widget
        value = bound_field.value()
        if renderer_class is None:
            if isinstance(widget, filter_widgets.BaseCSVWidget) and not _is_hidden(
                bound_field
            ):
                renderer_class = FilterValuesRenderer
            else:
                renderer_class = WidgetRenderer.get_renderer(widget)
                if (
                    renderer_class is InputRenderer
                    and isinstance(bound_field.field, forms.DurationField)
                    and type(widget) is forms.TextInput
                    and widget.input_type == "text"
                    and not widget.attrs
                ):
                    renderer_class = DurationRenderer

        if bound_field.field.localize:
            widget.is_localized = True
        # SelectRenderer sets required itself. Django's native Select would
        # query the first choice to check whether it can use that attribute.
        attrs_widget = widget
        if (
            isinstance(widget, forms.Select)
            and not widget.allow_multiple_selected
            and issubclass(renderer_class, SelectRenderer)
        ):
            attrs_widget = copy(widget)
            attrs_widget.choices = ()
        attrs = bound_field.build_widget_attrs({}, attrs_widget)
        # The tags have own help and error texts, there is nothing to refer to
        attrs.pop("aria-describedby", None)
        attrs.pop("aria-invalid", None)
        if bound_field.auto_id and "id" not in widget.attrs:
            attrs.setdefault("id", bound_field.auto_id)

        if renderer_class is DjangoWidgetRenderer:
            return renderer_class(root, bound_field, layout_node).render_widget(
                bound_field.html_name, value, attrs
            )
        if renderer_class is FilterValuesRenderer:
            return renderer_class(root, bound_field, layout_node).render_values(
                attrs, value
            )
        if isinstance(widget, filter_widgets.LinkWidget):
            # LinkWidget writes HTML directly. Select supplies the same choices
            # to the registered renderer through Django's normal widget context.
            widget = forms.Select(attrs=widget.attrs, choices=widget.choices)
        widget.render(
            name=bound_field.html_name,
            value=value,
            attrs=attrs,
            renderer=renderer_class(root, bound_field, layout_node),
        )

    def render_field(self, field: forms.BoundField, *, context=None):
        """Render just the field and its errors, without a form wrapper."""
        root = ElementTree.Element(None)  # Serialize only the children.
        if _is_hidden(field):
            self.append_errors(field.errors, root)
        self.append_field(root, field)
        return _render_html(root, context)

    def render_form(self, form: forms.Form) -> ElementTree.Element:
        """
        Render the entire form into a structured XML element.
        """
        root = ElementTree.Element("div", {"class": "mf-form"})
        self.append_non_field_errors(form, root)
        self.append_hidden_fields(form, root)
        self.append_visible_fields(form, root)
        return root

    def render(self, form: forms.Form, *, context=None):
        """Render the form, including values in nested forms, in one context."""
        return _render_html(self.render_form(form), context)


class Layout(FormLayout):
    """
    Customizable form layout that supports the dynamic arrangement of form fields.

    This class provides an interface for arranging form elements in a structured manner.

    Attributes:
        children (list): A list of child elements to be added to the layout.


    Example:

    .. code-block:: python

        layout = Layout(
            "username",
            Row("password", "confirm_password"),
        )

    """

    def __init__(self, *elements, **kwargs):
        self.children = _convert_to_children(elements)
        super().__init__(**kwargs)

    def append_visible_fields(self, form: forms.Form, root: ElementTree.Element):
        for child in self.children:
            if _is_visible(child, form):
                child.append(self, form, root)


class LayoutNode(object):
    """
    Base class for self-rendered nodes.

    This class represents a node in a layout that can render itself based on
    specified grid sizes for different devices: 12 columns on desktop, 8 on
    tablet (a window under 840px) and 4 on mobile (under 600px).
    """

    def __init__(self, desktop=AUTO, tablet=AUTO, mobile=AUTO):
        assert desktop == AUTO or 1 <= desktop <= 12
        self.desktop = desktop

        assert tablet == AUTO or 1 <= tablet <= 8
        self.tablet = tablet

        assert mobile == AUTO or 1 <= mobile <= 4
        self.mobile = mobile

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        raise NotImplementedError("Subclass should override this")


class Column(LayoutNode):
    """
    Represents a column in the layout, where elements are vertically stacked.

    This class provides an interface for vertically arranging form elements in a column-like manner.
    It's particularly useful for grouping form fields or other layout components in vertical stacks
    within a broader grid layout.

    Attributes:
        ``id_`` (str, optional): Optional identifier for the column.
        children (list): A list of child elements (converted from input elements) to be added to the column.

    Example:

    .. code-block:: python

       layout = Layout(
            Row(
                Column('first_name', 'last_name', desktop=8, tablet=6),
                'sex_options'
            )
        )
    """

    def __init__(self, *elements, **kwargs):
        self.id_ = kwargs.pop("id_", None)
        self.children = _convert_to_children(elements)
        super().__init__(**kwargs)

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        if self.children:
            wrapper = ElementTree.SubElement(root, "div", {"class": "mf-column"})
            if self.id_:
                wrapper.attrib["id"] = self.id_
            for child in self.children:
                if _is_visible(child, form):
                    child.append(layout, form, wrapper)


class Row(LayoutNode):
    """
    Represents a row in the layout, where elements are aligned in a single line horizontally.

    This class is used to horizontally arrange form elements or layout components.
    Each element in a row is rendered side by side, taking into account the various device-specific grid settings
    such as desktop, tablet, and mobile.

    Attributes:
        ``id_`` (str, optional): Optional identifier for the row.
        children (list): A list of child elements (converted from input elements) to be added to the row.

    Example:

    .. code-block:: python

        layout = Layout(
            Row(
                'first_name',
                Row('last_name', 'sex', tablet=5)
            )
        )
    """

    def __init__(self, *elements, **kwargs):
        self.id_ = kwargs.pop("id_", None)
        self.children = _convert_to_children(elements)
        super().__init__(**kwargs)

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        desktop = _children_sizes(
            [child.desktop for child in self.children],
            grid_size=12,
            grid_name="desktop",
            keep_in_row=True,
        )
        tablet = _children_sizes(
            [child.tablet for child in self.children],
            grid_size=8,
            grid_name="tablet",
            keep_in_row=False,
        )
        mobile = _children_sizes(
            [child.mobile for child in self.children],
            grid_size=4,
            grid_name="mobile",
            keep_in_row=False,
        )

        wrapper = ElementTree.SubElement(root, "div", {"class": "mf-row"})
        if self.id_:
            wrapper.attrib["id"] = self.id_
        # Keep the declared widths even when a field is hidden on this form.
        for child, *sizes in zip(self.children, desktop, tablet, mobile):
            if not _is_visible(child, form):
                continue
            attrs = {"class": _span_class(*sizes)}
            child.append(layout, form, ElementTree.SubElement(wrapper, "div", attrs))


class Span(LayoutNode):
    """
    Represents a form field spanned over multiple columns within a layout.

    The `Span` class allows form fields to span across multiple columns in a layout.
    By default, the span size is determined automatically based on the row's configuration.
    However, specific sizes for different device breakpoints (like desktop, tablet, and mobile) can also be provided.

    Attributes:
        field_name (str): Name of the form field that this span represents.

    Example:

    .. code-block:: python

        layout = Layout(
            Row(Span('first_name'), Span('last_name')),
            Row(
                Span('email', tablet=6, mobile=3),
                'sex'
            )
        )

    Behavior:
        On desktop:
            - All auto-sized elements will be spread equally over the free space of a row,
              excluding space occupied by elements with specific sizes.

        On tablet and mobile:
            - If all elements in a row have auto-sizes, each element will be placed in a new line.
            - If even one element in a row has a specific size, all auto-sized elements will be
              kept in a single line, similar to desktop behavior.

    """

    def __init__(self, field_name, **kwargs):
        self.field_name = field_name
        super().__init__(**kwargs)

    def __str__(self):
        return f"Field {self.field_name} <{self.desktop}, {self.tablet}, {self.mobile}>"

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        try:
            bound_field = form[self.field_name]
        except KeyError as exc:
            raise ValueError(
                f"{self.field_name} field not found in the {type(form).__name__}"
            ) from exc

        layout.append_field(root, bound_field, layout_node=self)


class Value(LayoutNode):
    """Display a saved model field or the result of a callable on the instance.

    For example, `Row(Value("created_at"), Value(total, label="Total"))`.
    A named value is excluded from the form's fields. On create, values are
    hidden until the object has been saved.
    Choose the layout in the view's layout property for request-specific values.
    """

    def __init__(self, source, label=None, **kwargs):
        super().__init__(**kwargs)
        self.source = source
        self.label = label
        if callable(source) and label is None:
            self.label = getattr(source, "short_description", None) or pretty_name(
                getattr(source, "__name__", type(source).__name__)
            )

    def append(self, layout, form, root):
        if isinstance(layout, ValueLayout):
            # Only use data the detail view chose to disclose.
            name = self.label if callable(self.source) else self.source
            layout.append_field(root, None, layout_node=Span(name))
            return
        obj = form.instance
        if callable(self.source):
            root.append(_ValueElement(None, self.label, self.source(obj)))
        elif item := _field_data(obj, obj._meta.get_field(self.source)):
            field, label, value = item
            root.append(_ValueElement(field, self.label or label, value))


class Caption(LayoutNode):
    """
    A heading between the fields.
    """

    def __init__(self, text, **kwargs):
        self.text = text
        super().__init__(**kwargs)

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        _append_title(root, self.text, "h4", "title-small")


def _first_error(group):
    """Include errors from nested forms and formsets in the rendered group."""
    for element in group.iter():
        if "error" in element.attrib:
            return element.get("error-text", "")
        if element.get("role") == "alert":
            return " ".join(element.itertext())
    return None


def _field_labels(group, layout, form):
    """Name what a closed section contains: its fields and titled groups."""
    for node in getattr(group, "children", ()):
        if not _is_visible(node, form):
            continue
        if isinstance(node, FieldSet) and node.title:
            label = node.title
        elif not isinstance(node, (Span, Value)):
            yield from _field_labels(node, layout, form)
            continue
        elif isinstance(layout, ValueLayout):
            name = getattr(node, "field_name", None) or node.source
            name = node.label if callable(name) else name
            label = layout.data[name][1] if name in layout.data else None
        elif isinstance(node, Span):
            label = form[node.field_name].label or pretty_name(node.field_name)
        else:
            label = (
                node.label or form.instance._meta.get_field(node.source).verbose_name
            )
        if label:
            yield capfirst(_plain_text(label))


class FieldSet(Column):
    """A titled group of fields.

    Use `FieldSet("Contact details", "email", "phone", collapsed=True)` to
    start closed unless a field in this section has a validation error. A
    closed section lists the names of its fields.
    """

    def __init__(self, title, *elements, collapsed=False, **kwargs):
        self.title = title
        self.collapsed = collapsed
        super().__init__(*elements, **kwargs)

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        tag, heading = (
            ("details", "summary") if self.collapsed else ("fieldset", "legend")
        )
        wrapper = ElementTree.SubElement(root, tag, {"class": "mf-fieldset"})
        _append_title(wrapper, self.title, heading)
        if self.collapsed and (labels := list(_field_labels(self, layout, form))):
            attrs = {"class": "mf-contents md-typescale-body-medium"}
            hint = ElementTree.SubElement(wrapper[-1], "span", attrs)
            hint.text = ", ".join(labels)
        super().append(layout, form, wrapper)
        if self.collapsed and _first_error(wrapper) is not None:
            wrapper.set("open", "")


class Tabs(Column):
    """Show fields, formsets or titled field groups as tabs of one form.

    Use `Tabs("emails", FormSet("addresses", card_desktop=6))` for two
    formsets, or `Tabs(FieldSet("Contact", "email", "phone"), "notes")`.
    """

    def __init__(self, *elements, **kwargs):
        super().__init__(*elements, **kwargs)
        for child in self.children:
            if not isinstance(child, (Span, FieldSet)):
                raise ValueError("Group fields in a titled FieldSet inside Tabs.")

    @staticmethod
    def _label(child, form):
        if isinstance(child, FieldSet):
            if not child.title:
                raise ValueError("A FieldSet inside Tabs needs a title.")
            return _plain_text(child.title)
        return _plain_text(
            form[child.field_name].label or pretty_name(child.field_name)
        )

    def append(self, layout, form, root):
        children = [child for child in self.children if _is_visible(child, form)]
        if len(children) < 2 or isinstance(layout, ValueLayout):
            return super().append(layout, form, root)

        wrapper = ElementTree.SubElement(root, "div", {"class": "mf-column"})
        if self.id_:
            wrapper.set("id", self.id_)
        tabs = ElementTree.SubElement(wrapper, "material-tabs", {"class": "mf-tabs"})
        if len(children) > 3:
            tabs.set("scrollable", "")
        # Keep the form prefix so a new formset row gets its own panel IDs.
        prefix = form.add_prefix(f"mf-tabs-{uuid4().hex}")
        first_invalid = None
        for index, child in enumerate(children):
            panel_id = f"{prefix}-{index}"
            panel = ElementTree.SubElement(
                wrapper, "div", {"id": panel_id, "role": "tabpanel", "hidden": ""}
            )
            child.append(layout, form, panel)
            attrs = {
                "value": str(index),
                "label": self._label(child, form),
                "panel": panel_id,
            }
            tab = ElementTree.SubElement(tabs, "material-tab", attrs)
            error = _first_error(panel)
            if error is not None:
                ElementTree.SubElement(
                    tab, "material-badge", {"slot": "badge", "aria-label": error}
                )
                if first_invalid is None:
                    first_invalid = tab, panel

        tab, panel = first_invalid or (tabs[0], wrapper[1])
        tab.set("selected", "")
        del panel.attrib["hidden"]


class Tag(LayoutNode):
    """
    Represents an HTML tag for custom layout definitions.

    Attributes:
        tag_name (str): The name of the HTML tag.
        attrs (dict): Attributes to be set on the tag.

    Example:

    .. code-block:: python

        layout = Layout(
            "customer_name",
            Row("quantity", "unit_price", "total"),
            Tag("h4", class_="my_tag", text="Title"),
        )
    """

    def __init__(self, tag_name, text=None, **attrs):
        """
        Initializes the Tag with its name, attributes, and text content.

        Args:
            tag_name (str): The name of the HTML tag.
            text (str, optional): Textual content of the tag.
            **attrs: Attributes for the tag.
        """
        super().__init__()
        self.tag_name = tag_name
        self.text = text

        css_class = attrs.pop("class_", None)
        if css_class:
            attrs["class"] = css_class
        self.attrs = attrs

    def append(self, layout: FormLayout, form: forms.Form, root: ElementTree.Element):
        element = ElementTree.SubElement(root, self.tag_name, _attributes(self.attrs))
        element.text = None if self.text is None else str(self.text)
        return element


class FormSet(Span):
    """
    Render stacked inline formsets.

    This class represents a formset field that is rendered as a stacked inline
    layout, suitable for different device sizes (desktop, tablet, mobile).
    It extends the `Span` class and adds specific attributes for card sizes.

    Example:

    .. code-block:: python

        class AddressForm(Form):
            line_1 = forms.CharField(max_length=250)
            line_2 = forms.CharField(max_length=250)
            state = forms.CharField(max_length=100)
            city = forms.CharField(max_length=100)
            zipcode = forms.CharField(max_length=10)

            layout = Layout(
                Caption("Address"),
                "line_1",
                "line_2",
                "state",
                Row("city", "zipcode"),
            )


        AddressFormSet = forms.formset_factory(AddressForm, extra=3, can_delete=True)

        class SignupForm(Form):
            username = forms.CharField(
                max_length=50,
                widget=forms.TextInput(attrs={"leading-icon": "account_box"}),
            )
            first_name = forms.CharField(max_length=250)
            last_name = forms.CharField(max_length=250)
            date_of_birth = forms.DateField()
            emails = FormSetField(formset_class=EmailFormSet)
            addresses = FormSetField(formset_class=AddressFormSet)

            layout = Layout(
                "username",
                Row("first_name", "last_name", "date_of_birth"),
                "emails",
                FormSet("addresses", card_desktop=4),
            )

    """

    def __init__(
        self,
        formset_field_name: str,
        card_desktop: int = 12,
        card_tablet: int = 8,
        card_mobile: int = 4,
        **kwargs,
    ):
        assert 1 <= card_desktop <= 12
        self.card_desktop = card_desktop

        assert 1 <= card_tablet <= 8
        self.card_tablet = card_tablet

        assert 1 <= card_mobile <= 4
        self.card_mobile = card_mobile

        super().__init__(formset_field_name, **kwargs)

    def card_class(self):
        return _span_class(self.card_desktop, self.card_tablet, self.card_mobile)


class TabularFormSet(Span):
    """Lay out a formset's visible fields in declaration order, one row per form."""

    def append(self, layout, form, root):
        layout.append_field(
            root,
            form[self.field_name],
            renderer_class=TabularFormSetWidgetRenderer,
            layout_node=self,
        )


def _link(url, text):
    return format_html('<a href="{}">{}</a>', url, text) if url else text


def _object_link(context, obj):
    """A link, if the site has a page for the object and the user may see it."""
    request = context.get("request")
    try:
        site = request.resolver_match.site
        return _link(site.get_absolute_url(request, obj), obj)
    except (AttributeError, NoReverseMatch):
        return obj


def _display(context, field, value):
    if value in EMPTY_VALUES:
        return "—"
    if isinstance(value, QuerySet):
        links = [(_object_link(context, obj),) for obj in value]
        return format_html_join(", ", "{}", links) or "—"
    if isinstance(value, Model):
        return _object_link(context, value)
    if isinstance(value, FieldFile):
        return _link(value.url, value)
    if isinstance(field, (EmailField, URLField)):
        return urlize(value)
    return render_value_in_context(value, context)


class _ValueElement(ElementTree.Element):
    """Defer formatting until the template context is available."""

    def __init__(self, field, label, value):
        super().__init__("mf-value")
        self.field, self.label, self.value = field, label, value


class _WidgetElement(ElementTree.Element):
    """A Django widget may return several elements and non-XML HTML."""

    def __init__(self):
        super().__init__("mf-widget")


def _append_related_buttons(root, related_field):
    """Wrap the rendered control after tabular formsets have set row labels."""
    for parent in list(root.iter()):
        for index, control in enumerate(parent):
            if control.tag not in ("material-select", "material-autocomplete"):
                continue
            if not (relation := related_field(control.get("name", ""))):
                continue
            bound, _ = relation
            label = f"{gettext('Actions')} · {_plain_text(bound.label or bound.name)}"
            group = parent[index] = ElementTree.Element("div", {"class": "mf-relation"})
            group.append(control)
            ElementTree.SubElement(
                group,
                "material-icon-button",
                {
                    "type": "button",
                    "variant": "standard",
                    "icon": "more_vert",
                    "aria-label": label,
                    "title": label,
                    "aria-haspopup": "menu",
                    "aria-expanded": "false",
                    "data-row-label": label,
                },
            )


def _render_html(root, context):
    if context and (related_field := context.get("material_related_field")):
        _append_related_buttons(root, related_field)
    html = ElementTree.tostring(root, encoding="unicode", method="html")
    if "<mf-value>" not in html and "<mf-widget>" not in html:
        return mark_safe(html)
    # ElementTree escapes text, including user input that looks like a slot.
    # Insert widget HTML, links and localized values after serializing the form.
    context = context or Context()
    html = (
        html.replace("{", "{{")
        .replace("}", "}}")
        .replace("<mf-widget></mf-widget>", "{}")
        .replace(
            "<mf-value></mf-value>",
            '<div class="mf-value"><span>{}</span><div>{}</div></div>',
        )
    )
    texts = []
    for item in root.iter():
        if isinstance(item, _ValueElement):
            texts.extend((item.label, _display(context, item.field, item.value)))
        elif isinstance(item, _WidgetElement):
            texts.append(item.html)
    return format_html(html, *texts)


class ValueLayout(FormLayout):
    """
    The values of an object in the layout of its form, each one where the form
    has the field. What the form doesn't have comes after it.
    """

    groups = ("mf-row", "mf-column", "mf-fieldset")

    def __init__(self, layout=None):
        self.children = getattr(layout, "children", ())

    def append_field(self, root, bound_field, renderer_class=None, layout_node=None):
        item = self.data.pop(layout_node.field_name, None)
        if item:
            root.append(_ValueElement(*item))

    def render(self, data, *, context=None):
        """Place the field, label and value triples supplied by the detail view."""
        self.data = {
            getattr(field, "name", label): (field, label, value)
            for field, label, value in data
        }
        root = ElementTree.Element("div", {"class": "mf-form mf-details"})
        for child in self.children:
            child.append(self, defaultdict(str), root)
        for parent in list(root.iter()):
            for child in list(parent):
                if (
                    child.get("class") in self.groups
                    and child.find(".//mf-value") is None
                ):
                    parent.remove(child)
        if self.data:
            rest = ElementTree.SubElement(root, "div", {"class": "mf-rest"})
            for name in list(self.data):
                self.append_field(rest, None, layout_node=Span(name))
        return _render_html(root, context)


def _layout_nodes(layout, kind):
    for node in getattr(layout, "children", ()):
        if isinstance(node, kind):
            yield node
        yield from _layout_nodes(node, kind)


def _exclude_value_fields(form, layout):
    """A custom form might include a read-only field in Meta.fields."""
    for node in _layout_nodes(layout, Value):
        if isinstance(node.source, str):
            form.fields.pop(node.source, None)


def _is_visible(node, form):
    """Skip hidden fields and groups containing only hidden fields."""
    if isinstance(node, Value) and isinstance(form, forms.BaseForm):
        obj = getattr(form, "instance", None)
        return obj is not None and not obj._state.adding
    if isinstance(node, Span) and node.field_name in getattr(form, "fields", {}):
        return not _is_hidden(form[node.field_name])
    if isinstance(node, (Column, Row)) and node.children:
        return any(_is_visible(child, form) for child in node.children)
    return True


def _convert_to_children(elements: List[Union[LayoutNode, str]]):
    """
    Convert a list of elements into a list of `LayoutNode` instances.

    This function takes a list of elements that can either be `LayoutNode` instances or strings.
    It converts all string elements into `Span` instances (a subclass of `LayoutNode`),
    ensuring that the result is a list of `LayoutNode` instances only.

    Args:
        elements (List[Union[LayoutNode, str]]): A list of elements to be converted.
                                                 Each element can be a `LayoutNode` or a string.

    Returns:
        List[LayoutNode]: A list where all original `LayoutNode` instances are preserved,
                          and all string elements are converted to `Span` instances.

    Raises:
        ValueError: If an element in the list is neither a `LayoutNode` instance nor a string.

    Examples:
        >>> _convert_to_children([LayoutNode(), "header", LayoutNode()])
        [<LayoutNode instance>, <Span instance>, <LayoutNode instance>]
    """
    result = []
    for element in elements:
        if isinstance(element, LayoutNode):
            result.append(element)
        elif isinstance(element, str):
            result.append(Span(element))
        else:
            raise ValueError(f"Unknown element {element} type {type(element)}")
    return result


def _children_sizes(spans, grid_size=12, grid_name="desktop", keep_in_row=True):
    """
    Calculate the sizes of children elements in a grid layout.

    This function determines the width of each child element in a grid layout,
    based on predefined span values and the total available grid size. It
    ensures that elements marked as `AUTO` are distributed evenly within the
    remaining grid space.

    Returns:
        list: A list of integers representing the calculated sizes for each
        child element.

    Raises:
        ValueError: If the spans cannot be evenly distributed within the grid
        size.

    Notes:
        - If all child elements are set to `AUTO` and `keep_in_row` is `False`,
          each child will take up the entire row.
        - Without `AUTO` elements the sizes stay as they are. What doesn't fit
          goes to the next row.
        - If the remaining space cannot be evenly distributed among `AUTO`
          elements, a ValueError is raised.

    """
    bound = sum(span for span in spans if span != AUTO)
    auto_count = sum(1 for span in spans if span == AUTO)

    if bound == 0 and not keep_in_row:
        # If children AUTO-sized - put every child on the own row
        return [grid_size for _ in spans]
    elif auto_count == 0:
        return list(spans)
    else:
        rest = grid_size - bound
        if rest <= 0 or rest % auto_count != 0:
            raise ValueError(
                f"Can't equally spread {spans} over {grid_size} columns on a {grid_name} grid"
            )
        return [rest // auto_count if child == AUTO else child for child in spans]


WIDGET_RENDERERS = {
    forms.CheckboxInput: CheckboxRenderer,
    forms.CheckboxSelectMultiple: CheckboxSelectMultipleRenderer,
    forms.DateInput: DateInputRenderer,
    forms.DateTimeInput: DateTimeInputRenderer,
    forms.FileInput: FileInputRenderer,
    forms.HiddenInput: HiddenInputRenderer,
    forms.MultipleHiddenInput: MultipleHiddenInputRenderer,
    forms.PasswordInput: PasswordInputRenderer,
    forms.RadioSelect: RadioSelectRenderer,
    forms.Select: SelectRenderer,
    forms.SelectDateWidget: SelectDateRenderer,
    forms.SelectMultiple: SelectMultipleRenderer,
    forms.Textarea: TextareaRenderer,
    forms.TimeInput: TimeInputRenderer,
    forms.NumberInput: NumberInputRenderer,
    forms.MultiWidget: MultiValueRender,
    forms.SplitDateTimeWidget: SplitDateTimeRenderer,
    filter_widgets.RangeWidget: FilterRangeRenderer,
    filter_widgets.LookupChoiceWidget: FilterLookupRenderer,
    filter_widgets.LinkWidget: FilterLinksRenderer,
    widgets.JSONEditorWiget: JSONFieldRenderer,
    widgets.FormWidget: FormWidgetRenderer,
    widgets.FormSetWidget: FormSetWidgetRenderer,
    widgets.InlineCalendar: InlineCalendarRenderer,
    widgets.AjaxModelSelect: AjaxModelSelectRenderer,
    widgets.AjaxMultipleModelSelect: AjaxMultipleModelSelectRenderer,
    widgets.DependentModelSelect: DependentSelectRenderer,
    widgets.RichTextWidget: RichTextRenderer,
    widgets.SlugInput: SlugInputRenderer,
    widgets.TotalCounterWidget: TotalCounterRenderer,
}


try:
    from djmoney.forms import MoneyWidget

    class MoneyWidgetRenderer(MultiValueRender):
        spans = [AUTO, 3]
        labels = [None, gettext_lazy("Currency")]

    WIDGET_RENDERERS[MoneyWidget] = MoneyWidgetRenderer
except ImportError:
    pass
