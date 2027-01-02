"""Check the declared options of model views mounted in the URLconf."""

from inspect import getattr_static

from django import forms
from django.conf import settings
from django.core.checks import Error, Tags, register
from django.core.exceptions import FieldDoesNotExist, FieldError, ImproperlyConfigured
from django.db import models
from django.db.models.sql import Query
from django.forms.models import _get_foreign_key
from django.urls import URLPattern, URLResolver, get_resolver

from .forms import (
    AjaxModelSelect,
    DependentModelSelect,
    FormSet,
    FormSetField,
    InlineFormSetField,
    Layout,
    ModelForm,
    SlugInput,
    Span,
    TabularFormSet,
    Value,
)
from .forms.renderers import _layout_nodes
from .urls import BaseModelViewset
from .utils import DEFAULT, _object_fields
from .views import (
    Column,
    CreateModelView,
    DetailModelView,
    ListModelView,
    UpdateModelView,
)
from .views.columns import column_declarations, column_flags
from .views.list import _column_source, _model_column
from .views.list_edit import editable_column
from .views.list_group import group_field

_HINTS = {
    "material.E001": "Use a model field or an attribute of the model, view or viewset.",
    "material.E002": "Include the linked column in list_columns or remove the link.",
    "material.E003": "Check the field path, related names and lookup on the model.",
    "material.E004": "Choose an editable field on the form.",
    "material.E005": "Declare the field once, either editable or as Value().",
    "material.E006": "Choose a field on the same form.",
    "material.E007": "Use a formset field for this layout node.",
    "material.E008": "Choose an editable model field from list_columns, excluding keys, parent fields and object links.",
}


def _views(resolver):
    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLResolver):
            yield from _views(pattern)
        elif isinstance(pattern, URLPattern):
            callback = pattern.callback
            options = getattr_static(callback, "view_initkwargs", None)
            if isinstance(options, dict) and isinstance(
                options.get("viewset"), BaseModelViewset
            ):
                yield callback.view_class, options


@register(Tags.urls)
def check_viewsets(app_configs, **kwargs):
    """Use the options already passed to as_view(), without constructing a view."""
    if not getattr(settings, "ROOT_URLCONF", None):
        return []
    errors = {}
    for view, options in _views(get_resolver()):
        model = options.get("model")
        if not isinstance(model, type) or not issubclass(model, models.Model):
            continue
        if app_configs is not None and model._meta.app_config not in app_configs:
            continue
        check = _ViewChecks(view, options)
        if issubclass(view, ListModelView):
            check.list_options()
        elif issubclass(view, DetailModelView):
            check.detail_options()
        elif issubclass(view, CreateModelView):
            check.form_options("create", CreateModelView)
        elif issubclass(view, UpdateModelView):
            check.form_options("update", UpdateModelView)
        # The list and index can use the same view. A form can also serve both
        # create and update, and the same URLconf may be included more than once.
        for error in check.errors:
            errors[error.obj, error.id, error.msg] = error
    return list(errors.values())


def _field(model, name):
    try:
        return model._meta.get_field(name)
    except FieldDoesNotExist:
        return None


def _valid_path(query, path, *, lookups=False):
    """Follow Django joins, including reverse relations, without running a query."""
    try:
        _, field, _, rest = query.names_to_path(path.split("__"), query.model._meta)
    except FieldError:
        return False
    if not rest:
        return True
    # The result type of a custom transform may depend on its arguments.
    return field.get_transform(rest[0]) is not None or (
        lookups and len(rest) == 1 and field.get_lookup(rest[0]) is not None
    )


class _ViewChecks:
    def __init__(self, view, options):
        self.view = view
        self.options = options
        self.viewset = options["viewset"]
        self.model = options["model"]
        self.errors = []

    def option(self, name):
        return self.options.get(name, getattr_static(self.view, name, None))

    def error(self, code, setting, value, hint=None):
        cls = type(self.viewset)
        obj = f"{cls.__module__}.{cls.__qualname__} ({self.model._meta.label})"
        msg = f"{setting} refers to {value!r}."
        self.errors.append(Error(msg, hint=hint or _HINTS[code], obj=obj, id=code))

    def detail_options(self):
        fields = self.option("fields")
        if fields is None or hasattr(fields, "__get__"):
            return
        try:
            _object_fields(self.model._meta, fields)
        except ImproperlyConfigured as exc:
            self.error("material.E009", "detail_fields", fields, str(exc))

    def list_options(self):
        if self.view.get_columns is ListModelView.get_columns:
            columns = self.option("columns")
            if columns is None:
                columns = ("__str__",)
            if isinstance(columns, (list, tuple)):
                self.columns(columns)

        group_by = self.option("group_by")
        if isinstance(group_by, str) and group_by:
            try:
                group_field(self.model, group_by)
            except ImproperlyConfigured as exc:
                self.error("material.E003", "list_group_by", group_by, str(exc))

        hierarchy = getattr_static(self.viewset, "list_date_hierarchy", None)
        if (
            isinstance(hierarchy, str)
            and hierarchy
            and not isinstance(_field(self.model, hierarchy), models.DateField)
        ):
            self.error(
                "material.E003",
                "list_date_hierarchy",
                hierarchy,
                "Choose a DateField or DateTimeField on the model.",
            )

        if (
            self.option("filterset_class") is None
            and self.view.get_filterset_class is ListModelView.get_filterset_class
        ):
            self.paths("list_filter_fields", self.option("filter_fields"))
        if (
            self.option("get_search_results") is None
            and getattr_static(self.viewset, "get_search_results", None) is None
        ):
            self.paths("list_search_fields", self.option("search_fields"))
        if self.view.get_ordering is ListModelView.get_ordering:
            self.paths("list_ordering_fields", self.option("ordering"))

    def paths(self, setting, fields):
        if isinstance(fields, str):
            if setting == "list_filter_fields" and fields == "__all__":
                return
            fields = (fields,)
        if not isinstance(fields, (tuple, list, dict)):
            return
        queryset = self.option("queryset")
        query = (
            queryset.query
            if isinstance(queryset, models.QuerySet)
            else Query(self.model)
        )
        dynamic = (
            getattr_static(self.viewset, "get_queryset", None) is not None
            or self.view.get_queryset is not ListModelView.get_queryset
        )
        search = setting == "list_search_fields"
        for name in fields:
            if not isinstance(name, str):
                continue
            path = name
            if search and name.startswith(("^", "=", "@")):
                path = name[1:]
            if setting == "list_ordering_fields":
                if name == "?":
                    continue
                path = name.removeprefix("-")
            # get_queryset(request) may add annotations unknown to the model.
            if (
                dynamic
                and setting != "list_filter_fields"
                and _field(self.model, path.split("__", 1)[0]) is None
            ):
                continue
            if not _valid_path(query, path, lookups=search):
                self.error("material.E003", setting, name)

    def columns(self, columns):
        try:
            columns = column_declarations(columns)
        except ImproperlyConfigured as exc:
            self.error("material.E001", "list_columns", columns, str(exc))
            return
        for name, item in columns.items():
            if isinstance(item, Column):
                try:
                    _column_source(item, self.model, self.view, self.viewset)
                except ImproperlyConfigured as exc:
                    self.error("material.E001", "list_columns", name, str(exc))
        if self.view.get_column_def is ListModelView.get_column_def:
            sources = (self.view, self.viewset, self.model)
            for name in columns:
                if isinstance(columns[name], Column) or name in self.options:
                    continue
                if any(
                    getattr_static(s, name, DEFAULT) is not DEFAULT for s in sources
                ):
                    continue
                try:
                    _model_column(self.model, name)
                except FieldDoesNotExist:
                    hint = None
                    if "__" in name:
                        hint = "Follow foreign keys or one-to-one relations to a field. Use a method for a collection."
                    self.error("material.E001", "list_columns", name, hint)
        links = self.option("object_link_columns")
        if (
            isinstance(links, (list, tuple))
            and self.view.get_object_link_columns
            is ListModelView.get_object_link_columns
        ):
            for name in links:
                if isinstance(name, str) and name not in columns:
                    self.error("material.E002", "list_object_link_columns", name)
        editable = self.option("editable")
        if self.view.get_formset_class is ListModelView.get_formset_class:
            if editable and not isinstance(editable, (list, tuple)):
                self.error(
                    "material.E008",
                    "list_editable",
                    editable,
                    "Use a list or tuple of field names.",
                )
                return
            # A property can choose object links per request. The formset
            # checks the effective links again on the actual list view.
            if links is not None and not isinstance(links, (list, tuple, str)):
                links = ()
            links = column_flags(columns, links, "link")
            for name in column_flags(columns, editable, "editable"):
                if not editable_column(
                    self.model, name, columns, links, self.viewset.parent_field
                ):
                    self.error("material.E008", "list_editable", name)

    def form_options(self, action, base):
        if (
            self.view.get_form_class is not base.get_form_class
            or self.view.get_form is not base.get_form
        ):
            return
        form = self.option("form_class")
        layout = self.option("layout")

        def setting(name):
            specific = f"{action}_form_{name}"
            if getattr_static(self.viewset, specific, DEFAULT) is not DEFAULT:
                return specific
            return f"form_{name}"

        if form is None:
            hooks = (f"get_{action}_form_class", "get_form_class")
            if any(
                getattr_static(self.viewset, hook, None) is not None for hook in hooks
            ):
                return
            fields = {
                f.name: f
                for f in self.model._meta.get_fields()
                if f.editable and not f.auto_created
            }
            selected = self.option("fields")
            if isinstance(selected, (tuple, list)):
                for name in selected:
                    if name not in fields:
                        self.error(
                            "material.E004", f"{action}_view_kwargs.fields", name
                        )
                fields = {k: v for k, v in fields.items() if k in selected}
            names = set(fields)
            if isinstance(layout, Layout):
                names = self.layout(setting("layout"), layout, names)
            widgets = self.option("form_widgets")
            if isinstance(widgets, dict):
                for name, widget in widgets.items():
                    if name not in fields:
                        self.error("material.E006", setting("widgets"), name)
                    elif name in names:
                        self.widget(
                            f"{setting('widgets')}.{name}", fields[name], widget, names
                        )
            return

        if not isinstance(form, type) or not issubclass(form, forms.BaseForm):
            return
        composites = getattr_static(form, "base_composite_fields", {})
        for name, field in composites.items():
            if isinstance(field, FormSetField):
                self.formset(form.__name__, name, field)

        # A constructor can add, replace or remove fields for the current request.
        if form.__init__ not in (
            ModelForm.__init__,
            forms.ModelForm.__init__,
            forms.Form.__init__,
        ):
            return
        names = set(form.base_fields) | set(composites)
        own_layout = getattr_static(form, "layout", None)
        if own_layout is not None:
            layout = own_layout
        if isinstance(layout, Layout):
            source = (
                f"{form.__name__}.layout"
                if own_layout is not None
                else setting("layout")
            )
            names = self.layout(source, layout, names, composites)
        for name, field in form.base_fields.items():
            if name in names:
                self.widget(f"{form.__name__}.{name}", field, field.widget, names)

    def layout(self, source, layout, names, composites=None):
        """Check the layout and return the fields available to its widgets."""
        values = {
            v.source for v in _layout_nodes(layout, Value) if isinstance(v.source, str)
        }
        for name in values:
            if _field(self.model, name) is None:
                self.error(
                    "material.E004",
                    source,
                    name,
                    "Use a model field or pass a callable to Value().",
                )
        seen = set()
        for span in _layout_nodes(layout, Span):
            name = span.field_name
            if name in values or name in seen:
                self.error("material.E005", source, name)
            elif isinstance(span, (FormSet, TabularFormSet)):
                if not isinstance((composites or {}).get(name), FormSetField):
                    self.error("material.E007", source, name)
            elif name not in names:
                self.error("material.E004", source, name)
            seen.add(name)
        # A generated ModelForm takes its fields from the layout. An explicit
        # form can have additional fields, including hidden inputs.
        return (names & seen if composites is None else names) - values

    def formset(self, source, name, field):
        factory = type(field).get_formset_class
        if factory not in (
            FormSetField.get_formset_class,
            InlineFormSetField.get_formset_class,
        ):
            return
        cls = field.formset_class
        if cls is not None or factory is FormSetField.get_formset_class:
            if (
                not callable(cls)
                or isinstance(cls, type)
                and not issubclass(cls, forms.BaseFormSet)
            ):
                self.error(
                    "material.E007",
                    source,
                    name,
                    "Pass a formset class to formset_class.",
                )
            return
        if type(field) is not InlineFormSetField:
            return
        parent = self.model if field.parent_model is None else field.parent_model
        for model in (parent, field.model):
            if not isinstance(model, type) or not issubclass(model, models.Model):
                self.error(
                    "material.E007",
                    source,
                    name,
                    "Use model classes for parent_model and model.",
                )
                return
        try:
            _get_foreign_key(
                parent, field.model, field.formset_factory_kwargs.get("fk_name")
            )
        except ValueError as exc:
            self.error("material.E007", source, name, str(exc))

    def widget(self, source, field, widget, names):
        if isinstance(widget, SlugInput):
            for name in widget.sources:
                if name not in names:
                    self.error("material.E006", f"{source}.sources", name)
        if isinstance(widget, DependentModelSelect) and widget.depends_on not in names:
            self.error("material.E006", f"{source}.depends_on", widget.depends_on)
        if isinstance(widget, AjaxModelSelect) and isinstance(
            widget.lookups, (list, tuple)
        ):
            if isinstance(field, forms.ModelChoiceField):
                if field.queryset is None:
                    return
                query = field.queryset.query
            elif isinstance(field, models.Field) and field.related_model is not None:
                query = Query(field.related_model)
            else:
                self.error(
                    "material.E006",
                    source,
                    "AjaxModelSelect",
                    "Choose a model choice field.",
                )
                return
            for lookup in widget.lookups:
                if isinstance(lookup, str) and not _valid_path(
                    query, lookup, lookups=True
                ):
                    self.error(
                        "material.E006",
                        f"{source}.lookups",
                        lookup,
                        f"Check the lookup on {query.model._meta.label}.",
                    )
