"""Browse or edit related records from a form or a parent detail page."""

from copy import deepcopy

from django import forms
from django.core.exceptions import FieldDoesNotExist, PermissionDenied, ValidationError
from django.core.paginator import InvalidPage
from django.db.models import CASCADE, ForeignKey
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import render
from django.urls import NoReverseMatch
from django.utils.cache import patch_vary_headers
from django.utils.formats import localize
from django.utils.translation import gettext as _

from material.forms.views import get_bound_field, get_dependent_queryset
from material.forms.widgets import AjaxModelSelect
from material.utils import _order_for_pagination
from .search import get_search_results


class RelatedPageMixin:
    """Serve the same view and permissions inside the originating page."""

    @property
    def is_related(self):
        return self.request.headers.get("HX-Target") == "material-side-sheet#mf-related"

    def render_to_response(self, context, **kwargs):
        response = super().render_to_response(context, **kwargs)
        if self.is_related:
            response.template_name = "material/views/related.html"
        patch_vary_headers(response, ["HX-Target"])
        return response


def nested_list_count(request, child, parent, kwargs):
    """Count the same records the nested list exposes to this user."""
    view = child.list_view_class(
        **child.get_list_view_kwargs(filterset_data=QueryDict())
    )
    view.setup(request, **kwargs)
    view.parent_object = parent
    if view.has_view_permission(request.user):
        return view.get_queryset().count()


def related_save_response(view, action):
    data = {"pk": str(view.object.pk), "message": _("Changes saved.")}
    if action == "add" and view.parent_object is not None:
        count = nested_list_count(
            view.request, view.viewset, view.parent_object, view.kwargs
        )
        if count is not None:
            data["count"] = localize(count)
    return JsonResponse(data)


def related_field(view, form, name):
    """Only explicitly configured, editable model choices have a related page."""
    path, bound = get_bound_field(name, form)
    if bound is None or path not in getattr(view.viewset, "form_related_fields", ()):
        return
    field = bound.field
    if (
        not isinstance(field, forms.ModelChoiceField)
        or field.disabled
        or field.widget.attrs.get("disabled")
        or not isinstance(field.widget, (forms.Select, AjaxModelSelect))
    ):
        return
    target = view.viewset.get_related_viewset(view.request, bound)
    if (
        not hasattr(target, "get_list_view_kwargs")
        or target.model is not field.queryset.model
    ):
        return
    parent = target.parent
    while parent:
        if not parent.has_view_permission(view.request.user):
            return
        parent = parent.parent
    return bound, target


def _deletes_parent(bound, obj):
    """Do not offer to cascade a deletion back to the record being edited."""
    instance = getattr(bound.form, "instance", None)
    if instance is None or instance._state.adding:
        return False
    if instance == obj:
        return True
    try:
        field = instance._meta.get_field(bound.name)
    except FieldDoesNotExist:
        return False
    return (
        isinstance(field, ForeignKey)
        and field.remote_field.on_delete is CASCADE
        and field.get_local_related_value(instance)
        == field.get_foreign_related_value(obj)
    )


def _actions(request, target, bound, obj=None):
    params = {} if obj is None else {"pk": obj.pk}
    kwargs = target.get_route_kwargs(request.resolver_match, **params)
    user = request.user
    actions = []
    if obj is None:
        if hasattr(target, "has_add_permission") and target.has_add_permission(user):
            actions.append(("add", "add", _("Add")))
    else:
        if hasattr(target, "detail_view_class"):
            actions.append(("detail", "visibility", _("View")))
        if hasattr(target, "has_change_permission") and target.has_change_permission(
            user, obj
        ):
            actions.append(("change", "edit", _("Change")))
        if (
            hasattr(target, "has_delete_permission")
            and target.has_delete_permission(user, obj)
            and not _deletes_parent(bound, obj)
        ):
            actions.append(("delete", "delete", _("Delete")))
    for name, icon, label in actions:
        try:
            url = target.reverse(name, kwargs=kwargs)
        except NoReverseMatch:
            continue
        yield {"url": url, "label": label, "icon": icon, "action": name}


def _choice(field, obj):
    return {
        "value": str(field.prepare_value(obj)),
        "label": str(field.label_from_instance(obj)),
    }


def _resolve(request, scope, field, queryset):
    """Clean the whole selection, including values from earlier pages, in one query."""
    field = deepcopy(field)
    field.queryset = queryset
    values = request.GET.getlist("value")
    multiple = isinstance(field, forms.ModelMultipleChoiceField)
    try:
        if not multiple and len(values) > 1:
            raise ValueError
        if multiple:
            objects = list(field.clean(values))
        else:
            obj = field.clean(request.GET.get("value", ""))
            objects = [obj] if obj is not None else []
        for obj in objects:
            if not scope.has_view_permission(request.user, obj):
                raise ValidationError(
                    field.error_messages["invalid_choice"],
                    params={"value": field.prepare_value(obj)},
                )
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)})
    except (TypeError, ValueError, OverflowError):
        return JsonResponse(
            {"error": forms.ModelChoiceField.default_error_messages["invalid_choice"]}
        )
    choices = [_choice(field, obj) for obj in objects]
    if multiple:
        positions = {key: i for i, key in enumerate(dict.fromkeys(values))}
        choices.sort(key=lambda item: positions.get(item["value"], len(values)))
    return JsonResponse({"choices": choices})


def _lookup(request, scope, bound, queryset):
    """Render a bounded page of the target list without its editing actions."""
    from .list import NoCountPaginator

    field = bound.field
    key = field.to_field_name or "pk"
    opts = queryset.model._meta
    key_field = opts.pk if key == "pk" else opts.get_field(key)
    if not scope.search_enabled() and (term := scope.get_search_term()):
        lookups = getattr(field.widget, "lookups", None) or [key]
        queryset = get_search_results(queryset, lookups, term)
    paginator = NoCountPaginator(
        _order_for_pagination(queryset), scope.paginate_by or 25
    )
    try:
        page = paginator.page(request.GET.get("page", 1))
    except InvalidPage as exc:
        raise Http404 from exc

    # Apply object permissions before calling label_from_instance or column methods.
    objects = [obj for obj in page if scope.has_view_permission(request.user, obj)]
    scope.list_columns.pop(key_field.name, None)
    rows = [
        (obj, _choice(field, obj), row) for obj, row in scope.get_page_data(objects)
    ]
    filters = scope.filterset.form if scope.filterset is not None else None
    if filters is not None:
        filters.auto_id = "id_lookup_%s"
    return render(
        request,
        "material/views/lookup.html",
        {
            "field": bound,
            "key_label": key_field.verbose_name.capitalize(),
            "multiple": isinstance(field, forms.ModelMultipleChoiceField),
            "filters": filters,
            "parent": request.GET.get("_parent"),
            "search": scope.get_search_term() or "",
            "columns": scope.list_columns.values(),
            "page": page,
            "rows": rows,
        },
    )


def related_response(view, form):
    """Build a menu for current values, or re-read a saved key before selecting it."""
    request = view.request
    params = request.GET
    relation = related_field(view, form, params["_related"])
    if relation is None or "__prefix__" in params["_related"]:
        raise Http404
    bound, target = relation
    field = bound.field
    queryset = field.queryset
    if dependency := getattr(field.widget, "depends_on", None):
        parent = bound.form[dependency]
        value = parent.value() if parent.field.disabled else params.get("_parent")
        queryset = get_dependent_queryset(field, parent.field, value)
        if queryset is None:
            raise Http404

    # The target may have additional restrictions, including a parent in its URL.
    lookup = params.get("_lookup")
    filters = params if lookup == "list" else QueryDict()
    scope = target.list_view_class(
        **target.get_list_view_kwargs(filterset_data=filters, object_link_columns=())
    )
    scope.setup(request, **target.get_route_kwargs(request.resolver_match))
    if lookup and not scope.has_view_permission(request.user):
        raise Http404
    try:
        allowed = scope.get_queryset()
    except (Http404, PermissionDenied):
        raise Http404
    if lookup == "list":
        return _lookup(
            request, scope, bound, allowed.filter(pk__in=queryset.values("pk"))
        )
    queryset = queryset.filter(pk__in=allowed.values("pk"))
    if lookup == "resolve":
        return _resolve(request, scope, field, queryset)
    if "pk" in params:
        try:
            obj = queryset.get(pk=params["pk"])
        except (
            queryset.model.DoesNotExist,
            ValidationError,
            ValueError,
            TypeError,
            OverflowError,
        ):
            raise Http404
        if not target.has_view_permission(request.user, obj):
            raise Http404
        return JsonResponse(_choice(field, obj))

    actions = list(_actions(request, target, bound))
    values = params.getlist("value")
    if values:
        key = field.to_field_name or "pk"
        try:
            objects = list(queryset.filter(**{f"{key}__in": values}))
        except (ValidationError, ValueError, TypeError, OverflowError):
            raise Http404
        for obj in objects:
            if target.has_view_permission(request.user, obj):
                for action in _actions(request, target, bound, obj):
                    actions.append(
                        {
                            **action,
                            "value": str(field.prepare_value(obj)),
                            "object": str(field.label_from_instance(obj)),
                        }
                    )
    if scope.has_view_permission(request.user):
        actions.append({"action": "lookup", "icon": "search", "label": _("Select")})
    return JsonResponse({"actions": actions})
