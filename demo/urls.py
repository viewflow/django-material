from django.conf import settings
from django.conf.urls.static import static
from django.urls import path
from django.views.generic import DetailView
from django.views.i18n import JavaScriptCatalog

from demo.branding.sites import DemoSite
from demo.crud.atlas.models import Ocean
from demo.crud.atlas.viewset import AtlasApp
from demo.forms.viewset import FormsApp
from material.contrib.admin import Admin
from material.contrib.auth import AuthViewset


def demo_urls(*apps):
    site = DemoSite(
        title="Atlas",
        logo="atlas/logo.svg",
        primary_color="#0b4f9e",
        brand_areas=("menu", "bar"),
        viewsets=apps,
    )
    return [
        path(
            "oceans/<slug:slug>/",
            DetailView.as_view(model=Ocean, template_name="atlas/ocean.html"),
            name="public_ocean",
        ),
        path("accounts/", AuthViewset().urls),
        path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
        path("", site.urls),
        *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
    ]


urlpatterns = demo_urls(AtlasApp(), FormsApp(), Admin())
