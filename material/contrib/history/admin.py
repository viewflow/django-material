"""Share Django admin's LogEntry table and translated change messages."""

import json

from django.db import router
from django.db.models import Max
from django.utils.translation import override

from .base import HistoryEntry, HistoryViewsetMixin, recent_objects


def _labels(model, names):
    fields = {f.name: f for f in (*model._meta.fields, *model._meta.many_to_many)}
    with override(None):
        return [
            str(fields[name].verbose_name) if name in fields else "Order"
            for name in names
            if name in fields or name == "ORDER"
        ]


def _identity(obj, pk):
    with override(None):
        return {"name": str(obj._meta.verbose_name), "object": f"#{pk}"}


def _form_changes(form, *, added=False, nested=False):
    """Use Django's message format, identifying nested objects by key only."""
    obj = form.instance
    fields = _labels(type(obj), form.changed_data)
    if added:
        yield {"added": {**_identity(obj, obj.pk), "fields": fields}}
    elif fields:
        identity = _identity(obj, obj.pk) if nested else {}
        yield {"changed": {**identity, "fields": fields}}

    for child in getattr(form, "forms", {}).values():
        if (
            getattr(child, "instance", None) is not None
            and child.instance.pk is not None
        ):
            yield from _form_changes(child, added=added, nested=True)

    for formset in getattr(form, "formsets", {}).values():
        created = {id(obj) for obj in getattr(formset, "new_objects", ())}
        changed = {id(obj) for obj, _ in getattr(formset, "changed_objects", ())}
        deleted = {id(obj) for obj in getattr(formset, "deleted_objects", ())}
        for row in formset:
            key = id(getattr(row, "instance", None))
            if key in deleted:
                # Django cleared instance.pk on delete. The hidden field
                # retains the original key from the scoped queryset.
                pk = row[row.instance._meta.pk.name].initial
                yield {"deleted": _identity(row.instance, pk)}
            elif key in created or key in changed:
                yield from _form_changes(row, added=key in created, nested=True)


class AdminHistoryMixin(HistoryViewsetMixin):
    """Record Material saves and explicit single and bulk deletions in LogEntry.

    Requires django.contrib.admin and its migrations. Use a safe __str__ for
    the object label. In a custom action call this inside its transaction::

        self.viewset.log_action(self.request, [self.object], fields=["starts_at"])

    Unrelated ORM writes, cascades and imports are not recorded by this mixin.
    """

    def log_action(
        self, request, objects, *, action="change", fields=(), form=None, using=None
    ):
        from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
        from django.contrib.contenttypes.models import ContentType

        flag = {"add": ADDITION, "change": CHANGE, "delete": DELETION}[action]
        changes = []
        if form is not None:
            changes = list(_form_changes(form, added=flag == ADDITION))
            if not changes:
                return
        elif fields:
            changes = [{"changed": {"fields": _labels(self.model, fields)}}]
        using = using or router.db_for_write(self.model)
        content_type = ContentType.objects.db_manager(using).get_for_model(
            self.model, for_concrete_model=False
        )
        message = json.dumps(changes) if changes else ""
        LogEntry.objects.using(using).bulk_create(
            LogEntry(
                user_id=request.user.pk,
                content_type_id=content_type.pk,
                object_id=obj.pk,
                object_repr=str(obj)[:200],
                action_flag=flag,
                change_message=message,
            )
            for obj in objects
        )

    def get_recent_history(self, request):
        from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
        from django.contrib.contenttypes.models import ContentType

        db = router.db_for_read(self.model)
        content_type = ContentType.objects.db_manager(db).get_for_model(
            self.model, for_concrete_model=False
        )
        entries = LogEntry.objects.using(db).filter(
            content_type=content_type, object_id__isnull=False
        )
        return recent_objects(
            entries.filter(user=request.user, action_flag__in=(ADDITION, CHANGE)),
            "object_id",
            "action_time",
            entries.filter(action_flag=DELETION),
        )

    def get_history_queryset(self, request, obj):
        from django.contrib.admin.models import DELETION, LogEntry
        from django.contrib.contenttypes.models import ContentType

        db = obj._state.db
        content_type = ContentType.objects.db_manager(db).get_for_model(
            obj, for_concrete_model=False
        )
        entries = LogEntry.objects.using(db).filter(
            content_type=content_type, object_id=obj.pk
        )
        # A new record can reuse the key of a deleted one.
        deleted = entries.filter(action_flag=DELETION).aggregate(last=Max("pk"))["last"]
        if deleted is not None:
            entries = entries.filter(pk__gt=deleted)
        return entries.select_related("user").order_by("-action_time", "-pk")

    def get_history_entries(self, page):
        for log in page:
            yield HistoryEntry(
                log.action_time,
                log.user,
                log.get_action_flag_display(),
                log.get_change_message(),
                log.object_repr,
            )
