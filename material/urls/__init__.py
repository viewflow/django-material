"""Class based CRUD."""

from .base import BaseViewset, IndexViewMixin, Viewset, ViewsetMeta, route
from .base import current_viewset_reverse as current_viewset_reverse
from .sites import AppMenuMixin, Application, Site, menu_path
from .model import (
    BaseModelViewset,
    DeleteViewMixin,
    DetailViewMixin,
    CreateViewMixin,
    UpdateViewMixin,
    ListBulkActionsMixin,
    ModelViewset,
    ReadonlyModelViewset,
)

__all__ = (
    "BaseViewset",
    "IndexViewMixin",
    "Viewset",
    "ViewsetMeta",
    "route",
    "AppMenuMixin",
    "Application",
    "Site",
    "menu_path",
    "BaseModelViewset",
    "DeleteViewMixin",
    "DetailViewMixin",
    "CreateViewMixin",
    "UpdateViewMixin",
    "ListBulkActionsMixin",
    "ModelViewset",
    "ReadonlyModelViewset",
)
