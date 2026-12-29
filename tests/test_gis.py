"""uv run --with playwright manage.py test --settings=tests.gis_settings tests.test_gis"""

import json
from types import SimpleNamespace
from unittest import skipUnless

import html5lib
from django.apps import apps
from django.conf import settings
from django.forms import formset_factory
from django.shortcuts import render
from django.test import SimpleTestCase, override_settings
from django.urls import path

from material.forms import Form, FormLayout, FormSetField
from material.utils import _field_data
from material.views.list import ModelFieldColumn
from tests.test_browser import BrowserTestCase

gis_enabled = apps.is_installed("django.contrib.gis")
if gis_enabled:
    from django.contrib.gis import forms, geos
    from django.contrib.gis.db import models
    from django.contrib.gis.gdal import GDALRaster

    from demo.forms.maps import LAYERS, LakesWidget, MapForm


@skipUnless(gis_enabled, "Requires tests.gis_settings")
class GeoDjangoTests(SimpleTestCase):
    def test_all_map_fields_round_trip_in_the_model_projection(self):
        for slug, (_, field, _) in LAYERS.items():
            with self.subTest(slug=slug):
                form = MapForm(slug)
                initial = form.initial["geometry"]
                self.assertTrue(initial.valid)
                self.assertEqual(initial.srid, 4326)
                html = FormLayout().render(form)
                root = html5lib.parseFragment(html, namespaceHTMLElements=False)
                options = json.loads(root.find(".//mf-geometry").get("data-options"))
                self.assertEqual(
                    options["geom_name"], field.__name__.removesuffix("Field")
                )
                data = {"name": "Layer", "geometry": root.findtext(".//textarea")}
                bound = MapForm(slug, data=data)
                self.assertTrue(bound.is_valid(), bound.errors)
                saved = bound.cleaned_data["geometry"]
                self.assertEqual(saved.srid, 4326)
                self.assertTrue(saved.equals_exact(initial, tolerance=1e-6))

    def test_osm_options_disabled_raw_and_invalid_fields(self):
        class Survey(forms.Form):
            location = forms.PointField(
                widget=forms.OSMWidget(attrs={"default_zoom": 9, "display_raw": True}),
                disabled=True,
                help_text="Survey station",
            )
            track = forms.LineStringField()

        form = Survey(data={}, prefix="survey")
        root = html5lib.parseFragment(
            FormLayout().render(form), namespaceHTMLElements=False
        )
        location, track = root.findall(".//fieldset")
        self.assertIn("disabled", location.attrib)
        self.assertIsNone(location.find(".//material-button"))
        self.assertIn("data-raw", location.find(".//textarea").attrib)
        options = json.loads(location.find("mf-geometry").get("data-options"))
        self.assertEqual((options["base_layer"], options["default_zoom"]), ("osm", 9))
        self.assertEqual(track.find(".//textarea").get("name"), "survey-track")
        self.assertEqual(track.get("aria-invalid"), "true")
        self.assertEqual(track.get("aria-describedby"), track.find("p").get("id"))
        self.assertEqual(str(form.media).count("OLMapWidget.js"), 1)

    def test_three_dimensions_keep_the_native_text_widget(self):
        class Survey(forms.Form):
            summit = models.PointField(dim=3).formfield()

        point = geos.Point(7, 46, 4000, srid=4326)
        form = Survey(initial={"summit": point})
        html = FormLayout().render(form)
        self.assertNotIn("mf-geometry", html)
        self.assertIn("4000", html)
        submitted = Survey({"summit": str(point)})
        self.assertTrue(submitted.is_valid())
        self.assertEqual(submitted.cleaned_data["summit"].z, 4000)

    def test_raster_summary_does_not_disclose_a_file_path(self):
        field = models.RasterField(name="image", verbose_name="image")
        field.set_attributes_from_name("image")
        raster = GDALRaster(
            {"name": "private.tif", "width": 12, "height": 9, "srid": 4326}
        )
        obj = SimpleNamespace(image=raster)
        self.assertFalse(field.editable)
        self.assertEqual(_field_data(obj, field)[2], "12 × 9 px · SRID 4326")
        self.assertEqual(
            ModelFieldColumn(field).format_value(obj, raster), "12 × 9 px · SRID 4326"
        )


def survey(request):
    class Station(Form):
        point = forms.PointField(widget=LakesWidget, srid=4326)

    class Survey(Form):
        stations = FormSetField(formset_factory(Station, extra=1, can_delete=True))

    return render(request, "forms/form.html", {"form": Survey()})


urlpatterns = [path("survey/", survey)]


@skipUnless(gis_enabled, "Requires tests.gis_settings")
@override_settings(SECURE_CSP={"default-src": ["'self'"]})
class MapBrowserTests(BrowserTestCase):
    def test_boosted_map_switch_clear_redraw_and_submit(self):
        from playwright.sync_api import expect

        page = self.page
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(self.live_server_url + "/forms/")
        page.evaluate("window.originalPage = true")
        page.get_by_role("link", name="Great Lakes").click()
        region = page.get_by_role("region", name="MultiPolygon")
        expect(region.locator(".ol-viewport")).to_have_count(1)
        expect(region.locator("canvas").first).to_be_visible()
        for slug, (name, field, _) in LAYERS.items():
            if slug == "lakes":
                continue
            page.get_by_role("button", name="Layers").click()
            page.get_by_role("menuitem", name=name, exact=True).click()
            region = page.get_by_role(
                "region", name=field.__name__.removesuffix("Field"), exact=True
            )
            expect(region.locator(".ol-viewport")).to_have_count(1)
        self.assertTrue(page.evaluate("window.originalPage"))
        page.get_by_role("button", name="Layers").click()
        page.get_by_role("menuitem", name="Chicago").click()
        region = page.get_by_role("region", name="Point", exact=True)
        expect(region.locator("canvas").first).to_be_visible()
        page.get_by_role("button", name="Clear", exact=True).click()
        expect(page.locator("mf-geometry textarea")).to_have_value("")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(".mf-group [role=alert]")).to_be_visible()
        expect(page.get_by_role("button", name="Clear", exact=True)).to_be_disabled()
        region.click(position={"x": 130, "y": 150})
        expect(page.get_by_role("button", name="Clear", exact=True)).to_be_enabled()
        expect(page.locator(".mf-group [role=alert]")).to_have_count(0)
        page.get_by_role("button", name="Save", exact=True).click()
        result = json.loads(page.locator("main pre").text_content())
        self.assertEqual(result["geometry"]["type"], "Point")
        lon, lat = result["geometry"]["coordinates"]
        self.assertTrue(-96 < lon < -85)
        self.assertTrue(39 < lat < 46)
        page.get_by_text("One more time").click()
        expect(page.get_by_role("region", name="Point")).to_be_visible()
        self.assertEqual(errors, [])

    def test_adding_to_a_mixed_collection_preserves_each_geometry(self):
        from playwright.sync_api import expect

        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.live_server_url + "/forms/map/?layer=basin")
        region = page.get_by_role("region", name="GeometryCollection")
        expect(region.get_by_role("button", name="Point")).to_have_attribute(
            "aria-pressed", "true"
        )
        region.click(position={"x": 120, "y": 90})
        page.get_by_role("button", name="Save", exact=True).click()
        result = json.loads(page.locator("main pre").text_content())
        geometries = result["geometry"]["geometries"]
        self.assertEqual([g["type"] for g in geometries], ["Polygon", "Point", "Point"])

    @override_settings(ROOT_URLCONF=__name__, INSTALLED_APPS=settings.INSTALLED_APPS)
    def test_new_map_keeps_its_value_after_a_row_is_removed(self):
        from playwright.sync_api import expect

        page = self.page
        page.goto(self.live_server_url + "/survey/")
        page.get_by_role("button", name="Add Stations").click()
        maps = page.locator("mf-geometry")
        expect(maps.locator(".ol-viewport")).to_have_count(2)
        maps.last.locator("[role=region]").click(position={"x": 110, "y": 100})
        value = maps.last.locator("textarea").input_value()
        self.assertTrue(value)
        page.get_by_role("button", name="Remove Stations 1").click()
        expect(maps).to_have_count(1)
        expect(maps.locator("textarea")).to_have_attribute(
            "name", "formset-stations-0-point"
        )
        expect(maps.locator("textarea")).to_have_value(value)
        maps.get_by_role("button", name="Clear").click()
        expect(maps.locator("textarea")).to_have_value("")
