from django.urls import path
from django.utils.translation import gettext_lazy as _
from import_export.mixins import BaseExportMixin, BaseImportMixin
from material.views import Action
from material.urls import ViewsetMeta
from material.utils import Icon, has_object_perm, viewprop

from .views import ExportView, ImportView


class ExportViewsetMixin(BaseExportMixin, metaclass=ViewsetMeta):
    export_view_class = ExportView

    def get_list_bulk_actions(self, request, *actions):
        if self.has_view_permission(request.user):
            export_selected_action = Action(
                name=_("Export"),
                url=self.reverse(
                    "export", kwargs=self.get_route_kwargs(request.resolver_match)
                ),
                icon=Icon("download"),
            )
            actions = (export_selected_action, *actions)
        return super().get_list_bulk_actions(request, *actions)

    def get_export_view_kwargs(self, **kwargs):
        defaults = {
            "filterset_class": self.list_filterset_class,
            "filterset_initial": self.list_filterset_initial,
            "filter_fields": self.list_filter_fields,
            "search_fields": self.list_search_fields,
        }
        view_kwargs = {**self.export_view_kwargs, **kwargs}
        return self.filter_kwargs(self.export_view_class, defaults, **view_kwargs)

    @viewprop
    def export_view_kwargs(self):
        return {}

    @viewprop
    def export_view(self):
        return self.export_view_class.as_view(**self.get_export_view_kwargs())

    @property
    def export_path(self):
        return path("export/", self.export_view, name="export")


class ImportViewsetMixin(BaseImportMixin, metaclass=ViewsetMeta):
    import_view_class = ImportView

    def has_import_permission(self, user):
        """An import creates new rows and updates existing ones, so by default
        it needs both the add and the change permission."""
        return has_object_perm(user, "add", self.model) and has_object_perm(
            user, "change", self.model
        )

    def get_list_page_actions(self, request, *actions):
        if self.has_import_permission(request.user):
            import_action = Action(
                name=_("Import"),
                url=self.reverse(
                    "import", kwargs=self.get_route_kwargs(request.resolver_match)
                ),
                icon=Icon("upload"),
            )
            actions = (import_action, *actions)
        return super().get_list_page_actions(request, *actions)

    def get_import_view_kwargs(self, **kwargs):
        view_kwargs = {**self.import_view_kwargs, **kwargs}
        return self.filter_kwargs(self.import_view_class, **view_kwargs)

    @viewprop
    def import_view_kwargs(self):
        return {}

    @viewprop
    def import_view(self):
        return self.import_view_class.as_view(**self.get_import_view_kwargs())

    @property
    def import_path(self):
        return path("import/", self.import_view, name="import")
