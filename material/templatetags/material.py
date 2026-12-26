# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

import re
from functools import lru_cache

from django import forms, template
from django.core.validators import EMPTY_VALUES
from django.db.models import EmailField, Model, QuerySet, URLField
from django.db.models.fields.files import FieldFile
from django.template.base import render_value_in_context
from django.template.defaultfilters import urlize
from django.urls import NoReverseMatch, URLResolver, get_resolver
from django.utils.encoding import force_str
from django.utils.html import conditional_escape, format_html, format_html_join

from material.contrib import auth
from material.forms import FormLayout
from material.forms.renderers import ValueLayout
from material.urls import Site, Viewset, current_viewset_reverse
from material.utils import camel_case_to_title
from material.views.list import orderby_prefix

register = template.Library()

KWARG_RE = re.compile(r"(?:(\w+)=)?(.+)")


def _parse_var_and_args(tagname, parser, bits):
    variable_name, args, kwargs = None, [], {}
    if len(bits) >= 2 and bits[-2] == "as":
        variable_name = bits[-1]
        bits = bits[:-2]

    if len(bits):
        for bit in bits:
            match = KWARG_RE.match(bit)
            if not match:
                raise template.TemplateSyntaxError(
                    "Malformed arguments for {} tag".format(tagname)
                )
            name, value = match.groups()
            if name:
                kwargs[name] = parser.compile_filter(value)
            else:
                args.append(parser.compile_filter(value))

    return variable_name, args, kwargs


def _resolve_args(context, args, kwargs):
    args = [arg.resolve(context) for arg in args]
    kwargs = {
        force_str(key, "ascii"): value.resolve(context) for key, value in kwargs.items()
    }
    return args, kwargs


class BaseViewsetURLNode(template.Node):
    """
    Base class for reversing a url to a view within a viewset
    """

    def __init__(self, parser, token):
        bits = token.split_contents()
        if len(bits) < 2:
            raise template.TemplateSyntaxError(
                "get_url takes at least two arguments, an "
                "viewset and the name of a url."
            )

        self.viewset = parser.compile_filter(bits[1])
        self.view_name = parser.compile_filter(bits[2])
        self.variable_name, self.args, self.kwargs = _parse_var_and_args(
            "get_url", parser, bits[3:]
        )

    def render(self, context):
        args, kwargs = _resolve_args(context, self.args, self.kwargs)

        viewset = self.viewset.resolve(context)
        view_name = self.view_name.resolve(context)

        if not isinstance(viewset, Viewset):
            raise template.TemplateSyntaxError(
                f"reverse '{view_name}' first argument must be a viewset instance, got '{viewset}'"
            )

        try:
            current_app = context.request.current_app
        except AttributeError:
            try:
                current_app = context.request.resolver_match.namespace
            except AttributeError:
                current_app = None

        url = ""
        try:
            url = self._reverse_url(
                viewset, view_name, args, kwargs, current_app, context
            )
        except NoReverseMatch:
            if self.variable_name is None:
                raise

        if self.variable_name:
            context[self.variable_name] = url
            return ""
        else:
            if context.autoescape:
                url = conditional_escape(url)
            return url


@register.tag("reverse")
class ViewsetURLNode(BaseViewsetURLNode):
    """
    Reverse a url to a view within viewset

    Example::
        {% reverse viewset viewname args kwargs %}
    """

    def _reverse_url(self, viewset, view_name, args, kwargs, current_app, context):
        return viewset.reverse(
            view_name, args=args, kwargs=kwargs, current_app=current_app
        )


@register.tag("current_viewset_reverse")
class CurrentViewsetURLNode(BaseViewsetURLNode):
    """
    Reverse a url to a view within viewset

    Example::
        {% current_viewset_reverse viewset viewname args kwargs %}
    """

    def _reverse_url(self, viewset, view_name, args, kwargs, current_app, context):
        return current_viewset_reverse(
            context.request, viewset, view_name, args=args, kwargs=kwargs
        )


@register.tag("render")
class FormNode(template.Node):
    """
    Render a django form with the Material fields.

    Example:

        {% render form [layout] %}
    """

    default_layout = FormLayout()

    def __init__(self, parser, token):
        bits = token.split_contents()

        layout_expr = None
        if len(bits) == 2:
            tag, form_expr = bits
        elif len(bits) == 3:
            tag, form_expr, layout_expr = bits
        else:
            raise template.TemplateSyntaxError(
                "Invalid syntax in material tag, expects only form and optional layout arguments."
            )

        self.form_expr = parser.compile_filter(form_expr)
        self.layout_expr = parser.compile_filter(layout_expr) if layout_expr else None

    def render(self, context):
        form = self.form_expr.resolve(context)
        if not isinstance(form, forms.BaseForm):
            raise template.TemplateSyntaxError(
                "material tag first argument must be a form"
            )

        layout = None
        if self.layout_expr:
            layout = self.layout_expr.resolve(context)
        if layout and not isinstance(layout, FormLayout):
            raise template.TemplateSyntaxError(
                "material tag second argument must be a layout"
            )

        return layout.render(form) if layout else self.default_layout.render(form)


def _link(url, text):
    return format_html('<a href="{}">{}</a>', url, text) if url else text


def _object_link(context, obj):
    """A link, if the site has a page for the object and the user may see it."""
    try:
        site = context["request"].resolver_match.site
        return _link(site.get_absolute_url(context["request"], obj), obj)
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


@register.simple_tag(takes_context=True)
def object_data(context, data, layout=None):
    """
    The data of an object. With the layout of a form it looks like the form.

    Example::
        {% object_data view.get_object_data view.layout %}
    """
    return ValueLayout(layout).render(
        (getattr(field, "name", label), (label, _display(context, field, value)))
        for field, label, value in data
    )


@lru_cache
def _first_site(resolver):
    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLResolver):
            site = getattr(pattern, "extra", {}).get("site") or _first_site(pattern)
            if site:
                return site


@register.simple_tag(takes_context=True)
def site_branding(context):
    """
    The site with the title, the logo and the colours for the page.

    A page outside of the sites, such as the login page, looks like the first one.

    Example::
        {% site_branding as branding %}
    """
    request = context.get("request")
    site = getattr(getattr(request, "resolver_match", None), "site", None)
    if not site:
        site = _first_site(get_resolver(getattr(request, "urlconf", None)))
    return site and site.get_branding(request)


@register.tag("get_absolute_url")
class AbsoluteURLNode(template.Node):
    """
    Call viewset.get_absolute_url for an object from site

    Example::
        {% get_absolute_url site view.object %}
    """

    def __init__(self, parser, token):
        bits = token.split_contents()
        if len(bits) < 3:
            raise template.TemplateSyntaxError(
                "viewset_url takes at least two arguments, a " "site and an object."
            )

        self.site = parser.compile_filter(bits[1])
        self.object = parser.compile_filter(bits[2])

        self.variable_name = None
        if len(bits) >= 2 and bits[-2] == "as":
            self.variable_name = bits[-1]

    def render(self, context):
        site = self.site.resolve(context)
        if not isinstance(site, Site):
            raise template.TemplateSyntaxError(
                "get_absolute_url first argument must be a site instance"
            )

        obj = self.object.resolve(context)
        if not isinstance(obj, Model):
            raise template.TemplateSyntaxError(
                "get_absolute_url third argument must be a model instance"
            )

        url = ""
        try:
            url = site.get_absolute_url(context.request, obj)
        except NoReverseMatch:
            if self.variable_name is None:
                raise

        if self.variable_name:
            context[self.variable_name] = url
            return ""
        else:
            if context.autoescape:
                url = conditional_escape(url)
            return url


@register.filter
def verbose_name(obj):
    """Return model verbose name."""
    return obj._meta.verbose_name


@register.filter
def verbose_name_plural(obj):
    """Return model verbose name in plural mode."""
    return obj._meta.verbose_name_plural


@register.filter
def has_perm(app, user):
    """
    Check a user access rights for an application

    Example:

        {% if request.resolver_match.app|has_perm:request %}
            {% include app.menu_template_name app=request.resolver_match.app only %}
        {% endif %}
    """
    return app.has_view_permission(user)


@register.filter
def user_avatar_url(user):
    """Lookup for the user avatar."""
    return auth.get_user_avatar_url(user)


def _order_term(column_def, order):
    """What the ordering parameter says about the column to get the order."""
    declared = "desc" if orderby_prefix(column_def.orderby()) else "asc"
    return column_def.attr_name if order == declared else f"-{column_def.attr_name}"


@register.filter
def list_column_order(column_def, list_view):
    """Sort order for the column from the list view."""
    if hasattr(list_view, "columns_order"):
        position, order = None, list_view.columns_order.get(column_def)
        if order:
            position = list(list_view.columns_order.keys()).index(column_def) + 1
            term = _order_term(column_def, order)
            return {"position": position, "sort": order, "term": term}
    return None


def _list_url(list_view, param, value):
    """Address of the first page of the same list with the parameter changed."""
    query = list_view.request.GET.copy()
    query.pop(list_view.page_kwarg, None)
    query.pop(param, None)
    return f"?{query.urlencode()}{'&' if query else ''}{param}={value}"


@register.filter
def list_order_url(column_def, list_view):
    """Address of the list sorted by the column, or in the reverse order."""
    order = list_view.columns_order.get(column_def)
    if order is None:
        term = column_def.attr_name
    else:
        term = _order_term(column_def, "desc" if order == "asc" else "asc")
    return _list_url(list_view, list_view.ordering_kwarg, term)


@register.filter
def list_page_url(list_view):
    """Address of any page of the list, `{page}` stands for the number."""
    return _list_url(list_view, list_view.page_kwarg, "{page}")


@register.filter
def list_page_data(page, list_view):
    """Formatted page data for a table.

    Returned data is a list of list of cell values zipped with column definitions.
    [[(column, value), (column, value), ...], ...]
    """
    return list_view.get_page_data(page)


@register.filter
def list_order(request_kwargs, list_view):
    return request_kwargs.get(list_view.ordering_kwarg, "")


@register.filter(name="class_title")
def class_title(obj):
    # If title attribute exists, return it
    if hasattr(obj, "title"):
        return obj.title

    # Otherwise, process class name
    class_name = obj.__class__.__name__

    # Remove "Form" and "Wizard" substrings
    cleaned_name = (
        class_name.replace("Form", "").replace("Wizard", "").replace("View", "")
    )

    if cleaned_name:
        return camel_case_to_title(cleaned_name)
    else:
        return camel_case_to_title(class_name)
