from demo.crud.atlas.viewset import AtlasApp
from demo.forms.viewset import FormsApp
from demo.urls import demo_urls

from .viewset import StaffApp

# Keep Django's unrestricted UserAdmin off the delegated staff site.
urlpatterns = demo_urls(AtlasApp(permission="atlas.view_city"), FormsApp(), StaffApp())
