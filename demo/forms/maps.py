"""Edit Natural Earth features with GeoDjango, without a spatial database."""

import json
from functools import cache
from pathlib import Path

from django.contrib.gis import forms, geos
from django.templatetags.static import static


class LakesWidget(forms.OpenLayersWidget):
    base_layer = "greatLakes"

    @property
    def media(self):
        source = static("forms/great-lakes.geojson")
        return forms.Media(
            css={"all": ("forms/ol/ol.css", "gis/css/ol3.css")},
            js=(
                "forms/ol/ol.js",
                "gis/js/OLMapWidget.js",
                forms.Script("forms/lakes.js", **{"data-source": source}),
            ),
        )


@cache
def features():
    path = Path(__file__).parent / "static/forms/great-lakes.geojson"
    return {
        feature["properties"]["name"]: feature["geometry"]
        for feature in json.loads(path.read_text())["features"]
        if "name" in feature["properties"]
    }


LAYERS = {
    "lakes": (
        "Great Lakes",
        forms.MultiPolygonField,
        ("Lake Superior", "Lake Michigan", "Lake Huron", "Lake Erie", "Lake Ontario"),
    ),
    "city": ("Chicago", forms.PointField, ("Chicago",)),
    "river": ("St. Clair River", forms.LineStringField, ("St. Clair",)),
    "shore": ("Lake Erie", forms.PolygonField, ("Lake Erie",)),
    "ports": (
        "Port cities",
        forms.MultiPointField,
        ("Chicago", "Milwaukee", "Detroit", "Cleveland", "Buffalo", "Toronto"),
    ),
    "channels": (
        "Connecting rivers",
        forms.MultiLineStringField,
        ("St. Clair", "Niagara", "St. Lawrence"),
    ),
    "feature": ("Lake Michigan", forms.GeometryField, ("Lake Michigan",)),
    "basin": (
        "Lake Ontario and Toronto",
        forms.GeometryCollectionField,
        ("Lake Ontario", "Toronto"),
    ),
}


class MapForm(forms.Form):
    name = forms.CharField(label="Feature name")

    def __init__(self, layer, **kwargs):
        super().__init__(**kwargs)
        name, field, names = LAYERS[layer]
        parts = [geos.GEOSGeometry(json.dumps(features()[key])) for key in names]
        geometry = parts[0]
        if field is forms.MultiPolygonField:
            # The source polygons share edges in the straits between lakes.
            geometry = geos.MultiPolygon(parts).unary_union
        elif field is forms.MultiLineStringField:
            geometry = geos.MultiLineString(parts)
        elif field is forms.MultiPointField:
            geometry = geos.MultiPoint(parts)
        elif field is forms.GeometryCollectionField:
            geometry = geos.GeometryCollection(parts)
        geometry.srid = 4326
        self.initial.update(name=name, geometry=geometry)
        self.fields["geometry"] = field(
            label=field.__name__.removesuffix("Field"),
            srid=4326,
            widget=LakesWidget(
                attrs={"default_zoom": 7, "default_lon": -84, "default_lat": 45}
            ),
            help_text="Drag a point to move it, or edit the coordinates. "
            "Clear the map to draw a new feature.",
        )

    def feature(self):
        return {
            "type": "Feature",
            "properties": {"name": self.cleaned_data["name"]},
            "geometry": json.loads(self.cleaned_data["geometry"].geojson),
        }
