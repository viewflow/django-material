"""Read-only city statistics from the Atlas catalogue."""

import json

from django.db.models import Count, F, Sum
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import TemplateView

from material.contrib.swagger import SwaggerView
from material.urls import AppMenuMixin, Viewset

from .models import City, Country


@require_GET
def countries(request):
    matches = Country.objects.filter(name__icontains=request.GET.get("q", ""))
    return JsonResponse(
        {"countries": list(matches.order_by("name").values("code", "name")[:20])}
    )


@require_POST
def population(request):
    try:
        codes = json.loads(request.body)
    except ValueError:
        codes = None
    if (
        not isinstance(codes, list)
        or not 1 <= len(codes) <= 20
        or not all(isinstance(code, str) and 2 <= len(code) <= 3 for code in codes)
    ):
        return JsonResponse({"error": "Provide 1 to 20 country codes."}, status=400)
    totals = (
        City.objects.filter(country__code__in=[code.upper() for code in codes])
        .values(country_name=F("country__name"))
        .annotate(cities=Count("pk"), population=Sum("population"))
        .order_by("country_name")
    )
    return JsonResponse({"totals": list(totals)})


class AtlasAPI(AppMenuMixin, Viewset):
    app_name = "api"
    title = SwaggerView.title
    icon = "api"
    urlpatterns = [
        path("", SwaggerView.as_view(schema_url="atlas:api:schema"), name="index"),
        path(
            "schema.json",
            TemplateView.as_view(
                template_name="atlas/openapi.json", content_type="application/json"
            ),
            name="schema",
        ),
        path("countries/", countries, name="countries"),
        path("population/", population, name="population"),
    ]
