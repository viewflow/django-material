"""Open a related CRUD page in place and resolve its result through the parent form."""

from django import forms
from django.core.exceptions import FieldDoesNotExist, PermissionDenied, ValidationError
from django.db.models import CASCADE, ForeignKey
from django.http import Http404, JsonResponse, QueryDict
from django.urls import NoReverseMatch
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _

from material.forms.views import get_bound_field, get_dependent_queryset
from material.forms.widgets import AjaxModelSelect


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
        value = parent.value() if parent.field.disabled else params.get("parent")
        queryset = get_dependent_queryset(field, parent.field, value)
        if queryset is None:
            raise Http404

    # The target may have additional restrictions, including a parent in its URL.
    scope = target.list_view_class(
        **target.get_list_view_kwargs(filterset_data=QueryDict())
    )
    scope.setup(request, **target.get_route_kwargs(request.resolver_match))
    try:
        allowed = scope.get_queryset()
    except (Http404, PermissionDenied):
        raise Http404
    queryset = queryset.filter(pk__in=allowed.values("pk"))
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
        return JsonResponse(
            {
                "value": str(field.prepare_value(obj)),
                "label": str(field.label_from_instance(obj)),
            }
        )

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
    return JsonResponse({"actions": actions})
