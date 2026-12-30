"""Class based CRUD."""

from cburls import BaseViewset, IndexViewMixin, Viewset, ViewsetMeta, route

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
