from django.conf import settings
from django.conf.urls.static import static
from django.urls import path
from django.views.i18n import JavaScriptCatalog

from demo.crud.atlas.viewset import AtlasApp
from demo.forms.viewset import FormsApp
from material.contrib.admin import Admin
from material.contrib.auth import AuthViewset
from material.urls import Site

site = Site(title="Django Material", viewsets=[AtlasApp(), FormsApp(), Admin()])

urlpatterns = [
    path("accounts/", AuthViewset().urls),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
    path("", site.urls),
    *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
]
