"""Read the project's existing history. Registration, exclusions and writes
stay with the selected package, including for changes outside Material.
"""

from itertools import pairwise

from django.db.models import Max
from django.utils.translation import gettext as _

from .base import HistoryEntry, HistoryViewsetMixin, recent_objects


def _with_previous(page):
    # One extra row across the page boundary avoids a query per version.
    rows = list(page)
    if page.has_next():
        rows.append(page.paginator.object_list[page.end_index()])
    else:
        rows.append(None)
    return pairwise(rows)


class SimpleHistoryMixin(HistoryViewsetMixin):
    """Use django-simple-history's HistoricalRecords and HistoryRequestMiddleware."""

    def get_recent_history(self, request):
        from simple_history.utils import get_history_manager_for_model

        history = get_history_manager_for_model(self.model)
        return recent_objects(
            history.filter(
                history_user_id=request.user.pk, history_type__in=("+", "~")
            ),
            self.model._meta.pk.attname,
            "history_date",
            history.filter(history_type="-"),
        )

    def get_history_queryset(self, request, obj):
        from simple_history.utils import get_history_manager_for_model

        history = get_history_manager_for_model(obj).all()
        # A custom history_user_id_field replaces the foreign key with a property.
        if not isinstance(history.model.history_user, property):
            history = history.select_related("history_user")
        deleted = history.filter(history_type="-").aggregate(last=Max("history_date"))[
            "last"
        ]
        if deleted is not None:
            history = history.filter(history_date__gt=deleted)
        return history.order_by("-history_date", "-history_id")

    def get_history_entries(self, page):
        for row, previous in _with_previous(page):
            names = ()
            if previous and row.history_type == "~":
                names = row.diff_against(previous).changed_fields
            yield HistoryEntry(
                row.history_date,
                row.history_user,
                row.get_history_type_display(),
                ", ".join(names),
            )


class ReversionHistoryMixin(HistoryViewsetMixin):
    """Use django-reversion's registered models and RevisionMiddleware or
    create_revision() blocks. A version is a snapshot, not a deletion event.
    """

    def get_recent_history(self, request):
        from reversion.models import Version

        versions = Version.objects.get_for_model(self.model)
        return recent_objects(
            versions.filter(revision__user=request.user),
            "object_id",
            "revision__date_created",
        )

    def get_history_queryset(self, request, obj):
        from reversion.models import Version

        return (
            Version.objects.get_for_object(obj)
            .select_related("revision__user")
            .order_by("-revision__date_created", "-pk")
        )

    def get_history_entries(self, page):
        for row, previous in _with_previous(page):
            names = []
            if previous:
                old = previous.field_dict
                names = [
                    key
                    for key, value in row.field_dict.items()
                    if old.get(key) != value
                ]
            yield HistoryEntry(
                row.revision.date_created,
                row.revision.user,
                _("Version"),
                ", ".join(names),
                row.object_repr,
            )


class AuditlogHistoryMixin(HistoryViewsetMixin):
    """Use django-auditlog's registry and AuditlogMiddleware."""

    def get_recent_history(self, request):
        from auditlog import get_logentry_model

        model = get_logentry_model()
        entries = model.objects.get_for_model(self.model)
        return recent_objects(
            entries.filter(
                actor=request.user,
                action__in=(model.Action.CREATE, model.Action.UPDATE),
            ),
            "object_pk",
            "timestamp",
            entries.filter(action=model.Action.DELETE),
        )

    def get_history_queryset(self, request, obj):
        from auditlog import get_logentry_model

        model = get_logentry_model()
        entries = model.objects.get_for_object(obj)
        deleted = entries.filter(action=model.Action.DELETE).aggregate(
            last=Max("timestamp")
        )["last"]
        if deleted is not None:
            entries = entries.filter(timestamp__gt=deleted)
        return entries.select_related("actor").order_by("-timestamp", "-pk")

    def get_history_entries(self, page):
        for row in page:
            yield HistoryEntry(
                row.timestamp,
                row.actor,
                row.get_action_display(),
                ", ".join(row.changes_dict or {}),
                row.object_repr,
            )
