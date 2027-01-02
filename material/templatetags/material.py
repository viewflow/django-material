# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

import re
from functools import lru_cache

from django import forms, template
from django.core.exceptions import PermissionDenied
from django.db.models import Model
from django.http import Http404
from django.urls import NoReverseMatch, URLResolver, get_resolver
from django.utils.encoding import force_str
from django.utils.html import conditional_escape, format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _

from material.contrib import auth
from material.forms import FormLayout
from material.forms.renderers import ValueLayout
from material.urls import Site, Viewset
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


@register.tag("reverse")
class ViewsetURLNode(template.Node):
    """Reverse a named route on the mounted viewset.

    {% reverse viewset 'change' pk=obj.pk %} takes missing parent parameters
    from the current URL. Use {% reverse viewset 'detail' pk=obj.pk as link %}
    for an optional route. An unresolved route leaves link empty.
    """

    def __init__(self, parser, token):
        bits = token.split_contents()
        if len(bits) < 3:
            raise template.TemplateSyntaxError(
                "reverse requires a viewset and a URL name."
            )

        self.viewset = parser.compile_filter(bits[1])
        self.view_name = parser.compile_filter(bits[2])
        self.variable_name, self.args, self.kwargs = _parse_var_and_args(
            "reverse", parser, bits[3:]
        )

    def render(self, context):
        args, kwargs = _resolve_args(context, self.args, self.kwargs)

        viewset = self.viewset.resolve(context)
        view_name = self.view_name.resolve(context)

        if not isinstance(viewset, Viewset):
            raise template.TemplateSyntaxError(
                f"reverse '{view_name}' first argument must be a viewset instance, got '{viewset}'"
            )

        request = getattr(context, "request", None)
        match = getattr(request, "resolver_match", None)
        current_app = getattr(request, "current_app", None)
        if current_app is None and match is not None:
            current_app = match.namespace

        url = ""
        try:
            if args:
                prefix = viewset.get_route_kwargs(match)
                args = [*prefix.values(), *args]
            else:
                kwargs = viewset.get_route_kwargs(match, **kwargs)
            url = viewset.reverse(
                view_name,
                args=args or None,
                kwargs=kwargs or None,
                current_app=current_app,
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


@register.simple_tag(takes_context=True)
def render(context, form, layout=None):
    """Render a form or one bound field in custom markup.

        {% render form %}
        {% render form layout %}
        <td>{% render form.email %}</td>

    Outside the Material base template, include
    {% include "material/includes/forms.html" %} once in <head>.

    When placing fields individually, include hidden fields and
    form.non_field_errors once in the surrounding template.
    """

    if isinstance(form, forms.BoundField):
        if layout is not None:
            raise template.TemplateSyntaxError(
                "render accepts a layout only for a whole form."
            )
        return FormLayout().render_field(form, context=context)
    if not isinstance(form, forms.BaseForm):
        raise template.TemplateSyntaxError("render expects a form or a bound field.")
    if layout and not isinstance(layout, FormLayout):
        raise template.TemplateSyntaxError(
            "render expects a layout as its second argument."
        )
    return (layout or FormLayout()).render(form, context=context)


@register.simple_tag(takes_context=True)
def object_data(context, data, layout=None):
    """
    The data of an object. With the layout of a form it looks like the form.

    Example::
        {% object_data view.get_object_data view.layout %}
    """
    return ValueLayout(layout).render(data, context=context)


@register.inclusion_tag("material/includes/object_detail_card.html", takes_context=True)
def object_card(context, obj, *fields, actions=False):
    """Show a saved record using its detail view, optionally limited to named values.

    {% object_card city.country "code" "continent" actions=True %}
    """
    request = context.get("request")
    match = getattr(request, "resolver_match", None)
    site = getattr(match, "site", None)
    if (
        not site
        or not request.user.is_authenticated
        or not isinstance(obj, Model)
        or obj._state.adding
    ):
        return {}

    viewset = getattr(match, "viewset", None)
    if getattr(viewset, "model", None) is not type(obj):
        viewset = site._viewset_models.get(type(obj))
    if not hasattr(viewset, "detail_view_class"):
        return {}

    parent = viewset.parent
    while parent:
        if not parent.has_view_permission(request.user):
            return {}
        parent = parent.parent

    # Read the saved version through the detail view's queryset and permissions.
    # The surrounding form may already have changed its instance during validation.
    view = viewset.detail_view_class(**viewset.get_detail_view_kwargs())
    view.setup(request, **viewset.get_route_kwargs(match, pk=obj.pk))
    try:
        view.object = view.get_object()
        url = viewset.get_object_url(request, view.object)
    except (Http404, PermissionDenied, NoReverseMatch):
        return {}
    data = view.get_object_data()
    if fields:
        data = (item for item in data if getattr(item[0], "name", item[1]) in fields)
    return {
        "request": request,
        "view": view,
        "url": url,
        "data": data,
        "layout": view.layout,
        "icon": getattr(viewset, "icon", None),
        "actions": actions,
    }


def _local_path(url):
    if (
        url
        and url.startswith("/")
        and url_has_allowed_host_and_scheme(url, allowed_hosts=set())
    ):
        return url


@register.inclusion_tag("material/includes/task_status.html")
def task_status(
    state, status_url=None, *, progress=None, result_url=None, message=None
):
    """Show a background task without importing Celery or reading its result.

    In reports/detail.html, use the same partial for the page and for polling::

        {% load material %}
        {% partialdef status inline %}
          {% task_status state status_url progress=percent result_url=download %}
        {% endpartialdef %}

    Pass Django's TaskResult.status or Celery's AsyncResult.state as state.
    Supply local paths and a percentage from 0 to 100, or None when unknown.
    Check access on every request, including the download. Map custom worker
    states in the application. Never use an exception or traceback as the message.
    For example, the status view for a Celery task could be::

        from celery.result import AsyncResult
        from django.views.decorators.cache import never_cache

        @never_cache
        def report_status(request, pk):
            if not request.user.is_authenticated:
                raise PermissionDenied
            report = get_object_or_404(Report, pk=pk, owner=request.user)
            job = AsyncResult(report.task_id)
            state = job.state
            info = job.info if state == "PROGRESS" else None
            return render(request, "reports/detail.html#status", {
                "state": state,
                "status_url": request.path,
                "percent": info.get("percent") if isinstance(info, dict) else None,
                "download": reverse("report-download", args=[pk]),
            })
    """
    state = force_str(state).upper()
    if state in ("PENDING", "RECEIVED", "READY"):
        label = _("Waiting…")
    elif state in ("STARTED", "PROGRESS", "RUNNING"):
        label = _("In progress…")
    elif state == "RETRY":
        label = _("Retrying…")
    elif state in ("SUCCESS", "SUCCESSFUL"):
        return {
            "message": message or _("Task completed."),
            "result_url": _local_path(result_url),
        }
    elif state in ("FAILURE", "FAILED"):
        return {"message": message or _("Task failed.")}
    elif state in ("REVOKED", "CANCELLED"):
        return {"message": message or _("Task cancelled.")}
    else:
        return {"message": _("Task status unavailable.")}

    if not _local_path(status_url):
        return {"message": _("Task status unavailable.")}
    try:
        percent = float(progress)
    except (ValueError, TypeError, OverflowError):
        percent = None
    return {
        "message": message or label,
        "status_url": status_url.partition("#")[0],
        "progress": (
            round(percent, 1) if percent is not None and 0 <= percent <= 100 else None
        ),
    }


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
    """Find an object's page in the Material site for the current user.

    Use {% get_absolute_url site obj as link %} and test link before rendering
    an anchor. The link is empty if the model has no route or access is denied.
    """

    def __init__(self, parser, token):
        bits = token.split_contents()
        if len(bits) < 3:
            raise template.TemplateSyntaxError(
                "get_absolute_url requires a site and an object."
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
                "get_absolute_url second argument must be a model instance"
            )

        url = ""
        try:
            url = site.get_absolute_url(context.request, obj) or ""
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


@register.simple_tag(takes_context=True)
def menu_badge(context, item):
    """Render the count inside a visible navigation item for this request."""
    count = getattr(item, "menu_count", None)
    if callable(count):
        count = count(context["request"])
    if count is None:
        return ""
    # Material badges have room for four characters. Keep the full accessible name.
    if count > 999:
        return format_html(
            '<material-badge slot="badge" value="999+" aria-label="{}"></material-badge>',
            count,
        )
    return format_html(
        '<material-badge slot="badge" value="{}"></material-badge>', count
    )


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
    ordering_kwarg = getattr(list_view, "ordering_kwarg", None)
    if ordering_kwarg in query:
        order = list_order(query, list_view)
        if order:
            query[ordering_kwarg] = order
        else:
            query.pop(ordering_kwarg)
    if value is None:
        return f"?{query.urlencode()}"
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
def list_page_url(list_view, page="{page}"):
    """Address of a list page or a template for numbered pagination."""
    return _list_url(list_view, list_view.page_kwarg, page)


@register.filter
def list_date_url(list_view, period=None):
    """Change or clear the period, dropping the old page number."""
    return _list_url(list_view, "_date", period)


@register.filter
def list_page_data(page, list_view):
    """Formatted page data for a table.

    Returned data is a list of list of cell values zipped with column definitions.
    [[(column, value), (column, value), ...], ...]
    """
    return list_view.get_page_data(page)


@register.simple_tag
def list_table_rows(view, page, objects):
    """Keep list_page_data's object/cells pairs available to custom templates."""
    if getattr(view, "group_by", None):
        yield from view.get_grouped_rows(page, view.get_page_data(objects))
    else:
        for obj, cells in view.get_page_data(page or objects):
            yield None, obj, cells


@register.filter
def list_order(request_kwargs, list_view):
    if list_view.ordering_kwarg in request_kwargs:
        return ",".join(list_view.requested_ordering.values())
    return ""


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
