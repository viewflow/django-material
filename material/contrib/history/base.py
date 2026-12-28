"""The object history page and its action on detail and edit pages."""

from dataclasses import dataclass
from datetime import datetime

from django.core.paginator import Paginator
from django.db.models import Exists, Max, OuterRef
from django.urls import path
from django.utils.translation import gettext_lazy as _

from material.urls import ViewsetMeta
from material.utils import Icon
from material.views import Action, DetailModelView


def recent_objects(changes, key, time, deletions=None):
    """One (object key, time) per record, ignoring edits before a deletion
    by any user. The caller still has to check access to the current object.
    """
    if deletions is not None:
        deleted = deletions.filter(
            **{key: OuterRef(key), f"{time}__gte": OuterRef(time)}
        )
        changes = changes.filter(~Exists(deleted))
    return (
        changes.values_list(key)
        .annotate(last_change=Max(time))
        .order_by("-last_change", key)
    )


@dataclass
class HistoryEntry:
    time: datetime
    user: object
    action: str
    changes: str = ""
    object_repr: str = ""


class HistoryView(DetailModelView):
    title = _("History")
    icon = Icon("history")
    template_name = "material/contrib/history.html"
    paginate_by = 25
    page_kwarg = "page"

    def get_object(self):
        if not hasattr(self.viewset, "detail_view_class"):
            return super().get_object()
        # Respect any extra scoping in the project's detail view.
        detail = self.viewset.detail_view_class(**self.viewset.get_detail_view_kwargs())
        detail.setup(self.request, *self.args, **self.kwargs)
        return detail.get_object()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        entries = self.viewset.get_history_queryset(self.request, self.object)
        paginator = Paginator(entries, self.paginate_by)
        page = paginator.get_page(self.request.GET.get(self.page_kwarg))
        context.update(
            object_url=self.viewset.get_object_url(self.request, self.object),
            entries=self.viewset.get_history_entries(page),
            page_obj=page,
            paginator=paginator,
        )
        return context


class HistoryViewsetMixin(metaclass=ViewsetMeta):
    """Supply get_history_queryset(request, obj) and yield HistoryEntry rows
    from get_history_entries(page) to display a project's own journal.
    """

    history_view_class = HistoryView

    def get_recent_history(self, request):
        """Return (pk, time) pairs for this user's latest edits, newest first."""
        return ()

    def log_action(
        self, request, objects, *, action="change", fields=(), form=None, using=None
    ):
        """Override for explicit logging. Signal-based journals already saw the write."""

    @property
    def history_path(self):
        view = self.history_view_class.as_view(
            **self.filter_kwargs(self.history_view_class)
        )
        return path("<material_pk:pk>/history/", view, name="history")

    def _history_actions(self, request, obj):
        if not self.has_view_permission(request.user, obj):
            return ()
        kwargs = self.get_route_kwargs(request.resolver_match, pk=obj.pk)
        return (
            Action(
                self.history_view_class.title,
                url=self.reverse("history", kwargs=kwargs),
                icon=self.history_view_class.icon,
            ),
        )

    def get_update_page_actions(self, request, obj, *actions):
        return super().get_update_page_actions(
            request, obj, *self._history_actions(request, obj), *actions
        )

    def get_detail_page_actions(self, request, obj, *actions):
        return super().get_detail_page_actions(
            request, obj, *self._history_actions(request, obj), *actions
        )
