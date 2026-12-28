"""Interactive documentation for an existing OpenAPI schema.

Install django-material[swagger] and add "drf_spectacular_sidecar" to
INSTALLED_APPS. Mount SwaggerView.as_view(schema_url="api:schema") in an
application. Protect the schema and API themselves with the same permissions.

The schema and optional api_root accept paths or Django URL names. By default
session-authenticated writes are scoped to the directory containing the schema.
Set api_root when the endpoints live elsewhere, e.g. api_root="/api/v2/".
Requests carrying the CSRF token never follow redirects.
"""

from django.apps import apps
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.shortcuts import resolve_url
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from material.utils import Icon


class SwaggerView(LoginRequiredMixin, TemplateView):
    """Display Swagger UI inside the current Material application."""

    template_name = "material/contrib/swagger.html"
    title = _("API reference")
    icon = Icon("api")
    schema_url = None
    api_root = None

    def get_context_data(self, **kwargs):
        viewset = getattr(self.request.resolver_match, "viewset", None)
        if viewset and not viewset.has_view_permission(self.request.user):
            raise PermissionDenied
        if not self.schema_url:
            raise ImproperlyConfigured("Set schema_url on SwaggerView.")
        if not apps.is_installed("drf_spectacular_sidecar"):
            raise ImproperlyConfigured(
                "Install django-material[swagger] and add 'drf_spectacular_sidecar' to INSTALLED_APPS."
            )
        return super().get_context_data(
            schema_url=resolve_url(self.schema_url),
            api_root=resolve_url(self.api_root) if self.api_root else None,
            **kwargs,
        )
