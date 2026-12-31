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
        self.assertTrue(
            all("disabled" in f.attrib for f in location.iter("material-number-field"))
        )
        self.assertEqual(len(track.findall(".//material-textarea")), 1)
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

    def test_editing_a_point_and_shapes_with_the_keyboard(self):
        from playwright.sync_api import expect

        page = self.page
        value = page.locator("mf-geometry > textarea")
        save = page.get_by_role("button", name="Save", exact=True)
        result = page.locator("main pre")
        page.goto(self.live_server_url + "/forms/map/?layer=city")
        lat = page.get_by_role("textbox", name="Latitude")
        lon = page.get_by_role("textbox", name="Longitude")
        self.assertAlmostEqual(float(lat.input_value()), 41.8, delta=0.2)
        self.assertAlmostEqual(float(lon.input_value()), -87.7, delta=0.2)
        before = value.input_value()
        lat.fill("95")
        lat.press("Tab")
        expect(lat).to_have_attribute("aria-invalid", "true")
        expect(value).to_have_value(before)
        lat.fill("44.5")
        lat.press("Tab")
        lon.fill("-88.25")
        save.focus()
        page.keyboard.press("Enter")
        lng, lat_ = json.loads(result.text_content())["geometry"]["coordinates"]
        self.assertAlmostEqual(lng, -88.25, places=5)
        self.assertAlmostEqual(lat_, 44.5, places=5)

        page.goto(self.live_server_url + "/forms/map/?layer=city")
        page.get_by_role("button", name="Clear", exact=True).press("Enter")
        expect(lat).to_have_value("")
        lat.fill("44")
        lat.press("Tab")
        expect(value).to_have_value("")
        page.get_by_role("region").click(position={"x": 130, "y": 150})
        expect(lon).not_to_have_value("")
        self.assertNotEqual(lat.input_value(), "44")

        for layer in ("lakes", "shore", "basin", "ports", "feature"):
            with self.subTest(layer=layer):
                page.goto(self.live_server_url + "/forms/map/?layer=" + layer)
                edit = page.get_by_role("button", name="Edit as text")
                text = page.get_by_role("textbox", name="GeoJSON")
                expect(text).to_have_count(0)
                edit.press("Enter")
                expect(edit).to_have_attribute("aria-expanded", "true")
                shape = json.loads(text.input_value())
                before = value.input_value()
                text.fill('{"type": "Point"')
                text.press("Tab")
                expect(text).to_have_attribute("aria-invalid", "true")
                expect(value).to_have_value(before)

                def move(part):
                    if isinstance(part[0], list):
                        return [move(p) for p in part]
                    return [part[0], part[1] - 1]

                for geometry in shape.get("geometries", [shape]):
                    geometry["coordinates"] = move(geometry["coordinates"])
                text.fill(json.dumps(shape))
                save.focus()
                expect(text).to_have_attribute("aria-invalid", "false")
                page.keyboard.press("Enter")
                saved = json.loads(result.text_content())["geometry"]
                self.assertEqual(saved["type"], shape["type"])
                sent = geos.GEOSGeometry(json.dumps(shape))
                got = geos.GEOSGeometry(json.dumps(saved))
                self.assertTrue(got.equals_exact(sent, tolerance=1e-5))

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
