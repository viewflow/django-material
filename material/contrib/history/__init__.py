"""Choose one journal per model viewset, for example::

    from material.contrib.history import SimpleHistoryMixin
    from material.urls import ModelViewset

    class OrderViewset(SimpleHistoryMixin, ModelViewset):
        model = Order

AdminHistoryMixin records successful Material writes in Django admin's log.
The other mixins read history already recorded by the corresponding package.
Register the model, exclude sensitive fields and configure actor tracking in
that package. Its rules for snapshots, related rows, deletions and bulk writes
apply. A safe object label is important for journals that store str(obj).

Keep the mixin before ModelViewset and DetailViewMixin. The history URL is
only available while the object is visible through the viewset.
"""

from .admin import AdminHistoryMixin
from .base import HistoryEntry, HistoryViewsetMixin
from .backends import AuditlogHistoryMixin, ReversionHistoryMixin, SimpleHistoryMixin

__all__ = (
    "AdminHistoryMixin",
    "AuditlogHistoryMixin",
    "HistoryEntry",
    "HistoryViewsetMixin",
    "ReversionHistoryMixin",
    "SimpleHistoryMixin",
)
