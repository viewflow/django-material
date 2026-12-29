from django.utils.translation import gettext_lazy as _

from material.forms import (
    AjaxModelSelect,
    AjaxMultipleModelSelect,
    DependentModelSelect,
    ModelForm,
)

from . import models


class ContinentForm(ModelForm):
    # City labels include the country, both on first display and in suggestions.
    biggest_city = models.Continent._meta.get_field("biggest_city").formfield(
        queryset=models.City.objects.select_related("country"),
        widget=AjaxModelSelect(lookups=["name__istartswith"]),
    )

    class Meta:
        model = models.Continent
        fields = [
            "area",
            "oceans",
            "hemisphere",
            "population",
            "population_density",
            "largest_country",
            "biggest_mountain",
            "biggest_city",
            "longest_river",
        ]


class CountryForm(ModelForm):
    class Meta:
        model = models.Country
        fields = ["name", "code", "independence_day", "democratic_status", "continent"]


class SeaForm(ModelForm):
    """Let editors paste country codes such as GR, TR."""

    basin_countries = models.Sea._meta.get_field("basin_countries").formfield(
        to_field_name="code",
        widget=AjaxMultipleModelSelect(lookups=["name__istartswith", "code__iexact"]),
    )

    class Meta:
        model = models.Sea
        fields = [
            "ocean",
            "name",
            "parent",
            "area",
            "avg_depth",
            "max_depth",
            "basin_countries",
        ]
        widgets = {
            "parent": DependentModelSelect(
                depends_on="ocean",
                queryset=lambda parent: models.Sea.objects.filter(ocean=parent),
            ),
        }


class OceanForm(ModelForm):
    class Meta:
        model = models.Ocean
        fields = ["area", "slug", "map_url", "description"]
        labels = {"map_url": _("Map URL")}
        help_texts = {"map_url": _("Use HTTPS.")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Capture saved links before validation updates the instance with POST data.
        if self.instance._state.adding:
            return
        self.public_url = self.instance.get_absolute_url()
        url = self.instance.map_url
        if url and url.lower().startswith("https://"):
            self.fields["map_url"].widget.attrs.update(
                {
                    "help-link": url,
                    "help-link-label": _("Open saved map of the %(name)s Ocean")
                    % {"name": self.instance.name},
                }
            )
