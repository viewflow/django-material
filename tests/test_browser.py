"""Run with Chrome and uv run --with playwright manage.py test --settings=tests.settings tests.test_browser."""

import base64
import json
import re
from datetime import date, timedelta
from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import django_filters as filters
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import Permission, User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.validators import MaxLengthValidator, MinValueValidator
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import path
from django.utils import timezone
from django.utils.html import format_html
from django.views.decorators.cache import never_cache
from django.views.generic import UpdateView
from django_filters.widgets import QueryArrayWidget

from demo import settings as demo_settings
from demo.crud.atlas.models import City, Country
from demo.forms.forms import (
    EmailForm,
    ItemForm,
    OrderForm,
    ProfileForm,
    QuestionnaireForm,
    SignupAddressForm,
    SignupForm,
    WidgetsForm,
)
from demo.forms.models import Agenda
from demo.forms.viewset import AgendaFilterSet, AgendaViewset
from demo.staff import settings as staff_settings
from material.forms import (
    AjaxModelSelect,
    FieldSet,
    FormSet,
    FormSetField,
    FormSetPermissionsMixin,
    InlineFormSetField,
    Layout,
    SlugInput,
    Tabs,
    TabularFormSet,
    TotalCounterWidget,
)
from tests.forms.test_forms__formsetfield import (
    ModelFormsetFieldForm,
    TestFormChildModel,
    TestFormsModel,
)

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


@skipUnless(sync_playwright, "Requires Playwright and Chrome")
@override_settings(
    ROOT_URLCONF="demo.urls",
    INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS],
)
class BrowserTestCase(StaticLiveServerTestCase):
    fixtures = ["users.json"]

    def get_user(self):
        return User.objects.get(username="admin")

    def setUp(self):
        self.client.force_login(self.get_user())
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(channel="chrome")
        self.addCleanup(browser.close)
        self.page = browser.new_context(locale="en-US").new_page()
        self.page.set_default_timeout(5000)
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        self.page.context.add_cookies(
            [{"name": cookie.key, "value": cookie.value, "url": self.live_server_url}]
        )


class ToolbarTests(BrowserTestCase):
    def test_surface_tint_changes_independently_of_the_brand_and_selection(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/city/")
        page.get_by_role("button", name="Branding").click()
        panel = page.locator(".demo-brand")
        panel.get_by_role("radio", name="Netflix").click()
        code = panel.locator("code")
        expect(code).to_contain_text('neutral_color="#64748b"')
        expect(code).to_contain_text('secondary_color="#52647b"')
        window = page.locator(".mf-body")
        background = "el => getComputedStyle(el).backgroundColor"
        cool = window.evaluate(background)
        brand = page.locator("body").evaluate(background)
        selection = "el => getComputedStyle(el).getPropertyValue('--md-sys-color-secondary-container')"
        selected = window.evaluate(selection)
        self.assertTrue(selected)

        panel.locator('[name="tint"][value="Warm"]').click()
        expect(code).to_contain_text('neutral_color="#9c8760"')
        expect(window).not_to_have_css("background-color", cool)
        expect(page.locator("body")).to_have_css("background-color", brand)
        self.assertEqual(window.evaluate(selection), selected)

        page.reload()
        expect(panel.get_by_role("radio", name="Netflix")).to_be_checked()
        expect(code).to_contain_text('neutral_color="#9c8760"')
        panel.locator('[name="tint"][value="Auto"]').click()
        expect(window).to_have_css("background-color", cool)
        panel.get_by_role("radio", name="IKEA").click()
        expect(code).to_contain_text('tertiary_color="#ffdb00"')
        expect(code).not_to_contain_text("neutral_color")
        expect(code).not_to_contain_text("secondary_color")

    def test_branded_window_matches_the_bar_and_keeps_the_content_background(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/city/")
        body = page.locator("body")
        bar = page.locator(".mf-toolbar [part=bar]")
        background = "el => getComputedStyle(el).backgroundColor"
        brand = bar.evaluate(background)
        surface = page.locator(".mf-body").evaluate(background)
        self.assertNotEqual(brand, surface)
        expect(body).to_have_css("background-color", brand)

        page.get_by_role("button", name="Branding").click()
        page.locator('.demo-brand material-chip[value="menu"]').click()
        expect(body).to_have_attribute("data-brand", "bar")
        expect(body).to_have_css("background-color", brand)
        expect(page.locator(".mf-page")).to_have_css("background-color", surface)

        page.locator('.demo-brand material-chip[value="bar"]').click()
        expect(body).not_to_have_attribute("data-brand", re.compile(".+"))
        expect(body).to_have_css("background-color", surface)
        expect(bar).to_have_css("background-color", surface)

    def test_custom_colour_stays_editable_and_survives_preset_changes(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/city/")
        page.get_by_role("button", name="Branding").click()
        panel = page.locator("#branding")
        custom = panel.get_by_role("radio", name="Custom")
        field = panel.get_by_role("textbox", name="Hex colour")
        picker = panel.locator('input[type="color"]')
        code = panel.locator("code")

        expect(field).to_be_hidden()
        custom.click()
        field.fill("6A1B9A")
        expect(picker).to_have_value("#6a1b9a")
        expect(code).to_contain_text('primary_color="#6a1b9a"')
        expect(custom).to_be_checked()
        field.fill("#abc")
        expect(picker).to_have_value("#6a1b9a")
        picker.fill("#b71d28")
        expect(field).to_have_value("#b71d28")
        expect(code).to_contain_text('primary_color="#b71d28"')
        expect(code).not_to_contain_text("secondary_color")

        panel.get_by_role("radio", name="Netflix").click()
        expect(field).to_be_hidden()
        expect(code).to_contain_text('secondary_color="#52647b"')
        page.reload()
        custom.click()
        expect(field).to_have_value("#b71d28")
        expect(code).not_to_contain_text("secondary_color")
        page.reload()
        expect(custom).to_be_checked()
        expect(field).to_have_value("#b71d28")
        panel.get_by_role("button", name="Close").click()
        page.reload()
        expect(panel).not_to_have_attribute("open", "")

    def test_home_search_opens_a_model_and_clears_an_empty_result(self):
        self.page.goto(self.live_server_url + "/")
        main = self.page.locator("main")
        rail = self.page.locator("material-navigation-rail")
        home = rail.get_by_role("link", name="Home", exact=True)
        expect(rail.locator("material-navigation-item").first).to_have_attribute(
            "label", "Home"
        )
        expect(home).to_have_attribute("aria-current", "page")
        search = self.page.get_by_role("searchbox", name="Search")
        search.fill("CITY")
        search.press("Enter")
        expect(main.locator("material-list-item")).to_have_count(1)
        main.get_by_role("link", name="Cities").click()
        expect(self.page).to_have_url(self.live_server_url + "/atlas/city/")
        expect(home).not_to_have_attribute("aria-current", "page")
        home.click()
        expect(self.page).to_have_url(self.live_server_url + "/")
        search.fill("Not a model")
        search.press("Enter")
        expect(main.get_by_role("status")).to_have_text("Nothing found")
        main.get_by_role("link", name="Clear").click()
        expect(main.get_by_role("link", name="Widgets")).to_be_visible()
        forms_card = main.locator("material-card").filter(
            has=self.page.get_by_role("link", name="Widgets", exact=True)
        )
        forms_card.get_by_role("link", name="Forms", exact=True).press("Enter")
        expect(self.page).to_have_url(self.live_server_url + "/forms/")

    def test_logo_stays_in_place_with_and_without_search(self):
        self.page.context.add_cookies(
            [{"url": self.live_server_url, "name": "mf_rail", "value": "collapsed"}]
        )
        logo = self.page.locator(".mf-toolbar .mf-brand svg")
        for width in (1280, 390):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 844})
                self.page.goto(self.live_server_url + "/atlas/city/")
                expect(logo).to_be_visible()
                position = logo.bounding_box()
                self.page.goto(self.live_server_url + "/atlas/continent/")
                expect(logo).to_be_visible()
                self.assertEqual(logo.bounding_box(), position)


@override_settings(
    ROOT_URLCONF=staff_settings.ROOT_URLCONF,
    INSTALLED_APPS=staff_settings.INSTALLED_APPS,
    AUTH_PASSWORD_VALIDATORS=staff_settings.AUTH_PASSWORD_VALIDATORS,
    SESSION_COOKIE_NAME=staff_settings.SESSION_COOKIE_NAME,
    CSRF_COOKIE_NAME=staff_settings.CSRF_COOKIE_NAME,
)
class StaffTests(BrowserTestCase):
    def test_create_a_group_and_account_and_set_a_new_password(self):
        page = self.page
        main = page.locator("main")
        save = main.get_by_role("button", name="Save", exact=True)

        def choose(label, query):
            field = main.get_by_role("group", name=label, exact=True)
            field.get_by_role("searchbox", name="Filter Available").fill(query)
            options = field.get_by_role("listbox", name="Available")
            options.press("ArrowDown")
            options.press("Enter")
            expect(field.get_by_role("listbox", name="Chosen")).to_contain_text(query)

        page.goto(self.live_server_url + "/staff/group/add/")
        main.locator("input[name=name]").fill("Atlas readers")
        choose("Permissions", "Can view city")
        save.click()
        expect(main.get_by_role("link", name="Atlas readers")).to_be_visible()

        page.goto(self.live_server_url + "/staff/user/add/")
        main.locator("input[name=username]").fill("reviewer")
        for name in ("password1", "password2"):
            main.locator(f"input[name={name}]").fill("temporary-example-8391")
        save.click()
        main.get_by_role("link", name="reviewer").click()
        choose("Groups", "Atlas readers")
        save.click()
        main.get_by_role("link", name="reviewer").click()
        expect(main.get_by_role("listbox", name="Chosen")).to_contain_text(
            "Atlas readers"
        )
        main.get_by_role("button", name="Actions", exact=True).click()
        main.get_by_role("menuitem", name="Set password").click()
        for name in ("new_password1", "new_password2"):
            main.locator(f"input[name={name}]").fill("updated-example-5732")
        main.get_by_role("button", name="Set password", exact=True).click()
        expect(main.get_by_role("group", name="Groups", exact=True)).to_be_visible()
        page.context.clear_cookies()
        page.goto(self.live_server_url + "/accounts/login/?next=/atlas/city/")
        page.locator("input[name=username]").fill("reviewer")
        page.locator("input[name=password]").fill("updated-example-5732")
        page.get_by_role("button", name="Log in").click()
        expect(main.get_by_role("heading", name="Cities", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="Access management")).to_have_count(0)


@override_settings(
    ROOT_URLCONF=staff_settings.ROOT_URLCONF,
    INSTALLED_APPS=staff_settings.INSTALLED_APPS,
)
class CityEditorTests(BrowserTestCase):
    fixtures = []

    def get_user(self):
        user = User.objects.create_user("editor", is_staff=True)
        user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="atlas",
                codename__in=["view_city", "change_city", "view_country"],
            )
        )
        return user

    def setUp(self):
        france = Country.objects.create(code="FR", name="France")
        Country.objects.create(code="BE", name="Belgium")
        City.objects.create(name="Brussels", country=france, population=190000)
        super().setUp()

    def test_correct_country_and_return_to_search_with_view_only_country_access(self):
        page = self.page
        listing = self.live_server_url + "/atlas/city/?_search=Brussels"
        page.goto(listing)
        main = page.locator("main")
        city = main.get_by_role("link", name="Brussels", exact=True)
        expect(city).to_be_visible()
        expect(main.locator('material-fab[icon="add"]')).to_have_count(0)
        expect(main.locator('[data-action*="/action/delete/"]')).to_have_count(0)
        city.click()
        main.locator('material-fab[icon="edit"]').click()
        page.wait_for_url("**/change/")
        expect(main.locator('[data-href$="/delete/"]')).to_have_count(0)
        main.locator(".mf-relation > material-icon-button").click()
        select = page.get_by_role("menuitem", name="Select", exact=True)
        expect(select).to_be_visible()
        expect(
            page.get_by_role("menuitem", name=re.compile("^(Add|Change|Delete)"))
        ).to_have_count(0)
        select.click()
        sheet = page.locator("#mf-related")
        sheet.get_by_role("radio", name=re.compile("^Belgium")).click()
        sheet.get_by_role("button", name="Select", exact=True).click()
        expect(sheet).to_have_count(0)
        main.get_by_role("button", name="Save", exact=True).click()
        expect(main.get_by_role("heading", name="Brussels, Belgium")).to_be_visible()
        main.locator(".mf-header a").click()
        expect(page).to_have_url(listing)
        expect(main.locator("tbody")).to_contain_text("Belgium")


class SwaggerTests(BrowserTestCase):
    fixtures = ["users.json", "atlas.json"]
    root = "/atlas/api/"

    def execute_population(self):
        viewer = self.page.locator("mf-swagger")
        viewer.get_by_role("button", name="Compare city populations").click()
        viewer.get_by_role("button", name="Try it out").click()
        viewer.get_by_role("button", name="Execute", exact=True).click()

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_copy_icon_is_visible_in_high_contrast(self):
        self.page.goto(self.live_server_url + self.root)
        expect(self.page.locator(".copy-to-clipboard button").first).to_be_visible()
        for scheme in ("dark", "light"):
            self.page.emulate_media(forced_colors="active", color_scheme=scheme)
            button, icon = self.page.evaluate("""() => {
                    const button = document.querySelector('.copy-to-clipboard button');
                    return [getComputedStyle(button).backgroundColor,
                            getComputedStyle(button, '::after').color];
                }""")
            self.assertNotEqual(button, icon, scheme)

    def test_page_icon_is_in_the_same_place_as_on_other_pages(self):
        places = []
        for url in ("/atlas/api/", "/atlas/country/23/change/"):
            self.page.goto(self.live_server_url + url)
            places.append(self.page.locator(".mf-header > .mf-icon").bounding_box())
        self.assertEqual(*places)

    def test_session_post_and_return_to_docs_under_csp(self):
        page = self.page
        requests = []
        page.on("request", lambda request: requests.append(request))
        page.add_init_script(
            """window.violations = [];
            addEventListener('securitypolicyviolation', e => violations.push(e.blockedURI))"""
        )
        page.goto(self.live_server_url + "/atlas/city/")
        start = page.evaluate("performance.timeOrigin")
        scripts = page.locator('script[src$="swagger-ui-bundle.js"]')
        expect(scripts).to_have_count(0)
        for visit in range(2):
            page.emulate_media(color_scheme="dark" if not visit else "light")
            page.get_by_role("link", name="API reference", exact=True).click()
            expect(page.locator("mf-swagger .swagger-ui .info")).to_have_count(1)
            expect(page.locator("html.dark-mode")).to_have_count(0 if visit else 1)
            expect(scripts).to_have_count(1)
            self.assertEqual(page.evaluate("performance.timeOrigin"), start)
            with page.expect_response(
                self.live_server_url + self.root + "population/"
            ) as submitted:
                self.execute_population()
            self.assertEqual(submitted.value.status, 200)
            self.assertIn("x-csrftoken", submitted.value.request.headers)
            expect(page.locator(".live-responses-table")).to_contain_text("Finland")
            self.assertNotIn(
                "x-csrftoken", page.locator("mf-swagger").inner_text().lower()
            )
            if not visit:
                page.get_by_role("link", name="Cities", exact=True).click()
                expect(page.locator("mf-swagger")).to_have_count(0)
                expect(page.locator("html.dark-mode")).to_have_count(0)
        country = page.locator(".opblock-get")
        country.get_by_role("button", name="Find country codes").click()
        country.get_by_role("button", name="Try it out").click()
        country.get_by_role("button", name="Execute", exact=True).click()
        expect(country.locator(".live-responses-table")).to_contain_text("Finland")
        self.assertEqual(page.evaluate("window.violations"), [])
        self.assertEqual(sum(req.url.endswith("schema.json") for req in requests), 2)
        self.assertEqual(sum(req.method == "POST" for req in requests), 2)
        for req in requests:
            self.assertTrue(req.url.startswith(self.live_server_url + "/"), req.url)
            if req.method == "GET":
                self.assertFalse("x-csrftoken" in req.headers, req.url)

    def test_external_and_out_of_scope_servers_receive_no_django_token(self):
        page = self.page
        schema = page.request.get(
            self.live_server_url + self.root + "schema.json"
        ).json()
        page.route("**/schema.json", lambda route: route.fulfill(json=schema))
        for server in (
            "https://outside.invalid/atlas/api",
            self.live_server_url + "/atlas/api-other",
        ):
            schema["servers"] = [{"url": server}]
            url = server + "/population/"
            page.route(
                url,
                lambda route: route.fulfill(
                    json={},
                    headers={"access-control-allow-origin": self.live_server_url},
                ),
            )
            page.goto(self.live_server_url + self.root)
            with page.expect_request(
                lambda req: req.url == url and req.method == "POST"
            ) as sent:
                self.execute_population()
            self.assertFalse("x-csrftoken" in sent.value.headers, url)

    def test_a_write_cannot_redirect_the_token_to_another_endpoint(self):
        page = self.page
        followed = []
        page.route(
            "**/outside/",
            lambda route: followed.append(route.request) or route.fulfill(json={}),
        )
        page.route(
            "**/population/",
            lambda route: route.fulfill(status=307, headers={"Location": "/outside/"}),
        )
        page.goto(self.live_server_url + self.root)
        with page.expect_event(
            "requestfailed", predicate=lambda req: req.url.endswith("/population/")
        ):
            self.execute_population()
        self.assertFalse(followed)

    def test_unavailable_schema_keeps_the_site_navigation(self):
        self.page.route(
            "**/schema.json", lambda route: route.fulfill(status=503, body="Offline")
        )
        self.page.goto(self.live_server_url + self.root)
        alert = self.page.locator("mf-swagger > [role=alert]")
        expect(alert).to_be_visible()
        expect(alert.get_by_role("link")).to_have_attribute(
            "href", self.root + "schema.json"
        )
        self.page.get_by_role("link", name="Cities", exact=True).click()
        expect(self.page).to_have_url(self.live_server_url + "/atlas/city/")


class WidgetsFormTests(BrowserTestCase):
    def fill_required_fields(self):
        self.page.locator("input[name=char]").fill("Sample")
        self.page.get_by_role("textbox", name="Email").fill("alex@example.org")
        self.page.locator("input[type=password]").fill("test")
        self.page.get_by_role("checkbox", name="Boolean", exact=True).click()

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_help_link_opens_without_checking_the_box(self):
        self.page.context.route(
            "https://docs.djangoproject.com/**",
            lambda route: route.fulfill(body="Docs"),
        )
        self.page.goto(self.live_server_url + "/forms/")
        checkbox = self.page.get_by_role("checkbox", name="Boolean", exact=True)
        link = self.page.get_by_role("link", name="BooleanField reference")
        expect(checkbox).to_have_accessible_description(
            "Required checkbox. BooleanField reference"
        )
        checkbox.focus()
        self.page.keyboard.press("Tab")
        expect(link).to_be_focused()
        with self.page.expect_popup() as opened:
            self.page.keyboard.press("Enter")
        self.assertEqual(opened.value.url, link.get_attribute("href"))
        opened.value.close()
        expect(checkbox).not_to_be_checked()

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_group_keeps_its_link_when_the_error_clears(self):
        field = WidgetsForm.base_fields["checkboxes"]
        limit = MaxLengthValidator(1, "Choose one country.")
        self.enterContext(patch.object(field, "validators", [limit]))
        self.enterContext(patch.object(field, "help_text", "See the list."))
        self.enterContext(
            patch.dict(
                field.widget.attrs,
                {
                    "help-link": "/atlas/country/",
                    "help-link-label": "Countries <em>&</em> regions",
                },
            )
        )
        self.page.goto(self.live_server_url + "/forms/")
        self.fill_required_fields()
        group = self.page.get_by_role("group", name="Checkboxes", exact=True)
        link = group.get_by_role("link", name="Countries <em>&</em> regions")
        france = group.get_by_role("checkbox", name="France")
        france.click()
        self.page.get_by_role("button", name="Save", exact=True).click()
        expect(group.get_by_role("alert")).to_have_text("Choose one country.")
        expect(link).to_be_visible()
        france.click()
        expect(group.get_by_role("alert")).to_have_count(0)
        expect(group).to_have_accessible_description(
            "See the list. Countries <em>&</em> regions"
        )
        expect(link).to_be_visible()

    @override_settings(USE_TZ=True, TIME_ZONE="UTC")
    def test_picker_shortcuts_use_djangos_day_and_clock(self):
        page = self.page
        page.context.new_cdp_session(page).send(
            "Emulation.setTimezoneOverride", {"timezoneId": "America/Los_Angeles"}
        )
        page.clock.set_fixed_time("2026-01-01T00:05:00Z")
        page.goto(self.live_server_url + "/forms/")
        self.fill_required_fields()
        start = page.locator("material-datetime-field[name=date_time]")
        day = page.locator("material-date-field[name=split_0]")
        clock = page.locator("material-time-field[name=split_1]")
        for field in (start, clock):
            expect(field.get_by_role("textbox")).to_have_accessible_description(
                "Time zone UTC"
            )
        for field in (day, page.locator("material-date-field[name=date]")):
            field.get_by_role("button", name="Open calendar").click()
            field.get_by_role("button", name="Today", exact=True).click()
            expect(field).to_have_js_property("value", "2026-01-01")
        for field, button, previous in (
            (start, "Open date and time picker", "2025-12-10 16:00:00"),
            (clock, "Open time picker", "16:00"),
        ):
            field.get_by_role("textbox").fill(previous)
            field.get_by_role("textbox").press("Tab")
            field.get_by_role("button", name=button).click()
            field.get_by_role("button", name="Now", exact=True).click()
            ok = field.get_by_role("button", name="OK", exact=True)
            ok.click()
            expect(ok).not_to_be_visible()
        page.get_by_role("button", name="Save", exact=True).click()
        data = json.loads(page.locator("main pre").text_content())
        self.assertEqual(data["date"], "2026-01-01")
        self.assertEqual(data["date_time"], "2026-01-01T00:05:00Z")
        self.assertEqual(data["split"], data["date_time"])

    @override_settings(USE_TZ=True, TIME_ZONE="UTC")
    def test_localized_shortcuts_fit_the_mobile_dialog(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 700})
        page.context.add_cookies(
            [
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": "fr",
                    "url": self.live_server_url,
                }
            ]
        )
        page.clock.set_fixed_time("2026-09-13T01:05:00Z")
        page.goto(self.live_server_url + "/forms/")
        field = page.locator("material-datetime-field[name=date_time]")
        field.get_by_role(
            "button", name="Ouvrir le sélecteur de date et d'heure"
        ).click()
        field.get_by_role("button", name="Aujourd’hui", exact=True).click()
        field.get_by_role("button", name="Choisir une heure").click()
        now = field.get_by_role("button", name="Maintenant")
        ok = field.get_by_role("button", name="OK", exact=True)
        expect(now).to_be_visible()
        self.assertEqual(now.bounding_box()["y"], ok.bounding_box()["y"])
        now.click()
        ok.click()
        expect(field.get_by_role("textbox")).to_have_value("13/09/2026 01:05:00")

    @override_settings(USE_TZ=True, TIME_ZONE="America/New_York")
    def test_django_validates_skipped_and_repeated_hours(self):
        page = self.page
        page.context.new_cdp_session(page).send(
            "Emulation.setTimezoneOverride", {"timezoneId": "America/New_York"}
        )
        page.goto(self.live_server_url + "/forms/")
        self.fill_required_fields()
        field = page.locator("material-datetime-field[name=date_time]")
        textbox = field.get_by_role("textbox")
        expect(textbox).to_have_accessible_description("")
        save = page.get_by_role("button", name="Save", exact=True)
        for value in ("2026-03-08 02:30:00", "2026-11-01 01:30:00"):
            textbox.fill(value)
            textbox.press("Tab")
            expect(field).to_have_js_property("value", value.replace(" ", "T")[:16])
            save.click()
            expect(field).to_have_attribute("error-text", re.compile(value))
            expect(textbox).to_have_value(value)
            page.locator("input[type=password]").fill("test")
        textbox.fill("2026-11-01 02:30:00")
        textbox.press("Tab")
        save.click()
        data = json.loads(page.locator("main pre").text_content())
        self.assertEqual(data["date_time"], "2026-11-01T02:30:00-05:00")

    def test_nested_date_and_time_controls_survive_a_validation_error(self):
        class PeriodWidget(forms.MultiWidget):
            def decompress(self, value):
                return value or (None, None)

        class PeriodField(forms.MultiValueField):
            def compress(self, data_list):
                start, end = data_list
                if start >= end:
                    raise forms.ValidationError("End must follow start.")
                return [start.date(), end.date()]

        period = PeriodField(
            fields=(forms.SplitDateTimeField(), forms.SplitDateTimeField()),
            widget=PeriodWidget(
                {"start": forms.SplitDateTimeWidget, "end": forms.SplitDateTimeWidget}
            ),
            label="Booking",
        )
        with patch.dict(WidgetsForm.base_fields, split=period):
            self.page.set_viewport_size({"width": 320, "height": 844})
            self.page.goto(self.live_server_url + "/forms/")
            self.fill_required_fields()
            booking = self.page.get_by_role("group", name="Booking")
            for name, time in (("Start", "10:15"), ("End", "09:15")):
                part = booking.get_by_role("group", name=name)
                part.get_by_role("textbox", name=name).fill("2026-12-29")
                part.get_by_role("textbox", name="Time").fill(time)
                part.get_by_role("textbox", name="Time").press("Tab")
            self.assertTrue(booking.evaluate("el => el.scrollWidth <= el.clientWidth"))
            save = self.page.get_by_role("button", name="Save", exact=True)
            save.click()
            expect(
                booking.get_by_text("End must follow start.", exact=True)
            ).to_have_count(1)
            expect(booking.locator("material-time-field").first).to_have_js_property(
                "value", "10:15"
            )
            booking.get_by_role("textbox", name="End").fill("2026-12-30")
            self.page.locator("input[type=password]").fill("test")
            save.click()
            data = json.loads(self.page.locator("main pre").text_content())
            self.assertEqual(data["split"], ["2026-12-29", "2026-12-30"])

    def test_duration_validates_units_and_posts_one_value(self):
        self.page.goto(self.live_server_url + "/forms/")
        self.fill_required_fields()
        duration = self.page.get_by_role("group", name="Duration")
        duration.get_by_role("textbox", name="Hours").fill("27")
        seconds = duration.get_by_role("textbox", name="Seconds")
        seconds.fill("bad")
        save = self.page.get_by_role("button", name="Save", exact=True)
        save.click()
        expect(seconds).to_have_attribute("aria-invalid", "true")
        seconds.fill("4.012345")
        save.click()
        data = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(data["duration"], "P1DT03H00M04.012345S")

    def test_rich_text_survives_validation_and_posts_the_updated_block(self):
        self.page.goto(self.live_server_url + "/forms/")
        self.fill_required_fields()
        slug = self.page.get_by_role("textbox", name="Slug")
        slug.fill("invalid slug")
        field = self.page.locator("material-rich-text")
        editor = field.get_by_role("textbox", name="Html")
        toolbar = field.get_by_role("toolbar")
        editor.fill("Schedule")
        editor.select_text()
        editor.press("Shift+Tab")
        expect(toolbar.get_by_role("button", name="Paragraph")).to_be_focused()
        self.page.keyboard.press("ArrowRight")
        self.page.keyboard.press("ArrowRight")
        self.page.keyboard.press("Enter")
        expect(editor.locator("h2")).to_have_text("Schedule")
        expect(editor).to_be_focused()

        editor.select_text()
        toolbar.get_by_role("button", name="Insert link").click()
        url = field.get_by_role("textbox", name="Link URL")
        expect(url).to_be_focused()
        url.fill("https://example.org/schedule")
        field.get_by_role("checkbox", name="Open in a new tab").click()
        field.get_by_role("button", name="Apply link").click()
        save = self.page.get_by_role("button", name="Save", exact=True)
        save.click()
        expect(slug).to_have_attribute("aria-invalid", "true")
        link = editor.locator("h2 a")
        expect(link).to_have_text("Schedule")
        expect(link).to_have_attribute("target", "_blank")
        expect(link).to_have_attribute("rel", "noopener noreferrer")

        editor.select_text()
        toolbar.get_by_role("button", name="Block quote").click()
        expect(editor.locator("blockquote a")).to_have_text("Schedule")
        slug.fill("schedule")
        self.page.locator("input[type=password]").fill("test")
        save.click()
        html = json.loads(self.page.locator("main pre").text_content())["html"]
        self.assertIn('<blockquote><a href="https://example.org/schedule"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener noreferrer"', html)

    def test_rich_text_toolbar_uses_the_page_language(self):
        self.page.context.add_cookies(
            [
                {
                    "url": self.live_server_url,
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": "ru",
                }
            ]
        )
        self.page.goto(self.live_server_url + "/forms/")
        field = self.page.locator("material-rich-text")
        expect(field.get_by_role("button", name="Заголовок 1")).to_be_visible()
        field.get_by_role("button", name="Вставить ссылку").click()
        expect(
            field.get_by_role("checkbox", name="Открыть в новой вкладке")
        ).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(field.get_by_role("textbox", name="Html")).to_be_focused()

    def test_slug_stops_at_manual_edits_and_survives_validation(self):
        self.page.goto(self.live_server_url + "/forms/")
        text = self.page.locator("input[name=char]")
        slug = self.page.get_by_role("textbox", name="Slug")
        text.fill("  Алматы, Café — 東京 2026!  ")
        expect(slug).to_have_value("алматы-café-東京-2026")
        slug.fill("")
        self.fill_required_fields()
        expect(slug).to_have_value("")
        slug.fill("custom slug")
        self.page.get_by_role("button", name="Save", exact=True).click()
        expect(slug).to_have_attribute("aria-invalid", "true")
        text.fill("Changed title")
        expect(slug).to_have_value("custom slug")
        slug.fill("custom-slug")
        self.page.locator("input[type=password]").fill("test")
        self.page.get_by_role("button", name="Save", exact=True).click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(result["slug"], "custom-slug")

    def test_slider_can_be_corrected_after_validation(self):
        volume = WidgetsForm.base_fields["volume"]
        validators = [*volume.validators, MinValueValidator(5)]
        self.enterContext(patch.object(volume, "validators", validators))
        self.page.goto(self.live_server_url + "/forms/")
        self.fill_required_fields()
        slider = self.page.get_by_role("slider", name="Volume")
        save = self.page.get_by_role("button", name="Save", exact=True)
        expect(slider).to_have_attribute("aria-valuenow", "40")
        slider.press("Home")
        save.click()

        expect(slider).to_have_accessible_description(
            "Ensure this value is greater than or equal to 5."
        )
        expect(slider).to_have_attribute("aria-valuenow", "0")
        expect(slider).to_have_attribute("aria-invalid", "true")

        slider.press("ArrowRight")
        expect(slider).to_have_attribute("aria-valuenow", "5")
        self.page.locator("input[type=password]").fill("test")
        save.click()
        data = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(data["volume"], 5)
        self.assertNotIn("password", data)

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_custom_rating_template_survives_validation_and_submits(self):
        page = self.page
        page.goto(self.live_server_url + "/forms/")
        group = page.get_by_role("group", name="Rating", exact=True)
        expect(group.get_by_role("radio")).to_have_count(5)
        expect(group.get_by_role("radio", name="4 stars")).to_be_checked()
        group.get_by_role("radio", name="2 stars").click()
        group.get_by_role("radio", name="2 stars").press("ArrowRight")
        three = group.get_by_role("radio", name="3 stars")
        expect(three).to_be_checked()
        expect(three).to_have_css("opacity", "0")
        self.fill_required_fields()
        page.locator("input[name=slug]").fill("bad slug")
        save = page.get_by_role("button", name="Save", exact=True)
        save.click()
        expect(page.locator("input[name=slug]")).to_have_attribute(
            "aria-invalid", "true"
        )
        expect(three).to_be_checked()
        page.locator("input[name=slug]").fill("good-slug")
        page.locator("input[type=password]").fill("test")
        save.click()
        result = json.loads(page.locator("main pre").text_content())
        self.assertEqual(result["rating"], 3)

    def test_impossible_date_keeps_all_three_selections(self):
        self.page.goto(self.live_server_url + "/forms/")
        field = self.page.get_by_role("group", name="Select date", exact=True)
        parts = {"Month": "February", "Day": "31", "Year": str(date.today().year)}
        for label, value in parts.items():
            field.get_by_role("combobox", name=label).click()
            self.page.get_by_role("option", name=value, exact=True).click()

        self.fill_required_fields()
        self.page.get_by_role("button", name="Save", exact=True).click()

        expect(field.get_by_role("alert")).to_have_text("Enter a valid date.")
        for label, value in parts.items():
            box = field.get_by_role("combobox", name=label)
            expect(box).to_have_text(value)
            expect(box).to_have_attribute("aria-invalid", "true")

    def test_checkbox_groups_submit_together(self):
        self.page.goto(self.live_server_url + "/forms/")
        field = self.page.get_by_role("group", name="Checkboxes", exact=True)
        asia = field.get_by_role("group", name="Asia")
        europe = field.get_by_role("group", name="Europe")
        expect(asia.get_by_role("checkbox", name="Kazakhstan")).to_be_checked()
        europe.get_by_role("checkbox", name="France").click()
        values = field.evaluate(
            "field => new FormData(field.form).getAll('checkboxes')"
        )
        self.assertEqual(values, ["kz", "fr"])


class ProfileFormTests(BrowserTestCase):
    def test_closed_sections_are_one_group_and_name_their_fields(self):
        self.page.goto(self.live_server_url + "/forms/profile/")
        first, second = self.page.locator("details.mf-fieldset").all()
        names = second.get_by_text("Name, Phone", exact=True)
        expect(names).to_be_visible()
        gap = """([a, b]) => b.getBoundingClientRect().top
            - a.getBoundingClientRect().bottom"""
        handles = [first.element_handle(), second.element_handle()]
        self.assertEqual(self.page.evaluate(gap, handles), 2)
        expect(first).to_have_css("border-radius", "16px 16px 4px 4px")
        expect(second).to_have_css("border-radius", "4px 4px 16px 16px")
        second.locator("summary").click()
        expect(names).to_be_hidden()
        expect(second).to_have_css("border-radius", "16px")
        expect(second.get_by_label("Phone")).to_be_visible()

    def test_menu_navigation_picks_up_a_new_component_bundle(self):
        self.page.goto(self.live_server_url + "/forms/")
        # The open tab still has the previous, unversioned scripts.
        with self.settings(STORAGES=demo_settings.STORAGES):
            with self.page.expect_request("**/material.min.js?v=*"):
                self.page.locator(
                    'material-navigation-item[href="/forms/profile/"]'
                ).click()
            title = self.page.get_by_text("Festival teams", exact=True)
            expect(title).to_be_visible()
            heading = self.page.locator("summary", has_text="Contact details")
            for name in ("font-size", "font-weight"):
                value = heading.evaluate(
                    "(el, name) => getComputedStyle(el).getPropertyValue(name)", name
                )
                expect(title).to_have_css(name, value)

    def test_team_choices_survive_validation_and_can_be_moved_from_the_keyboard(self):
        teams = ProfileForm.base_fields["teams"]
        limit = MaxLengthValidator(2, "Choose up to two teams.")
        self.enterContext(patch.object(teams, "validators", [limit]))
        self.page.goto(self.live_server_url + "/forms/profile/")
        field = self.page.get_by_role("group", name="Festival teams")
        expect(field).to_have_accessible_description(teams.help_text)
        available = field.get_by_role("listbox", name="Available")
        chosen = field.get_by_role("listbox", name="Chosen")
        save = self.page.get_by_role("button", name="Save", exact=True)
        field.get_by_role("searchbox", name="Filter Available").fill("Stage")
        available.press("ArrowDown")
        available.press("Enter")
        expect(chosen.get_by_role("option", name="Stage crew")).to_be_visible()
        save.click()
        expect(field).to_have_attribute("aria-invalid", "true")
        expect(field).to_have_accessible_description("Choose up to two teams.")
        expect(chosen.get_by_role("option")).to_have_count(3)
        field.get_by_role("searchbox", name="Filter Chosen").fill("desk")
        chosen.press("ArrowDown")
        chosen.press("Enter")
        expect(field).to_have_accessible_description(teams.help_text)
        save.click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(result["teams"], ["artists", "stage"])

    def test_translated_team_lists_stack_and_allow_clearing_on_a_phone(self):
        self.page.set_viewport_size({"width": 360, "height": 760})
        self.page.context.add_cookies(
            [
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": "ru",
                    "url": self.live_server_url,
                }
            ]
        )
        self.page.goto(self.live_server_url + "/forms/profile/")
        field = self.page.get_by_role("group", name="Festival teams")
        available = field.get_by_role("listbox", name="Доступные").bounding_box()
        chosen = field.get_by_role("listbox", name="Выбранные").bounding_box()
        self.assertGreater(chosen["y"], available["y"] + available["height"])
        self.assertLessEqual(chosen["x"] + chosen["width"], 360)
        field.get_by_role("button", name="Убрать все").click()
        self.page.get_by_role("button", name="Сохранить", exact=True).click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(result["teams"], [])

    def test_closed_section_reveals_first_invalid_field_and_submits_edits(self):
        self.page.goto(self.live_server_url + "/forms/profile/")
        heading = self.page.locator("summary", has_text="Contact details")
        email = self.page.get_by_role("textbox", name="Email", exact=True)
        city = self.page.get_by_role("textbox", name="City")
        save = self.page.get_by_role("button", name="Save", exact=True)
        expect(email).not_to_be_visible()
        heading.press("Space")
        email.fill("")
        city.fill("")
        self.page.get_by_role("radio", name="Mail", exact=True).click()
        heading.press("Enter")
        expect(email).not_to_be_visible()
        save.click()
        expect(email).to_be_focused()
        expect(email).to_be_in_viewport()
        email.fill("sam@example.org")
        city.fill("Boston")
        heading.click()
        expect(city).not_to_be_visible()
        save.click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(result["email"], "sam@example.org")
        self.assertEqual(result["preferred_contact"], "mail")
        self.assertEqual(result["address"]["city"], "Boston")

    def test_print_includes_collapsed_fields_without_expanding_on_screen(self):
        self.page.goto(self.live_server_url + "/forms/profile/")
        zip_code = self.page.get_by_role("textbox", name="ZIP code")
        expect(zip_code).not_to_be_visible()
        self.page.emulate_media(media="print")
        expect(zip_code).to_be_visible()
        self.page.emulate_media(media="screen")
        expect(zip_code).not_to_be_visible()

    def test_nested_error_focuses_the_field_and_keeps_both_edits(self):
        self.page.goto(self.live_server_url + "/forms/")
        self.page.locator('material-navigation-item[href="/forms/profile/"]').click()
        heading = self.page.locator("summary", has_text="Contact details")
        heading.click()
        first_name = self.page.get_by_role("textbox", name="First name")
        address = self.page.get_by_role("group", name="US mailing address")
        city = address.get_by_role("textbox", name="City")
        zip_code = address.get_by_role("textbox", name="ZIP code")
        expect(zip_code).to_have_value("02139")
        self.page.set_viewport_size({"width": 390, "height": 740})
        first_name.fill("Jo")
        city.fill("Boston")
        zip_code.fill("021")
        heading.click()
        expect(zip_code).not_to_be_visible()
        self.page.get_by_role("button", name="Save", exact=True).click()

        expect(zip_code).to_have_attribute("aria-invalid", "true")
        expect(zip_code).to_be_focused()
        expect(zip_code).to_be_in_viewport()
        expect(zip_code).to_have_value("021")
        expect(first_name).to_have_value("Jo")
        expect(city).to_have_value("Boston")

        zip_code.fill("02108")
        self.page.get_by_role("button", name="Save", exact=True).click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(result["first_name"], "Jo")
        self.assertEqual(result["address"]["city"], "Boston")
        self.page.get_by_role("link", name="One more time").click()
        expect(first_name).to_have_value("Sam")
        heading.click()
        expect(zip_code).to_have_value("02139")


class QuestionnaireTests(BrowserTestCase):
    def test_contact_motion_only_runs_on_add_and_remove(self):
        self.page.emulate_media(reduced_motion="no-preference")
        self.page.add_init_script("""
            window.rowAnimations = [];
            addEventListener("animationstart", event => {
                if (event.animationName.startsWith("mf-row-")) rowAnimations.push(event.animationName);
            });
        """)
        self.page.goto(self.live_server_url + "/forms/questionnaire/")
        add = self.page.get_by_role("button", name="Add Emergency contacts")
        total = self.page.locator('[name="formset-contacts-TOTAL_FORMS"]')
        expect(total).to_have_value("1")
        self.assertEqual(self.page.evaluate("rowAnimations"), [])
        if self.page.evaluate(
            "!!document.startViewTransition && CSS.supports('view-transition-name: match-element')"
        ):
            add.click()
            self.page.wait_for_function("rowAnimations.includes('mf-row-enter')")
            expect(total).to_have_value("2")
            self.page.get_by_role("button", name="Remove Emergency contacts 2").click()
            self.page.wait_for_function("rowAnimations.includes('mf-row-exit')")
            expect(total).to_have_value("1")
            self.assertEqual(
                self.page.evaluate("rowAnimations.splice(0)"),
                ["mf-row-enter", "mf-row-exit"],
            )

        self.page.emulate_media(reduced_motion="reduce")
        add.click()
        expect(total).to_have_value("2")
        self.page.get_by_role("button", name="Remove Emergency contacts 2").click()
        expect(total).to_have_value("1")
        self.assertEqual(self.page.evaluate("rowAnimations"), [])

    def test_empty_contacts_can_be_removed_without_submitting(self):
        self.page.goto(self.live_server_url + "/forms/questionnaire/")
        self.page.get_by_role("textbox", name="Full name").fill("Alex")
        self.page.get_by_role("textbox", name="Email").fill("alex@example.org")
        self.page.get_by_role("checkbox", name="Stage crew").click()
        add = self.page.get_by_role("button", name="Add Emergency contacts")
        add.click()
        add.click()
        last = self.page.get_by_role("group", name="Emergency contacts 3")
        last.get_by_role("textbox", name="Name").fill("Sam")
        last.get_by_role("textbox", name="Phone").fill("123")
        posts = []
        self.page.on(
            "request", lambda req: posts.append(req) if req.method == "POST" else None
        )
        status = self.page.locator("[data-formset=formset-contacts] > [role=status]")
        for number in (2, 1):
            remove = self.page.get_by_role(
                "button", name=f"Remove Emergency contacts {number}"
            )
            remove.press("Enter")
            expect(remove).to_be_focused()
            expect(status).to_have_text(f"Removed: Emergency contacts {number}")
        expect(
            self.page.locator('[name="formset-contacts-TOTAL_FORMS"]')
        ).to_have_value("1")
        expect(self.page.locator("#id_formset-contacts-0-name")).to_have_attribute(
            "name", "formset-contacts-0-name"
        )
        self.assertFalse(posts)
        self.page.get_by_role("button", name="Save", exact=True).click()
        data = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(data["contacts"], [{"name": "Sam", "phone": "123"}])

    def test_one_choice_after_a_required_group_error_allows_resubmission(self):
        self.page.goto(self.live_server_url + "/forms/questionnaire/")
        self.page.get_by_role("textbox", name="Full name").fill("Alex")
        self.page.get_by_role("textbox", name="Email").fill("alex@example.org")
        self.page.get_by_role("button", name="Add Emergency contacts").click()
        save = self.page.get_by_role("button", name="Save", exact=True)
        save.click()

        roles = self.page.get_by_role("group", name="Volunteer roles")
        expect(roles.get_by_role("alert")).to_have_text("This field is required.")
        roles.get_by_role("checkbox", name="Stage crew").click()
        expect(roles.get_by_role("alert")).to_have_count(0)
        expect(roles).not_to_have_attribute("aria-invalid", "true")
        save.click()

        data = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(data["roles"], ["stage"])
        self.assertEqual(data["contacts"], [])

    def test_checkbox_order_and_submission(self):
        self.page.goto(self.live_server_url + "/forms/questionnaire/")
        roles = self.page.get_by_role("group", name="Volunteer roles")
        boxes = roles.get_by_role("checkbox")
        boxes.first.focus()
        self.page.keyboard.press("Space")
        for index in range(1, 7):
            self.page.keyboard.press("Tab")
            expect(boxes.nth(index)).to_be_focused()
        self.page.keyboard.press("Space")
        values = roles.evaluate("field => new FormData(field.form).getAll('roles')")
        self.assertEqual(values, ["welcome", "cleanup"])
        self.page.get_by_role("button", name="Add Emergency contacts").click()
        expect(
            self.page.get_by_role("group", name="Emergency contacts 2")
        ).to_be_visible()

    def test_checkbox_columns_follow_field_width_and_zoom(self):
        def check_rows(group, columns):
            positions = group.locator("material-checkbox").evaluate_all(
                "boxes => boxes.map(box => [box.offsetTop, box.offsetLeft])"
            )
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(len({left for top, left in positions}), columns)

        self.page.goto(self.live_server_url + "/forms/questionnaire/")
        roles = self.page.get_by_role("group", name="Volunteer roles")
        equipment = self.page.get_by_role("group", name="Equipment you can bring")
        expect(roles.get_by_role("checkbox")).to_have_count(7)
        check_rows(roles, 3)
        check_rows(equipment, 2)

        roles.evaluate("field => field.style.maxWidth = '500px'")
        check_rows(roles, 2)
        self.page.evaluate("document.documentElement.style.fontSize = '110%'")
        check_rows(roles, 1)

        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.reload()
        expect(equipment.get_by_role("checkbox")).to_have_count(5)
        check_rows(equipment, 1)
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth"), 390
        )


class OrderFormTests(BrowserTestCase):
    def test_tabular_order_keeps_edits_and_totals_after_an_error(self):
        self.page.set_viewport_size({"width": 1440, "height": 920})
        self.page.goto(self.live_server_url + "/forms/order-table/")
        main = self.page.locator("main")
        table = main.get_by_role("table", name="Items")
        total = main.get_by_role("textbox", name="Total")
        save = main.get_by_role("button", name="Save", exact=True)
        expect(table.get_by_role("columnheader", name="Product")).to_have_count(1)
        expect(total).to_have_value("363.00")

        main.get_by_role("button", name="Add Items").click()
        product = table.get_by_role("textbox", name="Product 5")
        expect(product).to_be_focused()
        product.fill("Stage riser")
        expect(total).to_have_value("373.00")
        status = main.locator(".mf-fieldset[data-formset] > [role=status]")
        expect(status).to_have_text("")
        table.get_by_role("button", name="Remove Items 2").press("Enter")
        expect(status).to_have_text("Removed: Items 2")
        expect(table.get_by_role("button", name="Undo Items 2")).to_be_focused()
        expect(total).to_have_value("325.00")
        quantity = table.get_by_role("textbox", name="Quantity 5")
        quantity.fill("0")
        save.click()
        expect(quantity).to_have_accessible_description(
            "Ensure this value is greater than or equal to 1."
        )
        expect(total).to_have_value("315.00")
        table.get_by_role("button", name="Undo Items 2").click()
        expect(status).to_have_text("Restored: Items 2")
        expect(total).to_have_value("363.00")
        table.get_by_role("button", name="Remove Items 2").click()
        quantity.fill("2")
        expect(total).to_have_value("335.00")

        first = table.get_by_role("textbox", name="Product 1")
        table.get_by_role("button", name="Drag handle Items 5").drag_to(first)
        expect(first).to_have_value("Stage riser")
        save.click()
        data = json.loads(main.locator("pre").text_content())
        self.assertEqual(data["total"], "335.00")
        self.assertEqual(len(data["items"]), 4)
        self.assertEqual(data["items"][0]["product"], "Stage riser")
        self.assertEqual(data["items"][0]["quantity"], 2)
        self.assertEqual(
            data["deleted_items"],
            [{"product": "Folding table, 180 cm", "price": "8.00", "quantity": 6}],
        )

    def test_tabular_fields_fit_on_small_screens(self):
        table = self.page.get_by_role("table", name="Items")
        price = table.get_by_role("textbox", name="Price 1")
        for width in (1440, 950, 390, 320):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 920})
                self.page.goto(self.live_server_url + "/forms/order-table/")
                price.fill("123456.78")
                self.assertTrue(
                    price.evaluate("el => el.scrollWidth <= el.clientWidth")
                )
                self.assertTrue(
                    table.evaluate(
                        "el => el.scrollWidth <= el.parentElement.clientWidth"
                    )
                )
                self.assertLessEqual(
                    self.page.evaluate("document.documentElement.scrollWidth"), width
                )

    def test_counter_follows_rows_removed_and_reinserted_without_add(self):
        self.page.goto(self.live_server_url + "/forms/")
        script = self.page.locator('script[src$="/total-counter.js"]')
        expect(script).to_have_count(0)
        with self.page.expect_request("**/forms/order/") as visit:
            self.page.locator('material-navigation-item[href="/forms/order/"]').click()
        self.assertIn("hx-boosted", visit.value.headers)
        expect(script).to_have_count(1)
        total = self.page.get_by_role("textbox", name="Total")
        expect(total).to_have_value("20.00")

        row = self.page.get_by_role("group", name="Items 2").evaluate_handle(
            "row => { row.remove(); return row; }"
        )
        expect(total).to_have_value("10.00")
        self.page.locator(".mf-forms").evaluate("(rows, row) => rows.append(row)", row)
        expect(total).to_have_value("20.00")

        self.page.locator('material-navigation-item[label="Widgets"]').click()
        expect(total).to_have_count(0)
        self.page.locator('material-navigation-item[href="/forms/order/"]').click()
        expect(total).to_have_value("20.00")
        expect(script).to_have_count(1)

    def test_row_totals_are_ready_before_the_order_total(self):
        subtotal = forms.DecimalField(
            widget=TotalCounterWidget(expression="price*quantity", round=2)
        )
        with (
            patch.dict(ItemForm.base_fields, subtotal=subtotal),
            patch.dict(
                OrderForm.base_fields["total"].widget.attrs,
                expression="sum(items.subtotal)",
            ),
        ):
            self.page.goto(self.live_server_url + "/forms/order/")
        total = self.page.get_by_role("textbox", name="Total", exact=True)
        expect(total).to_have_value("20.00")
        row = self.page.get_by_role("group", name="Items 1")
        row.get_by_role("textbox", name="Quantity").fill("4")
        expect(row.get_by_role("textbox", name="Subtotal")).to_have_value("40.00")
        expect(total).to_have_value("50.00")

    def test_total_tracks_added_edited_and_deleted_rows(self):
        self.page.goto(self.live_server_url + "/forms/order/")
        total = self.page.get_by_role("textbox", name="Total")
        expect(total).to_have_value("20.00")

        self.page.get_by_role("button", name="Add Items").click()
        row = self.page.get_by_role("group", name="Items 3")
        expect(total).to_have_value("30.00")

        row.get_by_role("textbox", name="Quantity").fill("3")
        expect(total).to_have_value("50.00")
        row.get_by_role("button", name="Remove Items 3").click()
        expect(total).to_have_value("20.00")
        row.get_by_role("button", name="Undo Items 3").click()
        expect(total).to_have_value("50.00")


class AutocompleteTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def test_reopened_country_list_stays_by_the_field_as_results_shrink(self):
        page = self.page
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(self.live_server_url + "/atlas/sea/add/")
        picker = page.locator("#id_basin_countries")
        field = picker.get_by_role("combobox")
        popup = picker.get_by_role("listbox")
        options = popup.get_by_role("option")
        field.click()
        expect(options).to_have_count(25)
        for index in range(12):
            options.nth(index).click()
        field.press("Escape")
        field.click()
        expect(options).to_have_count(25)
        field.press_sequentially("russ")
        expect(options).to_have_count(1)
        expect(options.first).to_have_accessible_name("Russia")
        self.assertIsNone(field.get_attribute("aria-activedescendant"))
        field.press("ArrowDown")
        expect(field).to_have_attribute("aria-activedescendant", "opt-0")
        anchor = picker.locator(".field").bounding_box()
        box = popup.bounding_box()
        gap = max(
            anchor["y"] - box["y"] - box["height"],
            box["y"] - anchor["y"] - anchor["height"],
        )
        self.assertAlmostEqual(gap, 4, delta=1)
        field.press("Space")
        expect(picker.get_by_role("button", name="Remove Russia")).to_be_visible()
        expect(field).to_have_value("")
        self.assertEqual(len(picker.evaluate("el => el.values")), 13)
        field.fill("russ")
        expect(options).to_have_count(1)
        field.press("Space")
        expect(picker.get_by_role("button", name="Remove Russia")).to_have_count(0)
        self.assertEqual(len(picker.evaluate("el => el.values")), 12)

    def test_clearing_a_country_restores_the_first_page_and_scrolling_appends(self):
        self.page.goto(self.live_server_url + "/forms/signup/")
        self.page.get_by_role("tab", name="Addresses").click()
        card = self.page.get_by_role("group", name="Addresses 1")
        picker = card.locator("material-autocomplete")
        country = picker.get_by_role("combobox")
        country.fill("Russ")
        picker.get_by_role("option", name="Russia", exact=True).click()
        expect(country).to_have_value("Russia")
        picker.get_by_role("button", name="Clear selection").click()
        expect(country).to_have_value("")
        country.click()
        popup = picker.get_by_role("listbox")
        options = popup.get_by_role("option")
        expect(options).to_have_count(25)
        expect(options.first).to_have_text("Afghanistan")
        with self.page.expect_request(
            "**/?_autocomplete=formset-addresses-0-country&q=&page=2"
        ):
            popup.hover()
            self.page.mouse.wheel(0, 1200)
        expect(options).to_have_count(50)
        self.assertGreater(popup.evaluate("list => list.scrollTop"), 0)
        with self.page.expect_response("**/?_options=formset-addresses-0-city&value=*"):
            popup.get_by_role("option", name="Canada", exact=True).click()
        card.get_by_role("combobox", name="City 1").click()
        self.page.get_by_role("option", name="Vancouver", exact=True).click()
        self.page.get_by_role("button", name="Save", exact=True).click()
        addresses = json.loads(self.page.locator("main pre").text_content())[
            "addresses"
        ]
        self.assertEqual(addresses[0]["country"], "Canada")
        self.assertEqual(addresses[0]["city"], "Vancouver")

    def test_keyboard_crosses_page_boundary_without_losing_selected_chips(self):
        self.page.goto(self.live_server_url + "/atlas/sea/add/")
        picker = self.page.locator("main material-autocomplete")
        field = picker.get_by_role("combobox", name="Basin countries")
        field.click()
        options = picker.get_by_role("listbox").get_by_role("option")
        expect(options).to_have_count(25)
        options.nth(2).click()
        for _ in range(25):
            field.press("ArrowDown")
        expect(options).to_have_count(50)
        expect(field).to_have_attribute("aria-activedescendant", "opt-25")
        field.press("Enter")
        field.fill("Russ")
        expect(options).to_have_count(1)
        expect(options.first).to_have_accessible_name("Russia")
        expect(picker.get_by_role("button", name="Remove Algeria")).to_be_visible()
        expect(picker.get_by_role("button", name="Remove Bulgaria")).to_be_visible()
        values = picker.evaluate(
            "el => new FormData(el.closest('form')).getAll(el.name)"
        )
        self.assertEqual(len(set(values)), 2)


class RelatedLookupTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def setUp(self):
        Country.objects.create(code="A,B", name="Aland")
        Country.objects.create(code="A+B", name="Aland")
        super().setUp()

    def test_lookup_ids_errors_selection_and_cancel(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/sea/add/")
        actions = page.locator(".mf-relation > material-icon-button")
        lookup = page.get_by_role("menuitem", name="Select", exact=True)
        sheet = page.locator("#mf-related")
        codes = sheet.get_by_role("textbox", name="Code")
        select = sheet.get_by_role("button", name="Select", exact=True)
        field = page.locator("#id_basin_countries")
        values = "el => new FormData(el.closest('form')).getAll(el.name)"
        actions.click()
        lookup.click()
        codes.fill("GR, XXX")
        select.click()
        expect(codes).to_have_attribute("aria-invalid", "true")
        self.assertEqual(field.evaluate(values), [])
        codes.fill("GR, TR\nGR")
        select.click()
        expect(sheet).to_have_count(0)
        self.assertEqual(field.evaluate(values), ["GR", "TR"])
        expect(field.get_by_role("button", name="Remove Greece")).to_be_visible()
        actions.click()
        lookup.click()
        expect(codes).to_have_value("GR, TR")
        sheet.get_by_role("button", name="Clear selection").click()
        sheet.get_by_role("button", name="Cancel").click()
        expect(sheet).to_have_count(0)
        self.assertEqual(field.evaluate(values), ["GR", "TR"])
        actions.click()
        lookup.click()
        sheet.get_by_role("button", name="Clear selection").click()
        select.click()
        expect(sheet).to_have_count(0)
        self.assertEqual(field.evaluate(values), [])

    def test_lookup_keeps_checks_across_pages_and_search(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/sea/add/")
        page.locator(".mf-relation > material-icon-button").click()
        page.get_by_role("menuitem", name="Select", exact=True).click()
        sheet = page.locator("#mf-related")
        first = sheet.get_by_role("checkbox", name=re.compile("^Afghanistan"))
        first.click()
        sheet.get_by_role("button", name="Next page").click()
        expect(first).to_have_count(0)
        second = sheet.locator("[data-choice]").first
        code = second.get_attribute("value")
        second.click()
        sheet.get_by_role("button", name="Previous page").click()
        expect(first).to_be_checked()
        sheet.locator('[name="_search"] input').fill(".dk")
        sheet.get_by_role("button", name="Search", exact=True).click()
        sheet.get_by_role("checkbox", name=re.compile("^Denmark")).click()
        sheet.get_by_role("button", name="Select", exact=True).click()
        expect(sheet).to_have_count(0)
        field = page.locator("#id_basin_countries")
        self.assertEqual(field.evaluate("el => el.values"), ["AF", code, "DK"])

    def test_lookup_preserves_literal_keys_from_the_list(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/sea/add/")
        page.locator(".mf-relation > material-icon-button").click()
        page.get_by_role("menuitem", name="Select", exact=True).click()
        sheet = page.locator("#mf-related")
        sheet.get_by_role("checkbox", name="Aland · A,B").click()
        sheet.get_by_role("button", name="Select", exact=True).click()
        expect(sheet).to_have_count(0)
        self.assertEqual(
            page.locator("#id_basin_countries").evaluate("el => el.values"), ["A,B"]
        )

    def test_lookup_single_relation(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 680})
        page.goto(self.live_server_url + "/atlas/city/add/")
        page.locator(".mf-relation > material-icon-button").click()
        page.get_by_role("menuitem", name="Select", exact=True).click()
        sheet = page.locator("#mf-related")
        sheet.locator("summary").click()
        sheet.get_by_role("combobox", name="Continent").click()
        sheet.get_by_role("option", name="Africa", exact=True).click()
        sheet.get_by_role("button", name="Filter", exact=True).click()
        expect(
            sheet.get_by_role("radio", name=re.compile("^Afghanistan"))
        ).to_have_count(0)
        expect(sheet.locator('th[data-column="name"]')).to_be_visible()
        expect(sheet.locator('th[data-column="independence_day"]')).to_be_hidden()
        sheet.get_by_role("radio", name=re.compile("^Algeria")).click()
        sheet.get_by_role("button", name="Select", exact=True).click()
        expect(sheet).to_have_count(0)
        country = page.locator("#id_country")
        expect(country.get_by_role("combobox")).to_contain_text("Algeria")
        self.assertTrue(country.evaluate("el => el.matches(':focus-within')"))

    def test_search_then_select_and_save_a_city(self):
        page = self.page
        url = self.live_server_url + "/atlas/city/2177/"
        page.goto(url + "change/")
        page.locator(".mf-relation > material-icon-button").click()
        page.get_by_role("menuitem", name="Select", exact=True).click()
        sheet = page.locator("#mf-related")
        sheet.get_by_role("searchbox").fill("Russ")
        sheet.get_by_role("button", name="Search", exact=True).click()
        sheet.get_by_role("radio", name=re.compile("^Russia")).click()
        sheet.get_by_role("button", name="Select", exact=True).click()
        expect(sheet).to_have_count(0)
        expect(page.locator("#id_country").get_by_role("combobox")).to_have_value(
            "Russia"
        )
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page).to_have_url(url + "detail/")
        expect(page.get_by_role("heading", level=1)).to_have_text("Aalst, Russia")


class RelatedPageTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def test_related_sheet_keeps_the_draft_in_place(self):
        page = self.page
        page.emulate_media(reduced_motion="no-preference")
        page.add_init_script("""
            window.openings = 0;
            addEventListener("materialSheetOpen", ({target}) => {
                if (target.id === "mf-related") openings++;
            });
        """)
        page.set_viewport_size({"width": 390, "height": 520})
        page.goto(self.live_server_url + "/atlas/sea/7/change/")
        actions = page.locator(".mf-relation > material-icon-button")
        add = page.get_by_role("menuitem", name="Add", exact=True)
        related = page.locator("#mf-related")
        sheet = related.get_by_role("dialog", name="New country")
        actions.click()
        top = page.evaluate("scrollY")
        self.assertGreater(top, 0)
        add.click()
        expect(sheet).to_be_visible()
        sheet.evaluate(
            "el => Promise.allSettled(el.getAnimations().map(a => a.finished))"
        )
        box = sheet.bounding_box()
        self.assertGreater(box["x"], 0)
        self.assertEqual(box["x"] + box["width"], 390)
        self.assertEqual(page.evaluate("scrollY"), top)
        # Submit the empty form to exercise server-side validation.
        related.locator("form").evaluate("form => form.noValidate = true")
        related.get_by_role("button", name="Save").click()
        expect(related.locator('[name="code"] input')).to_have_attribute(
            "aria-invalid", "true"
        )
        self.assertEqual(page.evaluate("openings"), 1)
        page.keyboard.press("Escape")
        expect(related).to_have_count(0)
        self.assertEqual(page.evaluate("scrollY"), top)

        page.emulate_media(reduced_motion="reduce")
        actions.click()
        add.click()
        expect(sheet).to_have_css("transition-duration", "0s")
        related.get_by_role("button", name="Back").click()
        expect(related).to_have_count(0)

    def test_rename_one_selected_country_keeps_the_other_chips(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/sea/7/change/")
        countries = page.locator("main material-autocomplete")
        values = "el => new FormData(el.closest('form')).getAll(el.name)"
        original = countries.evaluate(values)
        self.assertEqual(len(original), 2)
        search = countries.get_by_role("combobox")
        search.click()
        expect(countries.get_by_role("option")).to_have_count(25)
        search.press("Escape")
        page.locator(".mf-relation > material-icon-button").click()
        page.get_by_role("menuitem", name=re.compile("Change.*Greece")).click()
        related = page.locator("#mf-related")
        related.locator('[name="name"] input').fill("Hellas")
        related.get_by_role("button", name="Save").click()
        expect(related).to_have_count(0)
        expect(countries.get_by_role("button", name="Remove Hellas")).to_be_visible()
        expect(countries.get_by_role("button", name="Remove Turkey")).to_be_visible()
        self.assertEqual(countries.evaluate(values), original)
        with page.expect_response("**/?_autocomplete=basin_countries&q="):
            search.click()

    def test_add_correct_and_delete_without_leaving_the_draft(self):
        page = self.page
        url = self.live_server_url + "/atlas/city/add/"
        page.goto(url)
        name = page.locator("#id_name input")
        name.fill("Draft city")
        actions = page.locator(".mf-relation > material-icon-button")
        actions.click()
        page.get_by_role("menuitem", name="Add", exact=True).click()
        related = page.locator("#mf-related")
        expect(related.get_by_role("dialog")).to_be_visible()
        expect(name).to_be_visible()
        name.evaluate("el => el.focus()")
        expect(name).not_to_be_focused()
        expect(page).to_have_url(url)
        self.assertEqual(len(page.context.pages), 1)
        code = related.locator('[name="code"] input')
        code.fill("DK")
        related.locator('[name="name"] input').fill("New country")
        related.get_by_role("combobox", name="Continent").click()
        related.get_by_role("option", name="Asia", exact=True).click()
        save = related.get_by_role("button", name="Save")
        save.click()
        expect(code).to_have_attribute("aria-invalid", "true")
        code.fill("XYZ")
        save.click()
        expect(related).to_have_count(0)
        expect(name).to_have_value("Draft city")
        country = page.locator("#id_country")
        expect(country.get_by_role("combobox")).to_contain_text("New country")
        self.assertTrue(country.evaluate("el => el.matches(':focus-within')"))
        actions.click()
        page.get_by_role("menuitem", name="Delete").click()
        related.get_by_role("button", name="Delete").click()
        expect(related).to_have_count(0)
        expect(country).to_have_js_property("value", "")
        expect(page.get_by_role("button", name="Save", exact=True)).to_be_enabled()

    def test_return_to_second_row_with_files_after_cancel_and_rename(self):
        from demo.crud.atlas.viewset import CityViewset
        from material.forms import ModelForm

        class Destination(forms.Form):
            country = forms.ModelChoiceField(
                Country.objects.all(),
                widget=AjaxModelSelect(lookups=["name__istartswith"]),
            )

        class Itinerary(ModelForm):
            file = forms.FileField()
            stops = FormSetField(forms.formset_factory(Destination, extra=2))

            class Meta:
                model = City
                fields = ["name"]

        self.enterContext(
            patch.object(CityViewset, "get_create_form_class", return_value=Itinerary)
        )
        self.enterContext(
            patch.object(CityViewset, "form_related_fields", ("stops.country",))
        )
        page = self.page
        page.set_viewport_size({"width": 390, "height": 520})
        page.goto(self.live_server_url + "/atlas/city/add/")
        file = page.locator("input[type=file]")
        file.set_input_files(
            {"name": "route.txt", "mimeType": "text/plain", "buffer": b"route"}
        )
        fields = page.locator(".mf-relation").get_by_role("combobox")
        for index, country in enumerate(("France", "Denmark")):
            fields.nth(index).fill(country)
            page.get_by_role("option", name=country, exact=True).click()
        actions = page.locator(".mf-relation > material-icon-button").nth(1)
        related = page.locator("#mf-related")
        for cancel in (True, False):
            actions.click()
            page.get_by_role("menuitem", name="Change").click()
            related.locator('[name="name"] input').fill("Renamed")
            related.get_by_role("button", name="Cancel" if cancel else "Save").click()
            expect(related).to_have_count(0)
            expect(fields.first).to_have_value("France")
            expect(fields.nth(1)).to_have_value("Denmark" if cancel else "Renamed")
            expect(fields.nth(1)).to_be_focused()
            self.assertEqual(file.evaluate("el => el.files[0].name"), "route.txt")


class SignupFormTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def test_first_invalid_tab_stays_open_until_its_fields_are_valid(self):
        layout = Layout(
            Tabs(
                FieldSet("Account", "username"),
                FieldSet("Name", "first_name", "last_name"),
            ),
            "date_of_birth",
            "emails",
            "addresses",
        )
        self.enterContext(patch.object(SignupForm, "layout", layout))
        page = self.page
        page.goto(self.live_server_url + "/forms/signup/")
        username = page.get_by_role("textbox", name="Username")
        first_name = page.get_by_role("textbox", name="First name")
        save = page.get_by_role("button", name="Save", exact=True)
        username.fill("")
        page.get_by_role("tab", name="Name").click()
        first_name.fill("")
        save.click()
        expect(username).to_be_focused()
        username.fill("sam.rivera")
        save.click()
        expect(first_name).to_be_focused()

    def test_print_includes_both_formsets(self):
        page = self.page
        page.goto(self.live_server_url + "/forms/signup/")
        page.emulate_media(media="print")
        expect(page.get_by_role("tablist")).to_be_hidden()
        expect(page.get_by_role("textbox", name="Email 1")).to_be_visible()
        expect(page.get_by_role("textbox", name="Postal code 1")).to_be_visible()

    def test_tabs_in_new_rows_stay_independent_after_renumbering(self):
        layout = Layout(Tabs("email", "description"))
        self.enterContext(patch.object(EmailForm, "layout", layout, create=True))
        page = self.page
        page.goto(self.live_server_url + "/forms/signup/")
        page.get_by_role("button", name="Add Emails").click()
        row = page.get_by_role("group", name="Emails 3")
        row.get_by_role("tab", name="Description").click()
        row.get_by_role("textbox", name="Description 3").fill("Work")
        page.get_by_role("button", name="Remove Emails 2").click()
        row = page.get_by_role("group", name="Emails 2")
        expect(row.get_by_role("textbox", name="Description 2")).to_have_value("Work")
        row.get_by_role("tab", name="Email").click()
        expect(row.get_by_role("textbox", name="Email 2")).to_be_visible()
        expect(page.get_by_role("textbox", name="Email 1")).to_be_visible()

    def test_keyboard_switch_and_native_validation_reveal_the_invalid_field(self):
        page = self.page
        page.goto(self.live_server_url + "/forms/signup/")
        email = page.get_by_role("textbox", name="Email 1")
        email.fill("sam@")
        emails = page.get_by_role("tab", name="Emails")
        addresses = page.get_by_role("tab", name="Addresses")
        emails.press("ArrowRight")
        expect(addresses).to_be_focused()
        expect(email).to_be_visible()
        addresses.press("Space")
        expect(page.get_by_role("tabpanel", name="Addresses")).to_be_visible()
        expect(email).to_be_hidden()
        page.get_by_role("button", name="Save", exact=True).click()
        expect(emails).to_have_attribute("aria-selected", "true")
        expect(email).to_be_focused()
        expect(email).to_have_value("sam@")

    def test_slug_sources_stay_with_added_and_renumbered_rows(self):
        class Contact(EmailForm):
            slug = forms.SlugField(
                widget=SlugInput("description", "email"), max_length=10
            )

        emails = SignupForm.base_composite_fields["emails"].formset_class
        self.enterContext(patch.object(emails, "form", Contact))
        self.page.goto(self.live_server_url + "/forms/")
        self.page.locator('material-navigation-item[href="/forms/signup/"]').click()
        self.page.get_by_role("button", name="Add Emails").click()
        self.page.get_by_role("textbox", name="Description 3").fill("Café 北")
        self.page.get_by_role("textbox", name="Email 3").fill("alex@example.org")
        expect(self.page.get_by_role("textbox", name="Slug 3")).to_have_value(
            "cafe-alexe"
        )
        self.page.get_by_role("button", name="Remove Emails 2").click()
        description = self.page.get_by_role("textbox", name="Description 2")
        expect(description).to_have_value("Café 北")
        description.fill("Team work")
        expect(self.page.get_by_role("textbox", name="Slug 2")).to_have_value(
            "team-work"
        )
        expect(self.page.get_by_role("textbox", name="Slug 1")).to_have_value("")

    def test_country_change_ignores_late_options_and_only_resets_its_city(self):
        field = SignupAddressForm.base_fields["city"]
        self.enterContext(patch.object(field, "help_text", "See also"))
        self.enterContext(
            patch.dict(
                field.widget.attrs,
                {
                    "help-link": "/atlas/city/",
                    "help-link-label": "All cities",
                },
            )
        )
        self.page.goto(self.live_server_url + "/forms/signup/")
        self.page.get_by_role("tab", name="Addresses").click()
        first = self.page.get_by_role("group", name="Addresses 1")
        country = first.get_by_role("combobox", name="Country 1")
        city = first.get_by_role("combobox", name="City 1")
        other = self.page.get_by_role("combobox", name="City 2")
        expect(city).to_have_text("Chicago")
        expect(other).to_have_text("Toronto")

        # Hold the first response until after a city in France is selected.
        pending = []
        options = "**/?_options=formset-addresses-0-city&value=*"
        self.page.route(options, pending.append, times=1)
        country.fill("Ger")
        with self.page.expect_request(options):
            self.page.get_by_role("option", name="Germany").click()
        expect(city).to_have_text("")
        country.fill("Fran")
        with self.page.expect_response(options):
            self.page.get_by_role("option", name="France", exact=True).click()
        city.click()
        paris = self.page.get_by_role("option", name="Paris", exact=True)
        paris.click()
        expect(city).to_have_text("Paris")
        expect(first.get_by_role("link", name="All cities")).to_be_visible()
        route = pending.pop()
        with self.page.expect_request_finished(lambda req: req == route.request):
            route.fulfill(response=route.fetch())
        city.click()
        expect(paris).to_be_visible()
        expect(self.page.get_by_role("option", name="Berlin")).to_have_count(0)
        self.page.keyboard.press("Escape")
        first.locator("material-autocomplete").get_by_role(
            "button", name="Clear selection"
        ).click()
        expect(city).to_have_text("")
        expect(first.locator("material-select material-option")).to_have_count(0)
        expect(first.get_by_role("link", name="All cities")).to_be_visible()
        expect(other).to_have_text("Toronto")

    def test_file_and_nested_formset_move_with_their_row(self):
        class Note(forms.Form):
            text = forms.CharField()

        class EmailWithNotes(EmailForm):
            attachment = forms.FileField(required=False)
            notes = FormSetField(forms.formset_factory(Note, can_order=True, extra=2))

        emails = SignupForm.base_composite_fields["emails"].formset_class
        self.enterContext(patch.object(emails, "form", EmailWithNotes))
        self.page.emulate_media(reduced_motion="reduce")
        self.page.goto(self.live_server_url + "/forms/signup/")
        row = self.page.get_by_role("group", name="Emails 2", exact=True)
        row.get_by_role("textbox", name="Email 2").fill("work@example.org")
        row.locator("input[type=file]").set_input_files(
            {"name": "sample.txt", "mimeType": "text/plain", "buffer": b"sample"}
        )
        row.get_by_role("textbox", name="Text 1").fill("First")
        row.get_by_role("textbox", name="Text 2").fill("Second")
        row.get_by_role("button", name="Drag handle Notes 1").press("ArrowDown")
        row.get_by_role("button", name="Drag handle Emails 2").press("ArrowUp")
        self.page.get_by_role("button", name="Save", exact=True).click()
        first = json.loads(self.page.locator("main pre").text_content())["emails"][0]
        self.assertEqual(first["email"], "work@example.org")
        self.assertEqual(first["attachment"], "sample.txt")
        self.assertEqual(first["notes"], [{"text": "Second"}, {"text": "First"}])

    def test_drag_across_card_rows_and_retry_after_a_validation_error(self):
        self.page.set_viewport_size({"width": 1360, "height": 1820})
        self.page.goto(self.live_server_url + "/forms/signup/")
        addresses = self.page.get_by_role("tab", name="Addresses")
        emails = self.page.get_by_role("tab", name="Emails")
        addresses.click()
        self.page.get_by_role("button", name="Add Addresses").click()
        first = self.page.get_by_role("button", name="Drag handle Addresses 1")
        last = self.page.get_by_role("button", name="Drag handle Addresses 3")
        country = self.page.get_by_role("combobox", name="Country 3")
        with self.page.expect_request(
            "**/?_autocomplete=formset-addresses-2-country&q=US"
        ):
            country.fill("US")
        with self.page.expect_response("**/?_options=formset-addresses-2-city&value=*"):
            self.page.get_by_role("option", name="United States of America").click()
        self.page.get_by_role("combobox", name="City 3").click()
        self.page.get_by_role("option", name="New York", exact=True).click()
        self.page.get_by_role("textbox", name="Street address 3").fill("8 Broad St")
        self.page.get_by_role("textbox", name="State or province 3").fill("NY")
        self.page.get_by_role("textbox", name="Postal code 3").fill("100")

        last.drag_to(first)
        expect(first).to_be_focused()
        city = self.page.get_by_role("combobox", name="City 1")
        expect(city).to_have_text("New York")
        emails.click()
        save = self.page.get_by_role("button", name="Save", exact=True)
        save.click()
        zip_code = self.page.get_by_role("textbox", name="Postal code 1")
        expect(zip_code).to_have_accessible_description(
            "Enter a ZIP code like 02139 or 02139-1234."
        )
        expect(city).to_have_text("New York")
        expect(self.page.get_by_role("combobox", name="Country 1")).to_have_value(
            "United States of America"
        )
        expect(addresses).to_have_attribute("aria-selected", "true")
        expect(emails).to_have_attribute("aria-selected", "false")
        expect(self.page.get_by_role("tabpanel", name="Addresses")).to_be_visible()
        emails.click()
        expect(self.page.get_by_role("textbox", name="Email 1")).to_have_value(
            "sam@example.org"
        )
        addresses.click()
        zip_code.fill("10005")
        save.click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(
            [row["city"] for row in result["addresses"]],
            ["New York", "Chicago", "Toronto"],
        )
        self.assertNotIn("ORDER", result["addresses"][0])

    def test_move_with_keyboard_and_menu_then_remove_an_earlier_extra(self):
        self.page.goto(self.live_server_url + "/forms/signup/")
        self.page.get_by_role("button", name="Add Emails").click()
        self.page.get_by_role("textbox", name="Email 3").fill("work@example.org")
        self.page.get_by_role("button", name="Drag handle Emails 3").press("ArrowUp")
        handle = self.page.get_by_role("button", name="Drag handle Emails 2")
        expect(handle).to_be_focused()
        handle.click()
        self.page.get_by_role("menuitem", name="Move up").click()
        expect(
            self.page.get_by_role("button", name="Drag handle Emails 1")
        ).to_be_focused()
        expect(
            self.page.get_by_role("group", name="Emails", exact=True).get_by_role(
                "status"
            )
        ).to_have_text("Emails 1 / 3")

        self.page.get_by_role("button", name="Remove Emails 3").click()
        self.page.get_by_role("button", name="Remove Emails 2").click()
        self.page.get_by_role("button", name="Undo Emails 2").click()
        self.page.get_by_role("button", name="Save", exact=True).click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(
            [row["email"] for row in result["emails"]],
            ["work@example.org", "sam@example.org"],
        )
        self.assertNotIn("deleted_emails", result)

    def test_escape_cancels_a_drag(self):
        self.page.goto(self.live_server_url + "/forms/signup/")
        self.page.get_by_role("button", name="Drag handle Emails 1").hover()
        self.page.mouse.down()
        self.page.get_by_role("button", name="Drag handle Emails 2").hover()
        expect(self.page.locator("[data-drop]")).to_have_count(1)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("[data-drop], [data-dragging]")).to_have_count(0)
        self.page.mouse.up()
        expect(self.page.get_by_role("textbox", name="Email 1")).to_have_value(
            "sam@example.org"
        )
        expect(
            self.page.locator("material-menu-item", has_text="Move down")
        ).to_have_count(0)

    def test_formsets_keep_independent_rows_after_a_duplicate_email(self):
        self.page.goto(self.live_server_url + "/forms/")
        self.page.locator('material-navigation-item[href="/forms/signup/"]').click()
        email_tab = self.page.get_by_role("tab", name="Emails")
        address_tab = self.page.get_by_role("tab", name="Addresses")
        emails = self.page.get_by_role("group", name="Emails", exact=True)
        addresses = self.page.get_by_role("group", name="Addresses", exact=True)
        email_count = emails.locator('[name="formset-emails-TOTAL_FORMS"]')
        address_count = addresses.locator('[name="formset-addresses-TOTAL_FORMS"]')
        city = addresses.get_by_role("combobox", name="City 1")
        address_tab.click()
        city.click()
        self.page.get_by_role("option", name="New York", exact=True).click()
        email_tab.click()
        emails.get_by_role("button", name="Add Emails").click()
        emails.get_by_role("textbox", name="Email 3").fill("SAM@example.org")
        emails.get_by_role("button", name="Remove Emails 2").click()
        address_tab.click()
        expect(city).to_have_text("New York")
        expect(address_count).to_have_value("2")

        addresses.get_by_role("button", name="Add Addresses").click()
        expect(address_count).to_have_value("3")
        addresses.get_by_role("button", name="Remove Addresses 3").click()
        expect(address_count).to_have_value("2")
        email_tab.click()
        expect(email_count).to_have_value("2")
        duplicate = emails.get_by_role("textbox", name="Email 2")
        expect(duplicate).to_have_value("SAM@example.org")

        save = self.page.get_by_role("button", name="Save", exact=True)
        address_tab.click()
        save.click()
        expect(emails.get_by_role("alert")).to_have_text(
            "Enter each email address only once."
        )
        expect(email_tab).to_have_attribute("aria-selected", "true")
        expect(duplicate).to_have_value("SAM@example.org")
        emails.get_by_role("button", name="Remove Emails 2").click()
        address_tab.click()
        expect(city).to_have_text("New York")
        save.click()
        result = json.loads(self.page.locator("main pre").text_content())
        self.assertEqual(
            result["emails"], [{"email": "sam@example.org", "description": "Personal"}]
        )
        self.assertEqual(
            [row["city"] for row in result["addresses"]], ["New York", "Toronto"]
        )

    def test_address_cards_fit_the_form_width(self):
        cards = self.page.locator("main material-card")
        for width, rows in ((1360, 1), (950, 2), (390, 2)):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.page.goto(self.live_server_url + "/forms/signup/")
                self.page.get_by_role("tab", name="Addresses").click()
                expect(cards).to_have_count(2)
                expect(cards.last).to_be_visible()
                tops = cards.evaluate_all("cards => cards.map(card => card.offsetTop)")
                self.assertEqual(len(set(tops)), rows)
                row = cards.first.locator(".mf-formset-row")
                fields = row.locator(".mf-form").bounding_box()
                remove = row.get_by_role(
                    "button", name="Remove Addresses 1"
                ).bounding_box()
                handle = row.get_by_role(
                    "button", name="Drag handle Addresses 1"
                ).bounding_box()
                self.assertEqual(fields["width"], row.bounding_box()["width"])
                self.assertLessEqual(remove["y"] + remove["height"], fields["y"])
                self.assertEqual(handle["y"], remove["y"])
                self.assertLessEqual(
                    self.page.evaluate("document.documentElement.scrollWidth"), width
                )


class AgendaFormTests(BrowserTestCase):
    def choose_save_action(self, name):
        save = self.page.locator("main header material-split-button")
        save.get_by_role("button", name="More options").click()
        save.get_by_role("menuitem", name=name).click()

    @patch.object(AgendaViewset, "form_save_actions", ())
    def test_plain_header_save_validates_and_submits_the_same_form(self):
        root = self.live_server_url + "/forms/agenda/"
        self.page.goto(root + "add/")
        main = self.page.locator("main")
        top = main.locator("header").get_by_role("button", name="Save", exact=True)
        meeting = main.get_by_role("textbox", name="Meeting")
        top.click()
        expect(meeting).to_be_focused()
        meeting.fill("Budget review")
        bottom = main.locator("form").get_by_role("button", name="Save", exact=True)
        pending = []
        self.page.route(root + "add/", pending.append, times=1)
        with self.page.expect_request(root + "add/"):
            top.click()
        expect(top).to_be_disabled()
        expect(bottom).to_be_disabled()
        pending.pop().abort()
        expect(top).to_be_enabled()
        expect(bottom).to_be_enabled()
        top.click()
        expect(self.page).to_have_url(root)
        expect(main.get_by_role("link", name="Budget review")).to_be_visible()

    def test_save_menu_on_a_narrow_screen_with_the_keyboard(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        root = self.live_server_url + "/forms/agenda/"
        self.page.goto(root + "add/")
        main = self.page.locator("main")
        meeting = main.get_by_role("textbox", name="Meeting")
        meeting.fill("Weekly planning")
        save = main.locator("form material-split-button")
        toggle = save.get_by_role("button", name="More options")
        toggle.press("Enter")
        edit = save.get_by_role("menuitem", name="Save and continue editing")
        expect(edit).to_be_focused()
        expect(save.get_by_role("menuitem")).to_have_count(2)
        self.page.keyboard.press("ArrowDown")
        expect(
            save.get_by_role("menuitem", name="Save and add another")
        ).to_be_focused()
        self.page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        expect(self.page).to_have_url(root + "add/")
        toggle.press("Space")
        expect(edit).to_be_focused()
        self.page.keyboard.press("Enter")
        expect(main.get_by_role("heading", level=1)).to_have_text("Weekly planning")
        expect(save.locator("material-menu-item")).to_have_count(3)
        top = main.locator("header material-split-button")
        expect(top.locator("material-menu-item")).to_have_count(3)
        expect(top).to_be_in_viewport()
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth"), 390
        )
        meeting.fill("Weekly review")
        top.get_by_role("button", name="Save", exact=True).press("Enter")
        expect(self.page).to_have_url(root)
        expect(main.get_by_role("link", name="Weekly review")).to_be_visible()

    def test_retry_save_as_new_after_a_topic_error(self):
        root = self.live_server_url + "/forms/agenda/"
        self.page.goto(root + "add/")
        main = self.page.locator("main")
        meeting = main.get_by_role("textbox", name="Meeting")
        meeting.fill("Monday standup")
        for i, title in enumerate(["Schedule", "Blockers"], 1):
            main.get_by_role("button", name="Add Topics").click()
            main.get_by_role("textbox", name=f"Subject {i}").fill(title)
            main.get_by_role("textbox", name=f"Minutes {i}").fill("10")
        self.choose_save_action("Save and continue editing")
        expect(main.get_by_role("heading", level=1)).to_have_text("Monday standup")
        subject = main.get_by_role("textbox", name="Subject 1")
        meeting.fill("Tuesday standup")
        subject.fill("")
        main.get_by_role("button", name="Remove Topics 2").click()
        expect(main.get_by_role("button", name="Undo Topics 2")).to_be_visible()
        self.choose_save_action("Save as new")
        expect(subject).to_have_accessible_description("This field is required.")
        expect(meeting).to_have_value("Tuesday standup")
        expect(main.get_by_role("heading", level=1)).to_have_text("New")
        expect(main.locator('[data-submit-name="_saveasnew"]')).to_have_count(0)
        subject.fill("Priorities")
        main.locator("header").get_by_role("button", name="Save", exact=True).click()
        expect(self.page).to_have_url(root)
        expect(main.get_by_role("link", name="Monday standup")).to_be_visible()
        main.get_by_role("link", name="Tuesday standup").click()
        expect(subject).to_have_value("Priorities")
        expect(main.get_by_role("textbox", name="Subject 2")).to_have_count(0)
        self.page.goto(root)
        main.get_by_role("link", name="Monday standup").click()
        expect(subject).to_have_value("Schedule")
        expect(main.get_by_role("textbox", name="Subject 2")).to_have_value("Blockers")

    def test_save_actions_keep_topics_and_the_return_to_filtered_results(self):
        root = self.live_server_url + "/forms/agenda/"
        listing = root + "?upcoming=on"
        self.page.goto(listing)
        main = self.page.locator("main")
        main.locator("material-fab").click()
        meeting = main.get_by_role("textbox", name="Meeting")
        meeting.fill("Supplier review")
        main.get_by_role("button", name="Add Topics").click()
        subject = main.get_by_role("textbox", name="Subject 1")
        minutes = main.get_by_role("textbox", name="Minutes 1")
        minutes.fill("15")
        self.choose_save_action("Save and continue editing")
        expect(subject).to_have_accessible_description("This field is required.")
        expect(meeting).to_have_value("Supplier review")
        expect(minutes).to_have_value("15")
        subject.fill("Delivery dates")
        self.choose_save_action("Save and continue editing")
        expect(main.get_by_role("heading", level=1)).to_have_text("Supplier review")
        expect(subject).to_have_value("Delivery dates")
        # Both the breadcrumb and "Cancel" keep the filter.
        expect(main.locator(f'[data-list-link][href="{listing}"]')).to_have_count(2)

        meeting.fill("Contract review")
        self.choose_save_action("Save and add another")
        expect(self.page).to_have_url(root + "add/")
        expect(meeting).to_have_value("")
        expect(subject).to_have_count(0)
        meeting.fill("Planning")
        self.choose_save_action("Save and add another")
        expect(meeting).to_have_value("")
        meeting.fill("Weekly update")
        meeting.press("Enter")
        expect(self.page).to_have_url(listing)

    def test_menu_count_in_both_rail_sizes_and_keyboard_navigation(self):
        self.page.goto(self.live_server_url + "/forms/")
        rail = self.page.locator("material-navigation-rail")
        item = rail.locator('material-navigation-item[label="Agendas"]')
        badge = item.locator("material-badge")
        link = item.get_by_role("link")
        expect(item).to_have_attribute("variant", "rail-expanded")
        expect(badge).to_be_visible()
        item_box = item.bounding_box()
        badge_box = badge.bounding_box()
        self.assertAlmostEqual(
            badge_box["x"] + badge_box["width"],
            item_box["x"] + item_box["width"] - 16,
            delta=1,
        )
        count = badge.get_attribute("value")
        expect(link).to_have_accessible_name(f"Agendas {count}")
        rail.get_by_role("button", name="Toggle navigation").click()
        expect(item).to_have_attribute("variant", "rail-collapsed")
        expect(badge).to_be_visible()
        rail.get_by_role("link", name="Widgets", exact=True).press("ArrowDown")
        expect(link).to_be_focused()
        self.page.keyboard.press("Enter")
        expect(self.page).to_have_url(self.live_server_url + "/forms/agenda/")
        expect(link).to_have_attribute("aria-current", "page")
        expect(link).to_have_accessible_name(f"Agendas {count}")

    def test_review_a_meeting_agenda(self):
        root = self.live_server_url + "/forms/agenda/"
        self.page.goto(root + "add/")
        main = self.page.locator("main")
        main.get_by_role("textbox", name="Meeting").fill("Sprint planning")
        main.get_by_role("button", name="Add Topics").click()
        main.get_by_role("textbox", name="Subject 1").fill("Review priorities")
        main.get_by_role("textbox", name="Minutes 1").fill("15")
        self.choose_save_action("Save and continue editing")
        meeting = main.get_by_role("link", name="Sprint planning")
        actions = main.get_by_role("button", name="Actions", exact=True)
        actions.click()
        main.get_by_role("menuitem", name="Request changes").click()
        note = "Leave time to discuss priorities"
        main.get_by_role("textbox", name="Requested changes").fill(note)
        main.get_by_role("button", name="Request changes").click()
        expect(self.page).to_have_url(root)
        expect(main.get_by_text("Changes requested", exact=True)).to_be_visible()
        meeting.click()
        expect(main.get_by_text(note)).to_be_visible()
        for action in ("Reopen review", "Approve agenda"):
            actions.click()
            main.get_by_role("menuitem", name=action).click()
            main.get_by_role("button", name=action).click()
            expect(self.page).to_have_url(root)
            meeting.click()
        expect(
            main.get_by_role("textbox", name="Meeting")
        ).to_have_accessible_description("Approved")

    def test_reschedule_shows_the_new_time_and_a_link_to_the_meeting(self):
        self.page.goto(self.live_server_url + "/forms/agenda/add/")
        main = self.page.locator("main")
        main.get_by_role("textbox", name="Meeting").fill("Spring review")
        main.locator("form").get_by_role("button", name="Save", exact=True).click()
        main.get_by_role("link", name="Spring review").click()
        main.get_by_role("textbox", name="Meeting").fill("Unsaved name")
        main.get_by_role("button", name="Actions", exact=True).click()
        main.get_by_role("menuitem", name="Reschedule meeting").click()
        expect(main.get_by_role("heading", name="Spring review")).to_be_visible()
        start = main.get_by_role("textbox", name="New start time")
        start.fill("2027-04-07 11:30")
        start.press("Tab")
        main.get_by_role("button", name="Reschedule meeting").click()
        expect(main.get_by_role("heading", level=1)).to_have_text("Agendas")
        snackbar = self.page.locator("material-snackbar")
        expect(snackbar).to_be_visible()
        expect(snackbar).to_have_js_property(
            "message", "Meeting rescheduled for April 7, 2027, 11:30 a.m."
        )
        snackbar.get_by_role("button", name="View").click()
        expect(main.get_by_role("textbox", name="Meeting")).to_have_value(
            "Spring review"
        )
        main.get_by_role("button", name="Actions", exact=True).click()
        main.get_by_role("menuitem", name="History").click()
        expect(main.get_by_role("heading", level=1)).to_have_text("History")
        entries = main.locator("material-list-item")
        expect(entries).to_have_count(2)
        expect(entries.first).to_contain_text("Changed starts at")
        expect(entries.first).to_have_attribute("overline", re.compile("admin"))
        main.get_by_role("link", name="Spring review").click()
        expect(main.get_by_role("textbox", name="Meeting")).to_have_value(
            "Spring review"
        )
        self.page.get_by_role("link", name="Atlas", exact=True).click()
        main.get_by_role("link", name=re.compile("Spring review")).click()
        expect(main.get_by_role("textbox", name="Meeting")).to_have_value(
            "Spring review"
        )

    def test_topic_order_is_saved_only_after_a_valid_submission(self):
        self.page.set_viewport_size({"width": 1440, "height": 980})
        self.page.goto(self.live_server_url + "/forms/agenda/add/")
        main = self.page.locator("main")
        main.get_by_role("textbox", name="Meeting").fill("Release planning")
        add = main.get_by_role("button", name="Add Topics")
        total = main.get_by_role("textbox", name="Total minutes")
        topics = [("Review progress", 5), ("Assign owners", 10), ("Set goals", 15)]
        for index, (subject, minutes) in enumerate(topics, 1):
            add.click()
            main.get_by_role("textbox", name=f"Subject {index}").fill(subject)
            main.get_by_role("textbox", name=f"Minutes {index}").fill(str(minutes))
        expect(total).to_have_value("30")
        first = main.get_by_role("textbox", name="Subject 1")
        start = main.get_by_role("button", name="Drag handle Topics 1")
        last = main.get_by_role("button", name="Drag handle Topics 3")
        save = main.locator("form").get_by_role("button", name="Save", exact=True)
        last.drag_to(start)
        save.click()
        expect(main.get_by_role("cell", name="Set goals")).to_be_visible()

        agenda = main.get_by_role("link", name="Release planning")
        agenda.click()
        expect(first).to_have_value("Set goals")
        last.drag_to(start)
        expect(first).to_have_value("Assign owners")
        self.page.reload()
        expect(first).to_have_value("Set goals")

        last.drag_to(start)
        expect(first).to_have_value("Assign owners")
        main.get_by_role("button", name="Remove Topics 2").click()
        expect(total).to_have_value("15")
        third = main.get_by_role("textbox", name="Subject 3")
        third.fill("")
        save.click()
        expect(third).to_have_accessible_description("This field is required.")
        expect(first).to_have_value("Assign owners")
        main.get_by_role("button", name="Undo Topics 2").click()
        expect(total).to_have_value("30")
        third.fill("Confirm dates")
        save.click()
        expect(main.get_by_role("cell", name="Assign owners")).to_be_visible()
        agenda.click()
        expect(first).to_have_value("Assign owners")
        expect(main.get_by_role("textbox", name="Subject 2")).to_have_value("Set goals")
        expect(third).to_have_value("Confirm dates")
        expect(total).to_have_value("30")


class AgendaSelectionTests(BrowserTestCase):
    def setUp(self):
        Agenda.objects.all().update(starts_at=None)
        self.start = (timezone.localtime() + timedelta(days=1)).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        Agenda.objects.create(meeting="Sound check", starts_at=self.start)
        Agenda.objects.create(
            meeting="Doors open", starts_at=self.start + timedelta(hours=1)
        )
        super().setUp()

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_agenda_charts_after_boosted_navigation_and_full_image_export(self):
        page = self.page
        root = self.live_server_url + "/forms/agenda/"
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(
            """window.violations = [];
            addEventListener('securitypolicyviolation', e => violations.push(e.blockedURI))"""
        )
        page.goto(root)
        start = page.evaluate("performance.timeOrigin")
        main = page.locator("main")
        scripts = page.locator('script[src$="dagre.min.js"]')
        expect(scripts).to_have_count(0)
        preview = page.get_by_role("button", name="State diagram", exact=True)
        dialog = page.get_by_role("dialog", name="State diagram")
        for index in range(2):
            main.get_by_role("button", name="Actions", exact=True).click()
            main.get_by_role("menuitem", name="State diagram").click()
            expect(preview).to_be_visible()
            expect(scripts).to_have_count(1)
            self.assertEqual(page.evaluate("performance.timeOrigin"), start)
            if index == 0:
                expect(page).to_have_url(root + "chart/")
                preview.click()
                expect(dialog).to_be_visible()
                page.keyboard.press("Escape")
                expect(preview).to_be_focused()
                main.get_by_role("link", name="Agendas").click()
                main.get_by_role("link", name="Sound check").click()
        expect(page).to_have_url(re.compile(r"/agenda/\d+/chart/$"))
        # The list of states neither shows up before the diagram nor folds up
        page.add_init_script("""window.seen = new Set();
            addEventListener('DOMContentLoaded', function look() {
              const el = document.querySelector('mf-state-chart > details');
              if (el && getComputedStyle(el).visibility === 'visible') seen.add(
                [document.querySelector('material-diagram').hidden, el.offsetTop, el.offsetHeight].join());
              requestAnimationFrame(look);
            })""")
        page.reload()
        expect(preview).to_be_visible()
        page.wait_for_timeout(600)
        self.assertEqual(page.evaluate("seen.size"), 1)
        main.locator("summary").press("Enter")
        expect(main.locator("[data-state]").first).to_be_visible()
        canvas = main.locator("canvas")
        png = canvas.evaluate("el => el.toDataURL().split(',')[1]")
        preview.click()
        expect(dialog).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 760})
        viewer = page.locator("material-diagram")
        zoom = viewer.get_by_role("button", name="Zoom in")
        zoom.click()
        zoom.click()
        self.assertGreater(canvas.bounding_box()["width"], 390)
        with page.expect_download() as capture:
            viewer.get_by_role("button", name="Download PNG").click()
        download = capture.value
        self.assertRegex(download.suggested_filename, r"^agenda-\d+-states\.png$")
        self.assertEqual(download.path().read_bytes(), base64.b64decode(png))
        self.assertEqual(page.evaluate("window.violations"), [])
        self.assertEqual(errors, [])

    def test_reapply_and_clear_repeated_filter_values(self):
        meeting = filters.MultipleChoiceFilter(
            field_name="meeting",
            choices=[("Sound check", "Sound check"), ("Doors open", "Doors open")],
            widget=QueryArrayWidget,
        )
        with patch.dict(AgendaFilterSet.base_filters, meeting=meeting):
            self.page.goto(
                self.live_server_url
                + "/forms/agenda/?meeting[]=Sound+check&meeting[]=Doors+open"
            )
            sheet = self.page.locator("#filter")
            apply = sheet.get_by_role("button", name="Filter", exact=True)
            apply.click()
            self.page.wait_for_url("**starts_at_after=*")
            self.assertEqual(
                parse_qs(urlsplit(self.page.url).query),
                {"meeting": ["Sound check", "Doors open"]},
            )
            select = sheet.get_by_role("combobox")
            expect(select).to_be_visible()
            select.press("Backspace")
            select.press("Backspace")
            apply.click()
            self.page.wait_for_url("**starts_at_before=")
            self.assertEqual(parse_qs(urlsplit(self.page.url).query), {})

    def test_add_edit_and_remove_datetimes_in_one_csv_filter(self):
        class StartsAtFilter(filters.BaseInFilter, filters.DateTimeFilter):
            pass

        when = StartsAtFilter(field_name="starts_at", label="Meeting times")
        with patch.dict(AgendaFilterSet.base_filters, when=when):
            self.page.goto(self.live_server_url + "/forms/agenda/?upcoming=true")
            sheet = self.page.locator("#filter")
            group = sheet.get_by_role("group", name="Meeting times")
            values = group.get_by_role("textbox")
            apply = sheet.get_by_role("button", name="Filter", exact=True)
            values.first.fill(self.start.strftime("%Y-%m-%d 10:00"))
            values.first.press("Tab")
            group.get_by_role("button", name="Add Meeting times").click()
            values.nth(1).fill(self.start.strftime("%Y-%m-%d 11:00"))
            values.nth(1).press("Tab")
            apply.click()
            expect(self.page.locator("tbody tr")).to_have_count(2)
            self.page.wait_for_url("**when=*")
            self.assertEqual(
                parse_qs(urlsplit(self.page.url).query)["when"],
                [self.start.strftime("%Y-%m-%dT10:00,%Y-%m-%dT11:00")],
            )
            group.get_by_role("button", name="Delete Value 1").click()
            expect(values).to_have_count(1)
            apply.click()
            expect(self.page.locator("tbody tr")).to_have_count(1)
            expect(self.page.locator("tbody")).to_contain_text("Doors open")

    def test_csv_range_requires_both_endpoints_and_can_be_cleared(self):
        class StartRange(filters.BaseRangeFilter, filters.DateTimeFilter):
            pass

        with patch.dict(
            AgendaFilterSet.base_filters,
            when=StartRange(field_name="starts_at", label="Period"),
        ):
            self.page.goto(self.live_server_url + "/forms/agenda/?upcoming=on")
            sheet = self.page.locator("#filter")
            group = sheet.get_by_role("group", name="Period")
            start = group.get_by_role("textbox", name="From")
            end = group.get_by_role("textbox", name="To")
            apply = sheet.get_by_role("button", name="Filter", exact=True)
            end.fill(self.start.strftime("%Y-%m-%d 10:30"))
            end.press("Tab")
            expect(start).to_have_js_property("required", True)
            self.assertFalse(
                sheet.locator("form").evaluate("form => form.checkValidity()")
            )
            start.fill(self.start.strftime("%Y-%m-%d 09:30"))
            start.press("Tab")
            apply.click()
            rows = self.page.locator("tbody tr")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("Sound check")
            self.assertEqual(
                parse_qs(urlsplit(self.page.url).query)["when"],
                [self.start.strftime("%Y-%m-%dT09:30,%Y-%m-%dT10:30")],
            )
            for field in (start, end):
                field.fill("")
                field.press("Tab")
            apply.click()
            expect(rows).to_have_count(2)
            self.assertNotIn("when", parse_qs(urlsplit(self.page.url).query))

    def test_choose_move_and_remove_ordering_priorities(self):
        ordering = filters.OrderingFilter(fields=("meeting", "starts_at"))
        with patch.dict(AgendaFilterSet.base_filters, sort=ordering):
            self.page.goto(
                self.live_server_url + "/forms/agenda/?upcoming=on&sort=starts_at"
            )
            sheet = self.page.locator("#filter")
            group = sheet.get_by_role("group", name="Ordering")
            apply = sheet.get_by_role("button", name="Filter", exact=True)
            group.get_by_role("button", name="Add Ordering").click()
            group.get_by_role("combobox", name="Order 2").click()
            sheet.get_by_role("option", name="Meeting", exact=True).click()
            apply.click()
            self.page.wait_for_url("**sort=starts_at%2Cmeeting")
            expect(group.get_by_role("button", name="Clear selection")).to_have_count(0)
            first = self.page.locator("tbody tr").first
            expect(first).to_contain_text("Sound check")
            group.get_by_role("button", name="Move up Order 2").click()
            apply.click()
            self.page.wait_for_url("**sort=meeting%2Cstarts_at")
            expect(first).to_contain_text("Doors open")
            group.get_by_role("button", name="Delete Order 1").click()
            expect(group.get_by_role("button", name="Clear selection")).to_be_visible()
            apply.click()
            self.page.wait_for_url("**sort=starts_at")
            expect(first).to_contain_text("Sound check")

    def test_duration_filter_round_trips_and_clears(self):
        def within(queryset, name, value):
            return queryset.filter(starts_at__lte=self.start + value)

        duration = filters.DurationFilter(label="Time window", method=within)
        with patch.dict(AgendaFilterSet.base_filters, window=duration):
            self.page.goto(self.live_server_url + "/forms/agenda/?upcoming=on")
            sheet = self.page.locator("#filter")
            group = sheet.get_by_role("group", name="Time window")
            apply = sheet.get_by_role("button", name="Filter", exact=True)
            seconds = group.get_by_role("textbox", name="Seconds")
            seconds.fill("0")
            apply.click()
            rows = self.page.locator("tbody tr")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("Sound check")
            group.get_by_role("textbox", name="Days").fill("2")
            seconds.fill("0,000001")
            group.get_by_role("checkbox", name="Negative").click()
            apply.click()
            self.page.wait_for_url("**window=-P2DT0H0M0.000001S")
            expect(seconds).to_have_value("0.000001")
            expect(group.get_by_role("checkbox")).to_be_checked()
            group.get_by_role("textbox", name="Days").fill("")
            seconds.fill("")
            apply.click()
            expect(rows).to_have_count(2)
            self.assertNotIn("window", parse_qs(urlsplit(self.page.url).query))

    def test_filter_meetings_by_start_time(self):
        self.page.goto(self.live_server_url + "/forms/agenda/")
        self.page.locator("[data-toggle=filter]").click()
        sheet = self.page.locator("#filter")
        times = sheet.get_by_role("group", name="Meeting start")
        start = times.get_by_role("textbox", name="From", exact=True)
        end = times.get_by_role("textbox", name="To", exact=True)
        apply = sheet.get_by_role("button", name="Filter", exact=True)
        start.click()
        start.fill(self.start.strftime("%Y-%m-%d 09:30"))
        start.press("Tab")
        end.fill(self.start.strftime("%Y-%m-%d 10:30"))
        end.press("Tab")
        apply.click()
        rows = self.page.locator("tbody tr")
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("Sound check")
        self.assertEqual(
            parse_qs(urlsplit(self.page.url).query),
            {
                "starts_at_after": [self.start.strftime("%Y-%m-%dT09:30")],
                "starts_at_before": [self.start.strftime("%Y-%m-%dT10:30")],
            },
        )
        end.fill("")
        end.press("Tab")
        apply.click()
        expect(rows).to_have_count(2)
        self.assertEqual(
            parse_qs(urlsplit(self.page.url).query),
            {
                "starts_at_after": [self.start.strftime("%Y-%m-%dT09:30")],
            },
        )

    def test_cancel_and_reschedule_all_upcoming_meetings(self):
        listing = self.live_server_url + "/forms/agenda/?upcoming=on"
        self.page.goto(listing)
        main = self.page.locator("main")
        select = main.get_by_role("checkbox", name="Sound check")
        action = main.locator(".mf-bulk").get_by_role("button", name="Reschedule")
        select.click()
        action.click()
        expect(main.locator("form strong")).to_have_text("Sound check")
        main.get_by_role("link", name="Cancel", exact=True).click()
        expect(self.page).to_have_url(listing)
        row = main.get_by_role("row").filter(has_text="Sound check")
        expect(row).to_contain_text("10 a.m.")

        select.click()
        main.locator('[data-select="all"]').click()
        action.click()
        expect(main.locator("form")).to_contain_text("Move 2 meetings")
        new_start = main.get_by_role("textbox", name="New start time")
        new_start.fill(self.start.strftime("%Y-%m-%d 11:30"))
        new_start.press("Tab")
        main.get_by_role("button", name="Reschedule", exact=True).click()
        expect(self.page).to_have_url(listing)
        expect(self.page.locator("material-snackbar")).to_have_js_property(
            "message", "Rescheduled 2 meetings."
        )
        expect(row).to_contain_text("11:30 a.m.")
        expect(main.get_by_role("row").filter(has_text="Doors open")).to_contain_text(
            "12:30 p.m."
        )


class CardForm(ModelFormsetFieldForm):
    children = InlineFormSetField(
        model=TestFormChildModel,
        fields=["address"],
        extra=0,
        min_num=1,
        max_num=2,
        can_delete_extra=False,
    )
    layout = Layout("name", FormSet("children", card_desktop=6))


def show_messages(request):
    messages.info(request, "Imported 18 rows.")
    messages.success(
        request, format_html('Report ready. <a href="{}">View</a>', "/report/")
    )
    messages.warning(request, "Two rows were skipped.")
    return render(request, "material/base_page.html")


def embedded_form(request):
    form = QuestionnaireForm(request.POST or None)
    return render(request, "tests/embedded_form.html", {"form": form})


@never_cache
def report(request, step=None):
    """A staff-only report that progresses without a worker."""
    if not request.user.is_staff:
        return HttpResponseForbidden("Private error page")
    states = [
        ("PENDING", None),
        ("STARTED", 0),
        ("RETRY", None),
        ("PROGRESS", 75),
        ("SUCCESS", None),
    ]
    state, percent = states[step or 0]
    return render(
        request,
        "tests/report.html" if step is None else "tests/report.html#status",
        {
            "state": state,
            "percent": percent,
            "status_url": f"/status/{(step or 0) + 1}/",
            "download": "/reports/download/",
            "lines": range(60),
        },
    )


urlpatterns = [
    path("embedded/", embedded_form),
    path("report/", report),
    path("status/<int:step>/", report),
    path("messages/", show_messages),
    path(
        "edit/<int:pk>/",
        UpdateView.as_view(
            model=TestFormsModel,
            form_class=CardForm,
            template_name="forms/form.html",
            success_url="/edit/{id}/",
        ),
    ),
]


@override_settings(ROOT_URLCONF=__name__, SECURE_CSP=demo_settings.SECURE_CSP)
class EmbeddedFormTests(BrowserTestCase):
    def test_modal_form_keeps_the_host_styles_navigation_and_other_forms(self):
        page = self.page
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""
            localStorage.setItem('mf-zoom', '150');
            localStorage.setItem('theme', 'dark');
        """)
        page.goto(self.live_server_url + "/embedded/")
        expect(page.locator("html")).to_have_css("font-size", "18px")
        expect(page.locator("body")).to_have_css("margin-top", "24px")
        expect(page.locator("body")).to_have_css(
            "background-color", "rgb(237, 244, 236)"
        )
        expect(page.locator("body")).to_have_css("font-family", "Georgia, serif")
        expect(page.get_by_role("link", name="Report")).to_have_css(
            "color", "rgb(150, 38, 112)"
        )
        host = page.locator("form.dark")
        expect(host).to_have_css("color-scheme", "normal")
        host.get_by_role("textbox").first.fill("one")
        self.assertEqual(
            host.evaluate("form => new FormData(form).getAll('tag')"), ["one", "second"]
        )
        expect(host.locator("[data-slug-from]")).to_have_count(1)
        self.assertTrue(page.evaluate("typeof window.htmx === 'undefined'"))

        page.get_by_role("button", name="Register").click()
        dialog = page.get_by_role("dialog")
        expect(dialog.locator(".mf-form").first).to_have_css("display", "grid")
        self.assertGreater(dialog.bounding_box()["width"], 500)
        expect(dialog.locator("legend").first).to_have_css("float", "none")
        expect(dialog.locator("legend").first).to_have_css("font-size", "18px")
        dialog.get_by_role("textbox", name="Full name").fill("Jo Lee")
        dialog.get_by_role("textbox", name="Email").fill("jo@example.org")
        dialog.get_by_role("checkbox", name="Stage crew").click()
        dialog.get_by_role("button", name="Add Emergency contacts").click()
        dialog.get_by_role("textbox", name="Name 2").fill("Alex")
        dialog.get_by_role("textbox", name="Phone 2").fill("123")
        dialog.get_by_role("button", name="Remove Emergency contacts 1").click()
        expect(dialog.get_by_role("textbox", name="Name 1")).to_have_value("Alex")
        with page.expect_request("**/embedded/") as submitted:
            dialog.get_by_role("button", name="Submit").click()
        data = parse_qs(submitted.value.post_data)
        self.assertEqual(data["formset-contacts-TOTAL_FORMS"], ["1"])
        self.assertEqual(data["formset-contacts-0-name"], ["Alex"])
        expect(page.locator("output")).to_have_text("Registered Jo Lee")
        page.get_by_role("link", name="Report").click()
        expect(page).to_have_url(self.live_server_url + "/report/")
        self.assertEqual(errors, [])


@override_settings(ROOT_URLCONF=__name__, INSTALLED_APPS=settings.INSTALLED_APPS)
class TaskStatusTests(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.polls = []
        self.page.clock.install()
        self.page.on("request", self.record_poll)
        self.page.goto(self.live_server_url + "/report/")
        self.status = self.page.locator("main [role=status]")
        expect(self.status).to_have_text("Waiting…")

    def record_poll(self, request):
        path = urlsplit(request.url).path
        if path.startswith("/status/"):
            self.polls.append(request)

    def poll(self):
        expect(self.status.locator("[hx-get][data-htmx-powered]")).to_have_count(1)
        self.page.clock.fast_forward(2100)

    def test_progress_preserves_the_page_and_stops_on_completion(self):
        page = self.page
        draft = page.get_by_role("textbox", name="Draft")
        draft.fill("Unsubmitted notes")
        page.evaluate("window.scrollTo(0, 460)")
        progress = self.status.get_by_role("progressbar")
        expect(progress).to_be_visible()
        self.assertIsNone(progress.get_attribute("aria-valuenow"))
        self.poll()
        expect(progress).to_have_attribute("aria-valuenow", "0")
        self.poll()
        expect(self.status).to_have_text("Retrying…")
        self.poll()
        expect(progress).to_have_attribute("aria-valuenow", "75")
        self.poll()
        expect(self.status).to_contain_text("Task completed.")
        expect(self.status.get_by_role("link", name="View result")).to_have_attribute(
            "href", "/reports/download/"
        )
        expect(progress).to_have_count(0)
        page.clock.fast_forward(5000)
        self.assertEqual(len(self.polls), 4)
        for index, request in enumerate(self.polls, 1):
            self.assertEqual(request.url, self.live_server_url + f"/status/{index}/")
            self.assertIn("hx-request", request.headers)
        expect(draft).to_be_focused()
        expect(draft).to_have_value("Unsubmitted notes")
        self.assertEqual(page.evaluate("scrollY"), 460)
        expect(page).to_have_url(self.live_server_url + "/report/")

    def test_lost_access_stops_polling_without_inserting_the_error_page(self):
        self.page.context.clear_cookies()
        self.poll()
        expect(self.status).to_have_text("Task status unavailable.")
        self.page.clock.fast_forward(5000)
        self.assertEqual(len(self.polls), 1)
        expect(self.page.get_by_text("Private error page")).to_have_count(0)

    def test_redirect_to_login_never_replaces_the_page_or_the_status(self):
        self.page.route(
            "**/status/*/",
            lambda route: route.fulfill(status=302, headers={"Location": "/messages/"}),
        )
        self.poll()
        expect(self.status).to_have_text("Task status unavailable.")
        expect(self.page).to_have_url(self.live_server_url + "/report/")
        expect(self.page.get_by_role("textbox", name="Draft")).to_be_visible()

    def test_unexpected_html_cannot_replace_the_report(self):
        title = self.page.title()
        self.page.route(
            "**/status/*/",
            lambda route: route.fulfill(
                content_type="text/html",
                body="<title>Login</title><form>Sign in</form>",
            ),
        )
        self.poll()
        expect(self.status).to_have_text("Task status unavailable.")
        expect(self.page.get_by_text("Sign in")).to_have_count(0)
        expect(self.page).to_have_title(title)

    def test_navigation_removes_the_poll_and_return_starts_only_one(self):
        page = self.page
        page.get_by_role("link", name="Leave report").click()
        expect(page).to_have_url(self.live_server_url + "/messages/")
        page.clock.fast_forward(5000)
        self.assertFalse(self.polls)
        page.go_back()
        expect(self.status).to_have_text("Waiting…")
        self.poll()
        expect(self.status).to_contain_text("In progress…")
        self.assertEqual(len(self.polls), 1)


@override_settings(ROOT_URLCONF=__name__, INSTALLED_APPS=settings.INSTALLED_APPS)
class SnackbarTests(BrowserTestCase):
    def test_dismiss_each_django_message_in_order_without_following_its_link(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        url = self.live_server_url + "/messages/"
        page.goto(url)
        snackbar = page.locator("material-snackbar[open]")
        close = snackbar.get_by_role("button", name="Close")
        expect(snackbar).to_have_js_property("message", "Imported 18 rows.")
        close.click()
        expect(snackbar).to_have_js_property("message", "Report ready.")
        expect(snackbar.get_by_role("button", name="View")).to_be_visible()
        close.click()
        expect(snackbar).to_have_js_property("message", "Two rows were skipped.")
        expect(snackbar.get_by_role("button", name="View")).to_have_count(0)
        expect(close).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("material-snackbar")).to_have_count(0)
        expect(page).to_have_url(url)


@override_settings(ROOT_URLCONF=__name__, INSTALLED_APPS=settings.INSTALLED_APPS)
class InlineFormSetTests(BrowserTestCase):
    def setUp(self):
        parent = TestFormsModel.objects.create(name="Alex")
        parent.children.create(address="First")
        parent.children.create(address="Second")
        super().setUp()
        self.page.goto(f"{self.live_server_url}/edit/{parent.pk}/")

    def test_locked_row_keeps_its_value_without_add_or_remove_controls(self):
        class Addresses(FormSetPermissionsMixin, forms.BaseInlineFormSet):
            def has_add_permission(self):
                return False

            def has_change_permission(self, address):
                return address.address != "First"

            def has_delete_permission(self, address):
                return False

            def get_edit_url(self, address):
                return f"/edit/{address.parent_id}/"

        field = InlineFormSetField(
            model=TestFormChildModel, fields=["address"], formset=Addresses
        )
        self.enterContext(patch.dict(CardForm.base_composite_fields, children=field))
        self.page.reload()
        expect(self.page.get_by_role("button", name="Add Children")).to_have_count(0)
        expect(self.page.get_by_role("button", name="Remove Children")).to_have_count(0)
        first = self.page.get_by_role("textbox", name="Address 1")
        second = self.page.get_by_role("textbox", name="Address 2")
        expect(first).to_be_disabled()
        expect(self.page.get_by_role("link", name="Edit Children 2")).to_be_visible()
        second.fill("Updated")
        with self.page.expect_response(lambda r: r.request.method == "POST") as saved:
            self.page.get_by_role("button", name="Save", exact=True).click()
        self.assertEqual(saved.value.status, 302)
        expect(first).to_have_value("First")
        expect(second).to_have_value("Updated")

    def test_tabular_inlines_keep_ids_and_respect_limits(self):
        layout = Layout("name", TabularFormSet("children"))
        self.enterContext(patch.object(CardForm, "layout", layout))
        self.page.reload()
        table = self.page.get_by_role("table", name="Children")
        add = self.page.get_by_role("button", name="Add Children")
        ids = table.locator('input[type="hidden"][name$="-id"]')
        kept_id = ids.nth(1).input_value()
        expect(table.get_by_role("button", name="Drag handle")).to_have_count(0)
        expect(add).to_be_disabled()
        table.get_by_role("button", name="Remove Children 1").click()
        expect(table.get_by_role("button", name="Remove Children 2")).to_be_disabled()
        table.get_by_role("textbox", name="Address 2").fill("Updated")
        add.click()
        expect(table.get_by_role("button", name="Undo Children 1")).to_be_disabled()
        expect(table.get_by_role("button", name="Remove Children 3")).to_have_count(0)
        table.get_by_role("textbox", name="Address 3").fill("Added")
        self.page.get_by_role("button", name="Save", exact=True).click()
        expect(table.get_by_role("textbox", name="Address 1")).to_have_value("Updated")
        expect(ids.first).to_have_value(kept_id)
        expect(table.get_by_role("textbox", name="Address 2")).to_have_value("Added")
        expect(ids).to_have_count(2)

    def test_removable_cards_are_not_sortable_by_default(self):
        cards = self.page.locator("main material-card")
        expect(cards).to_have_count(2)
        expect(cards.get_by_role("button", name="Remove Children")).to_have_count(2)
        expect(cards.locator('[data-order], [name$="-ORDER"]')).to_have_count(0)

    def test_deletion_can_be_undone_until_save_succeeds(self):
        add = self.page.get_by_role("button", name="Add Children")
        save = self.page.get_by_role("button", name="Save", exact=True)
        first = self.page.get_by_role("group", name="Children 1")
        second = self.page.get_by_role("group", name="Children 2")
        address = first.get_by_role("textbox", name="Address")
        remove = first.get_by_role("button", name="Remove Children 1")
        undo = first.get_by_role("button", name="Undo Children 1")
        expect(add).to_be_disabled()
        address.fill("")
        remove.click()
        expect(add).to_be_enabled()
        expect(second.get_by_role("button")).to_be_disabled()
        undo.click()
        expect(address).to_have_value("")
        address.fill("Edited")
        first.locator("material-textfield").evaluate(
            "field => field.setCustomValidity('Invalid address')"
        )
        remove.click()
        second.get_by_role("textbox", name="Address").fill("")
        save.click()
        expect(second.get_by_role("textbox")).to_have_accessible_description(
            "This field is required."
        )
        self.assertIn('value="First"', self.page.request.get(self.page.url).text())
        undo.click()
        expect(address).to_have_value("Edited")
        remove.click()
        second.get_by_role("textbox", name="Address").fill("Kept")
        save.click()
        expect(address).to_have_value("Kept")
        expect(second).to_have_count(0)
        add.click()
        expect(second.get_by_role("textbox")).to_be_visible()
        expect(second.get_by_role("button")).to_have_count(0)


class RelatedCreateTests(BrowserTestCase):
    def setUp(self):
        self.country = Country.objects.create(name="Mauritius", code="MU")
        super().setUp()

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_add_cities_from_detail_without_leaving_the_country(self):
        url = self.live_server_url + f"/atlas/country/{self.country.pk}/detail/"
        page = self.page
        page.goto(url)
        heading = page.locator("main h1")
        heading.evaluate("el => el.dataset.original = 'yes'")
        add = page.get_by_role("button", name="Add city")
        sheet = page.locator("#mf-related")
        name = sheet.get_by_role("textbox", name="Name")
        population = sheet.get_by_role("textbox", name="Population")
        save = sheet.get_by_role("button", name="Save")
        expect(page.get_by_role("link", name="Cities 0")).to_be_visible()
        # The list has only items in it, and the button isn't in the link.
        related = page.locator(".mf-object > aside material-list")
        roles = related.evaluate("list => [...list.children].map(el => el.role)")
        self.assertEqual(roles, ["listitem"])
        item = related.get_by_role("listitem")
        expect(item.get_by_role("link").get_by_role("button")).to_have_count(0)
        item.get_by_role("link").focus()
        page.keyboard.press("Tab")
        expect(add).to_be_focused()
        expect(item.get_by_role("button", name="Add city")).to_be_visible()
        add.press("Enter")
        expect(sheet.get_by_role("dialog", name="New city · Mauritius")).to_be_visible()
        expect(sheet.get_by_role("combobox", name="Country")).to_have_count(0)
        name.fill("Beau Bassin")
        population.fill("2000")
        save.click()
        expect(sheet).to_have_count(0)
        expect(add).to_be_focused()
        expect(page.get_by_role("link", name="Cities 1")).to_be_visible()
        expect(page.locator("material-snackbar")).to_have_js_property(
            "message", "Changes saved."
        )

        add.click()
        expect(name).to_have_value("")
        name.fill("Beau Bassin")
        population.fill("3000")
        save.click()
        expect(sheet.get_by_role("alert")).to_be_visible()
        expect(name).to_have_value("Beau Bassin")
        expect(population).to_have_value("3000")
        name.fill("Port Louis")
        save.click()
        expect(sheet).to_have_count(0)
        expect(page.get_by_role("link", name="Cities 2")).to_be_visible()

        page.set_viewport_size({"width": 390, "height": 780})
        add.click()
        name.fill("Draft")
        sheet.get_by_role("button", name="Cancel").click()
        expect(sheet).to_have_count(0)
        expect(add).to_be_focused()
        expect(page).to_have_url(url)
        expect(heading).to_have_attribute("data-original", "yes")
        page.get_by_role("link", name="Cities 2").click()
        for city in ("Beau Bassin", "Port Louis"):
            expect(page.get_by_role("link", name=city, exact=True)).to_be_visible()
        expect(page.get_by_text("Draft", exact=True)).to_have_count(0)


class NestedCityTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_search_countries_and_expand_cities_without_leaving_the_list(self):
        page = self.page
        page.set_viewport_size({"width": 1080, "height": 900})
        page.goto(self.live_server_url + "/atlas/country/")
        page.evaluate("window.onCountryList = true")
        search = page.get_by_role("searchbox", name="Search")
        search.fill(".kz")
        search.press("Enter")
        page.wait_for_url("**/?_search=.kz")
        self.assertTrue(page.evaluate("window.onCountryList"))
        table = page.locator(".mf-list")
        expect(table.locator("tr[data-row-link]")).to_have_count(1)
        checkbox = table.get_by_role("checkbox", name="Kazakhstan")
        checkbox.click()
        toggle = table.get_by_role("button", name="Cities in Kazakhstan")
        expect(toggle).to_be_in_viewport(ratio=1)
        toggle.press("Enter")
        detail = table.locator(".detail-row")
        expect(detail.get_by_role("heading", name="Largest cities")).to_be_visible()
        expect(detail.locator("li a")).to_have_text(["Almaty", "Karagandy", "Shymkent"])
        expect(detail.locator("li span").first).to_have_text("2,000,900")
        expect(detail.locator("dl")).to_have_count(0)
        toggle.press("Space")
        expect(detail).to_have_count(0)
        expect(checkbox).to_be_checked()
        expect(page.locator(".mf-bulk [data-count]")).to_have_text("1")
        page.set_viewport_size({"width": 320, "height": 740})
        # Wait for the navigation rail to slide out before measuring the table.
        expect(page.locator("main")).to_have_js_property("clientWidth", 320)
        expect(table.get_by_role("columnheader", name="Continent")).to_be_hidden()
        expect(table.locator(".row-more")).to_have_count(1)
        toggle.press("Space")
        expect(detail.locator("dl")).to_contain_text("Asia")
        expect(detail.locator("li")).to_have_count(3)
        self.assertTrue(table.evaluate("el => el.scrollWidth <= el.clientWidth"))
        expect(detail.get_by_role("link", name="Almaty")).to_have_attribute(
            "href", re.compile(r"/atlas/country/178/cities/\d+/detail/")
        )
        detail.get_by_role("link", name="All cities").press("Enter")
        expect(page).to_have_url(self.live_server_url + "/atlas/country/178/cities/")

    def test_cells_show_their_edges_and_state_in_high_contrast(self):
        self.page.emulate_media(forced_colors="active")
        self.page.goto(self.live_server_url + "/atlas/country/178/cities/")
        fields = self.page.locator('.cell-edit[type="number"]')
        fields.nth(0).fill("123")
        fields.nth(1).focus()
        edges = fields.evaluate_all("""els => els.slice(0, 3).map(el => {
                const {outlineStyle, outlineWidth, outlineColor} = getComputedStyle(el);
                return [outlineStyle, outlineWidth, outlineColor];
            })""")
        self.assertEqual([edge[0] for edge in edges], ["solid"] * 3)
        self.assertEqual([edge[1] for edge in edges], ["4px", "2px", "1px"])
        self.assertNotEqual(edges[1][2], edges[2][2])

    def test_edit_population_on_the_country_list(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        url = self.live_server_url + "/atlas/country/178/cities/?_orderby=name"
        self.page.goto(url)
        first = self.page.get_by_role(
            "spinbutton", name="Population — Almaty, Kazakhstan"
        )
        second = self.page.get_by_role(
            "spinbutton", name="Population — Astana, Kazakhstan"
        )
        save = self.page.get_by_role("button", name="Save", exact=True)
        expect(first).to_be_visible()
        expect(save).to_be_hidden()
        original = first.input_value()
        changed = self.page.locator(".cell-edit[data-changed]")
        first.press("ArrowUp")
        second.focus()
        expect(first).to_have_value(str(int(original) + 1))
        expect(changed).to_have_count(1)
        expect(save).to_be_visible()
        first.press("ArrowDown")
        expect(first).to_have_value(original)
        expect(changed).to_have_count(0)
        expect(save).to_be_hidden()
        first.fill("123")
        self.page.locator("[data-list-save]").get_by_role("link", name="Cancel").click()
        expect(first).to_have_value(original)
        first.fill("2300000")
        self.page.evaluate("localStorage.setItem('mf-zoom', '110')")
        self.page.set_viewport_size({"width": 320, "height": 720})
        table = self.page.locator(".mf-list")
        more = table.get_by_role("button", name="More fields").first
        more.press("Enter")
        expect(table.locator(".detail-row")).to_contain_text("Is capital city")
        expect(table.locator(".detail-row input")).to_have_count(0)
        self.page.set_viewport_size({"width": 1280, "height": 800})
        expect(more).to_be_hidden()
        expect(table.locator(".detail-row")).to_have_count(0)
        expect(first).to_have_value("2300000")
        self.page.set_viewport_size({"width": 320, "height": 720})
        second.fill("-1")
        save.click()
        expect(second).to_have_attribute("aria-invalid", "true")
        expect(second).to_be_focused()
        expect(second).to_be_in_viewport(ratio=1)
        expect(table.locator(".mf-error").first).to_be_visible()
        self.assertTrue(table.evaluate("el => el.scrollWidth <= el.clientWidth"))
        expect(first).to_have_value("2300000")
        expect(changed).to_have_count(2)
        first.fill(original)
        expect(changed).to_have_count(1)
        first.fill("2300000")
        second.fill("1500000")
        save.click()
        expect(self.page.locator("material-snackbar")).to_have_js_property(
            "message", "Changes saved."
        )
        expect(self.page).to_have_url(url)
        expect(save).to_be_hidden()
        expect(changed).to_have_count(0)
        self.page.reload()
        expect(first).to_have_value("2300000")
        expect(second).to_have_value("1500000")

    def test_show_all_edits_cities_from_both_pages_together(self):
        self.page.goto(self.live_server_url + "/atlas/country/39/cities/")
        inputs = self.page.get_by_role("spinbutton")
        expect(inputs).to_have_count(10)
        self.page.get_by_role("link", name="Show all").click()
        expect(inputs).to_have_count(11)
        inputs.first.fill("2400000")
        inputs.last.fill("710000")
        self.page.get_by_role("button", name="Save", exact=True).click()
        expect(self.page.locator("material-snackbar")).to_have_js_property(
            "message", "Changes saved."
        )
        self.page.reload()
        expect(inputs).to_have_count(11)
        expect(inputs.first).to_have_value("2400000")
        expect(inputs.last).to_have_value("710000")
        self.page.get_by_role("link", name="Show pages").click()
        expect(inputs).to_have_count(10)

    def test_form_buttons_are_at_the_end_and_fill_a_phone(self):
        page = self.page
        buttons = "main form > .mf-actions > *"
        boxes = f"""() => [...document.querySelectorAll('{buttons}')].map(
            b => b.getBoundingClientRect()).map(b => [b.x, b.y, b.width, b.height])"""
        for url in ("/atlas/country/178/change/", "/forms/agenda/add/"):
            with self.subTest(url=url):
                page.set_viewport_size({"width": 1280, "height": 800})
                page.goto(self.live_server_url + url)
                expect(page.locator(buttons)).to_have_count(2)
                expect(page.locator(buttons).last).to_have_text("Cancel")
                save, cancel = page.evaluate(boxes)
                self.assertGreater(save[0], cancel[0])
                self.assertEqual((save[3], cancel[3]), (56, 56))
                page.set_viewport_size({"width": 390, "height": 800})
                page.reload()
                expect(page.locator(buttons)).to_have_count(2)
                save, cancel = page.evaluate(boxes)
                self.assertGreater(cancel[1], save[1])
                self.assertEqual(save[2], cancel[2])
                self.assertGreater(save[2], 300)
        # Plain forms have no list to go back to.
        page.goto(self.live_server_url + "/forms/questionnaire/")
        expect(page.locator(buttons)).to_have_text("Save")
        self.assertGreater(page.evaluate(boxes)[0][2], 300)

    def test_edit_a_city_and_follow_the_breadcrumbs_back_to_its_country(self):
        page = self.page
        country = self.live_server_url + "/atlas/country/178/"
        page.goto(country + "detail/")
        main = page.locator("main")
        main.get_by_role("link", name="Cities 10").click()
        expect(page).to_have_url(country + "cities/")
        main.get_by_role("link", name="Almaty", exact=True).click()
        main.get_by_role("link", name="Change", exact=True).click()
        expect(page).to_have_url(country + "cities/3000/change/")
        expect(main.get_by_role("link", name="Cancel")).to_have_attribute(
            "href", "/atlas/country/178/cities/3000/detail/"
        )
        main.get_by_role("textbox", name="Population").fill("2300000")
        main.get_by_role("button", name="Save", exact=True).click()
        expect(page).to_have_url(country + "cities/3000/detail/")
        expect(main.get_by_text("2300000", exact=True)).to_be_visible()
        crumbs = main.get_by_role("navigation", name="Countries")
        crumbs.get_by_role("link", name="Cities").click()
        expect(page).to_have_url(country + "cities/")
        parent = main.get_by_role("link", name="Kazakhstan", exact=True)
        # It is in one line with the count, in almost the same color.
        expect(parent).to_have_css("text-decoration-line", "underline")
        parent.click()
        expect(page).to_have_url(country + "detail/")
        expect(main.locator("h1")).to_have_text("Kazakhstan")


class ObjectCardTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def test_two_tables_name_their_pages_and_line_up_with_the_panels(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/continent/Europe/detail/")
        for name in ("Countries", "Cities"):
            pages = page.get_by_role("navigation", name=f"Pagination, {name}")
            expect(pages).to_have_count(1)
        padding = "el => getComputedStyle(el).paddingInlineStart"
        panel = page.locator(".mf-value").first.evaluate(padding)
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 800})
            cells = page.locator(".mf-list tbody tr:first-child > :first-child")
            expect(cells).to_have_count(2)
            for cell in cells.all():
                expect(cell).to_have_css("padding-inline-start", panel)

    @override_settings(SECURE_CSP=demo_settings.SECURE_CSP)
    def test_ocean_maps_fit_the_table_and_the_mobile_details(self):
        page = self.page
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(self.live_server_url + "/atlas/ocean/")
        table = page.locator(".mf-list")
        header = table.get_by_role("columnheader", name="Map")
        expect(header).to_be_visible()
        maps = table.get_by_role("img", name=re.compile("Globe centered on"))
        expect(maps).to_have_count(5)
        page.wait_for_function(
            "Array.from(document.querySelectorAll('.mf-list img')).every(img => img.naturalWidth)"
        )
        expect(maps.first).to_have_css("width", "40px")
        expect(maps.first).to_have_css("height", "40px")
        # Two of twelve desktop units after reserving the selection column.
        available = (
            table.bounding_box()["width"]
            - table.locator("th.cell-select").bounding_box()["width"]
        )
        self.assertAlmostEqual(header.bounding_box()["width"], available / 6, delta=2)
        choose = page.get_by_role("button", name="Keep column visible")
        expect(choose).to_be_hidden()
        page.set_viewport_size({"width": 390, "height": 844})
        more = table.get_by_role("button", name="More fields").first
        expect(more).to_be_visible()
        expect(header).to_be_hidden()
        area = table.get_by_role("columnheader", name="Area")
        expect(area).to_be_visible()
        choose.press("Enter")
        page.get_by_role("menuitem", name="Map").press("Enter")
        expect(header).to_be_visible()
        expect(area).to_be_hidden()
        page.reload()
        expect(header).to_be_visible()
        expect(area).to_be_hidden()
        self.assertLess(header.bounding_box()["width"], 100)
        self.assertTrue(table.evaluate("el => el.scrollWidth <= el.clientWidth"))
        more.press("Space")
        expect(more).to_have_attribute("aria-expanded", "true")
        label = table.locator(".detail-row dt a")
        expect(label).to_have_attribute("href", "?_orderby=area")
        self.assertEqual(
            label.evaluate("el => getComputedStyle(el, '::after').content"), "none"
        )
        self.assertAlmostEqual(
            label.bounding_box()["x"],
            table.get_by_role("link", name="Arctic").bounding_box()["x"],
            delta=1,
        )
        choose.click()
        page.get_by_role("menuitem", name="Area").click()
        expect(more).to_have_attribute("aria-expanded", "false")
        expect(table.locator(".detail-row")).to_have_count(0)
        page.set_viewport_size({"width": 320, "height": 690})
        expect(header).to_be_hidden()
        expect(area).to_be_visible()
        more.click()
        expect(
            table.get_by_role("img", name="Globe centered on the Arctic Ocean")
        ).to_be_visible()
        page.set_viewport_size({"width": 1280, "height": 800})
        expect(choose).to_be_hidden()
        expect(table.locator("thead th:not(.cell-select)")).to_have_text(
            ["Name", "Map", "Area"]
        )

    def test_compare_city_populations_and_open_a_country_with_rows_selected(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.live_server_url + "/atlas/city/")
        table = page.locator(".mf-list")
        table.get_by_role("checkbox").nth(1).click()
        page.get_by_role("button", name="Keep column visible").click()
        page.get_by_role("menuitem", name="Population").click()
        expect(page.locator(".mf-bulk")).to_be_visible()
        table.get_by_role("link", name="Population", exact=True).click()
        page.wait_for_url("**/?_orderby=population")
        expect(table.get_by_role("columnheader", name="Population")).to_have_attribute(
            "aria-sort", "ascending"
        )
        expect(page.locator(".mf-bulk")).to_be_visible()
        table.get_by_role("button", name="More fields").first.press("Enter")
        country = table.locator(".detail-row dd a")
        url = country.get_attribute("href")
        self.assertIn("/atlas/country/", url)
        country.press("Enter")
        expect(page).to_have_url(self.live_server_url + url)
        page.goto(self.live_server_url + "/atlas/ocean/")
        expect(table.get_by_role("columnheader", name="Area")).to_be_visible()

    def test_public_ocean_opens_without_losing_edits(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.live_server_url + "/atlas/ocean/Atlantic/change/")
        field = page.get_by_role("textbox", name="Map URL")
        saved = field.input_value()
        field.fill("https://bad")
        page.get_by_role("textbox", name="Slug").fill("new-atlantic")
        with page.expect_popup() as opened:
            page.get_by_role("link", name="View on site").click()
        expect(
            opened.value.get_by_role("heading", name="Atlantic Ocean")
        ).to_be_visible()
        opened.value.close()
        expect(field).to_have_value("https://bad")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(field).to_have_attribute("aria-invalid", "true")
        expect(field).to_have_value("https://bad")
        expect(
            page.get_by_role("link", name="Open saved map of the Atlantic Ocean")
        ).to_have_attribute("href", saved)
        expect(page.get_by_role("link", name="View on site")).to_have_attribute(
            "href", "/oceans/atlantic/"
        )

    def test_country_beside_the_city_form(self):
        page = self.page
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(self.live_server_url + "/atlas/city/2602/change/")
        main = page.locator("main")
        form = main.locator("form")
        card = main.get_by_role("region", name="France")
        expect(main.get_by_role("heading", level=1)).to_have_count(1)
        expect(form).to_have_count(1)
        expect(card.get_by_role("link", name="Europe")).to_be_visible()
        expect(card.get_by_role("link", name="Change France")).to_have_attribute(
            "href", "/atlas/country/16/change/"
        )
        box = form.bounding_box()
        self.assertGreater(card.bounding_box()["x"], box["x"] + box["width"])

        page.set_viewport_size({"width": 390, "height": 844})
        # The navigation drawer animates out of the way on resize.
        page.wait_for_function(
            "document.querySelector('main').clientWidth === innerWidth"
        )
        box = form.bounding_box()
        self.assertGreater(card.bounding_box()["y"], box["y"] + box["height"])
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
        card.get_by_role("link", name="France", exact=True).click()
        expect(main.get_by_role("heading", level=1)).to_have_text("France")


class EmbeddedTableTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    @classmethod
    def _make_connections_override(cls):
        # Simultaneous requests need separate cursors and statement caches.
        # Django's SQLite test database already uses a shared in-memory URI.
        return {}

    def test_continent_details_span_both_tables(self):
        page = self.page
        page.set_viewport_size({"width": 1800, "height": 1000})
        page.goto(self.live_server_url + "/atlas/continent/Africa/detail/")
        expect(page.locator(".mf-table-slot table")).to_have_count(2)
        expect(page.locator("main aside")).to_have_count(0)
        details = page.locator("main .mf-details").bounding_box()
        countries, cities = [
            panel.bounding_box() for panel in page.locator(".mf-table-panel").all()
        ]
        self.assertEqual(
            details["width"],
            page.locator("main header.mf-header").bounding_box()["width"],
        )
        self.assertLess(details["y"] + details["height"], countries["y"])
        self.assertEqual(countries["y"], cities["y"])
        self.assertEqual(details["x"], countries["x"])
        self.assertEqual(details["x"] + details["width"], cities["x"] + cities["width"])

        expect(page.locator("main material-fab")).to_have_count(0)
        header = page.locator("main header.mf-header")
        change = header.get_by_role("link", name="Change", exact=True)
        expect(change).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 820})
        change.click()
        expect(page).to_have_url(
            self.live_server_url + "/atlas/continent/Africa/change/"
        )

    def test_city_count_and_page_links_share_one_line(self):
        page = self.page
        page.emulate_media(reduced_motion="reduce")
        page.set_extra_http_headers({"Accept-Language": "ru"})
        page.add_init_script("localStorage.setItem('mf-zoom', '90')")
        page.set_viewport_size({"width": 1440, "height": 820})
        page.goto(self.live_server_url + "/atlas/continent/Africa/detail/")
        footer = page.locator(".mf-table-panel").last.locator("footer")
        pages = footer.locator("material-pagination")
        for number in range(2, 5):
            pages.locator(".nav").last.click()
            expect(pages).to_have_attribute("page", str(number))
        expect(footer).to_contain_text("16–20 из 527")
        for width, visible in ((1440, 8), (390, 5), (320, 3)):
            page.set_viewport_size({"width": width, "height": 820})
            expect(pages.locator(".item:visible")).to_have_count(visible)
            count = footer.locator(":scope > span").bounding_box()
            for link in pages.locator(".nav, [aria-current=page]").all():
                box = link.bounding_box()
                self.assertAlmostEqual(
                    count["y"] + count["height"] / 2,
                    box["y"] + box["height"] / 2,
                    delta=1,
                )
        pages.locator(".nav").last.click()
        expect(pages).to_have_attribute("page", "5")

    def test_sort_and_page_independently(self):
        page = self.page
        url = self.live_server_url + "/atlas/continent/Africa/detail/"
        page.goto(url)
        title = page.title()
        countries = page.get_by_role("region", name="Countries", exact=True)
        cities = page.get_by_role("region", name="Cities", exact=True)
        expect(countries.locator("tbody tr")).to_have_count(5)
        expect(cities.locator("tbody tr")).to_have_count(5)
        expect(cities.locator("tbody tr").first).to_contain_text("Lagos")
        expect(
            cities.locator("tbody tr").first.get_by_text("9,000,000")
        ).to_be_visible()
        countries.get_by_role("link", name="Next page").click()
        expect(countries.locator("footer")).to_contain_text("6–10")
        expect(cities.locator("tbody tr").first).to_contain_text("Lagos")
        cities.get_by_role("link", name="Next page").click()
        expect(cities.locator("footer")).to_contain_text("6–10")
        cities.locator('th[data-column="name"] a').click()
        expect(cities.locator("footer")).to_contain_text("1–5")
        expect(cities.locator("th[aria-sort]")).to_have_text("Name")
        cities.locator('th[data-column="population"] a').click(modifiers=["Shift"])
        expect(cities.locator("th[aria-sort]")).to_have_count(2)
        expect(countries.locator("footer")).to_contain_text("6–10")
        expect(page).to_have_url(url)
        expect(page).to_have_title(title)

        page.set_viewport_size({"width": 390, "height": 810})
        expect(cities.locator("th[data-column=population]")).to_be_visible()
        cities.get_by_role("link", name="Cities", exact=True).click()
        expect(page).to_have_url(
            self.live_server_url + "/atlas/continent/Africa/cities/"
        )
        expect(page.locator("tbody tr[data-row-link]")).to_have_count(25)
        page.go_back()
        expect(cities.locator("tbody tr")).to_have_count(5)
        cities.get_by_role("link", name="Lagos").click()
        expect(page).to_have_url(
            re.compile(r"/atlas/continent/Africa/cities/\d+/detail/$")
        )

    def test_same_list_with_different_filters_on_a_list_page(self):
        page = self.page
        url = self.live_server_url + "/atlas/city/?_search=Toronto"

        def add_tables(route):
            response = route.fetch()
            tables = "".join(
                render_to_string(
                    "material/includes/table.html",
                    {"src": f"/atlas/city/?continent={name}", "title": name},
                )
                for name in ("Africa", "Europe", "Asia")
            )
            route.fulfill(
                response=response,
                body=response.text().replace("</main>", tables + "</main>"),
            )

        page.route(url, add_tables)
        page.goto(url)
        africa = page.get_by_role("region", name="Africa")
        europe = page.get_by_role("region", name="Europe")
        asia = page.get_by_role("region", name="Asia")
        for panel in (africa, europe, asia):
            expect(panel.locator("tbody tr")).to_have_count(5)
        africa.get_by_role("link", name="Next page").click()
        europe.locator('th[data-column="population"] a').click()
        expect(africa.locator("footer")).to_contain_text("6–10")
        expect(europe.locator("th[aria-sort]")).to_have_text("Population")
        expect(asia.locator("footer")).to_contain_text("1–5")
        for panel, name in ((africa, "Africa"), (europe, "Europe"), (asia, "Asia")):
            href = panel.locator('th[data-column="name"] a').get_attribute("href")
            self.assertEqual(
                parse_qs(urlsplit(href).query),
                {"continent": [name], "_orderby": ["name"]},
            )
        expect(page.locator("tr:has(td.cell-select)")).to_have_count(1)
        expect(page.locator("tr:has(td.cell-select)")).to_contain_text("Toronto")
        expect(page).to_have_url(url)

    def test_unavailable_list_does_not_replace_the_page(self):
        page = self.page
        page.route(
            "**/atlas/continent/Africa/countries/",
            lambda route: route.fulfill(status=403, body="Private error page"),
        )
        page.goto(self.live_server_url + "/atlas/continent/Africa/detail/")
        expect(
            page.get_by_role("region", name="Countries", exact=True)
        ).to_contain_text("Could not load this table.")
        expect(page.get_by_role("table", name="Cities", exact=True)).to_be_visible()
        expect(page.locator("body")).not_to_contain_text("Private error page")


class GroupedCityTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def setUp(self):
        self.size = City.objects.filter(country__name="Afghanistan").count()
        self.total = City.objects.count()
        super().setUp()

    def test_group_state_survives_sorting_paging_and_reload(self):
        page = self.page
        page.goto(self.live_server_url + "/atlas/city/")
        switch = page.locator(".mf-header > material-button")
        button = page.locator('[data-toggle="filter"]')
        expect(switch).to_be_visible()
        expect(button).to_be_visible()
        centers = [
            box["y"] + box["height"] / 2
            for box in (switch.bounding_box(), button.bounding_box())
        ]
        self.assertAlmostEqual(*centers, delta=1)
        switch.click()
        expect(page).to_have_url(self.live_server_url + "/atlas/city/by-country/")
        table = page.locator(".mf-list")
        groups = table.locator(".group-toggle")
        visible = table.locator("tr[data-row-link]:visible")
        expect(groups).to_have_count(15)
        expect(visible).to_have_count(0)
        expect(page.locator(".mf-float material-fab")).to_have_count(0)
        expect(page.locator("#view-actions")).to_contain_text("Add new")

        def edges():
            return table.locator("thead th").evaluate_all(
                "headers => headers.map(th => th.getBoundingClientRect().x)"
            )

        folded = edges()
        groups.nth(1).click()
        expect(groups.nth(1)).to_have_attribute("aria-expanded", "true")
        groups.first.press("Enter")
        expect(groups.nth(1)).to_have_attribute("aria-expanded", "false")
        self.assertEqual(folded, edges())
        expect(groups.first).to_have_attribute("aria-expanded", "true")
        expect(visible.first).to_contain_text("Kabul")
        size = self.size
        expect(visible).to_have_count(size)
        table.get_by_role("link", name="Population", exact=True).click()
        expect(table.locator('th[aria-sort="ascending"]')).to_have_text("Population")
        expect(visible).to_have_count(size)
        expect(visible.last).to_contain_text("Kabul")
        table.get_by_role("link", name="Next page").click()
        expect(table.locator("footer")).to_contain_text("16–30")
        expect(visible).to_have_count(0)
        groups.first.click()
        table.get_by_role("link", name="Previous page").click()
        expect(table.locator("footer")).to_contain_text("1–15")
        expect(visible).to_have_count(size)
        page.reload()
        expect(visible).to_have_count(size)
        visible.first.locator("material-checkbox").click()
        expect(page.locator(".mf-bulk [data-count]")).to_have_text(f"1 / {self.total}")
        page.set_viewport_size({"width": 390, "height": 844})
        visible.first.locator(".row-more").click()
        expect(table.locator(".detail-row")).to_be_visible()
        groups.first.click()
        expect(visible).to_have_count(0)
        expect(table.locator(".detail-row")).not_to_be_visible()


class ListSelectionTests(BrowserTestCase):
    fixtures = ["atlas.json", "users.json"]

    def setUp(self):
        self.total = City.objects.filter(is_capital=True, name__icontains="a").count()
        super().setUp()
        self.cities = self.live_server_url + "/atlas/city/"
        self.page.goto(self.cities + "?is_capital=true&_search=a")
        self.rows = self.page.locator("tbody .cell-select material-checkbox")
        self.counter = self.page.locator(".mf-bulk [data-count]")

    def test_country_cell_links_survive_sorting_paging_and_selection(self):
        table = self.page.locator(".mf-list")
        table.get_by_role("link", name="Country", exact=True).click()
        expect(table.locator('th[aria-sort="ascending"]')).to_have_text("Country")
        table.get_by_role("link", name="Next page").click()
        expect(table.locator("footer")).to_contain_text("26–50")
        self.rows.first.click()
        expect(self.counter).to_have_text(f"1 / {self.total}")

        city_id = self.rows.first.get_attribute("value")
        row = table.locator("tbody tr").first
        expect(row.locator(f'a[href="/atlas/city/{city_id}/detail/"]')).to_be_visible()
        country = row.locator('a[href^="/atlas/country/"]')
        url = country.get_attribute("href")
        country.click()
        expect(self.page).to_have_url(self.live_server_url + url)

    def test_add_button_makes_room_for_the_pages_and_the_selection(self):
        add = self.page.locator('.mf-float > material-fab[icon="add"]')
        footer = self.page.locator(".mf-list > footer")
        cities = self.live_server_url + "/atlas/country/23/cities/"
        for url in (cities, cities + "?_all=1", self.cities):
            for width, height in ((1280, 850), (1280, 900), (1280, 1000), (390, 844)):
                with self.subTest(url=url, width=width, height=height):
                    self.page.set_viewport_size({"width": width, "height": height})
                    self.page.goto(url)
                    expect(add).to_be_visible()
                    self.page.mouse.move(width / 2, height / 2)
                    # One turn of the wheel: the list has no scroll of its own.
                    self.page.mouse.wheel(0, 5000)
                    self.page.wait_for_function(
                        "scrollY + innerHeight >= document.documentElement.scrollHeight - 1"
                    )
                    below = footer.bounding_box()
                    self.assertLessEqual(
                        below["y"] + below["height"], add.bounding_box()["y"]
                    )
        for width in (1280, 390):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.page.goto(self.cities)
                self.rows.first.click()
                expect(self.page.locator(".mf-bulk")).to_be_visible()
                expect(add).to_be_hidden()
                self.page.locator('[data-select="none"]').click()
                expect(add).to_be_visible()

    def test_page_links_are_not_under_the_add_button_on_focus(self):
        self.page.set_viewport_size({"width": 1280, "height": 900})
        self.page.goto(self.live_server_url + "/atlas/country/23/cities/")
        add = self.page.locator('.mf-float > material-fab[icon="add"]')
        self.page.get_by_role("link", name="Show all").focus()
        for _ in range(3):
            self.page.keyboard.press("Tab")
            covered = self.page.evaluate("""() => {
                  let el = document.activeElement;
                  while (el.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
                  const fab = document.querySelector('.mf-float > material-fab');
                  if (el.getRootNode().host === fab) return false;
                  const a = el.getBoundingClientRect(), b = fab.getBoundingClientRect();
                  return a.bottom > b.top && a.top < b.bottom && a.right > b.left;
                }""")
            self.assertFalse(covered)
        expect(add).to_be_visible()

    def test_choose_several_parent_seas(self):
        self.page.goto(self.live_server_url + "/atlas/sea/?area_min=1")
        sheet = self.page.locator("#filter")
        select = sheet.get_by_role("combobox", name="Parent seas")
        select.click()
        options = sheet.get_by_role("option")
        ids = [options.nth(i).get_attribute("value") for i in range(2)]
        options.first.click()
        options.nth(1).click()
        self.page.keyboard.press("Escape")
        apply = sheet.get_by_role("button", name="Filter", exact=True)
        apply.click()
        self.page.wait_for_url("**parent=*")
        self.assertEqual(
            parse_qs(urlsplit(self.page.url).query)["parent"], [",".join(ids)]
        )
        expect(sheet.locator("material-option[selected]")).to_have_count(2)
        expect(self.rows.first).to_be_visible()

    def test_filter_counts_stay_in_the_menu_when_selecting_a_country(self):
        sheet = self.page.locator("#filter")
        country = sheet.get_by_role("combobox", name="Country")
        if not country.is_visible():
            self.page.locator('[data-toggle="filter"]').click()
        country.click()
        expect(
            sheet.get_by_role("option", name=f"All {self.total}", exact=True)
        ).to_be_visible()
        expect(sheet.get_by_role("option", name="Barbados 0")).to_be_visible()
        albania = sheet.get_by_role("option", name="Albania 1", exact=True)
        country_id = albania.get_attribute("value")
        albania.click()
        expect(country).to_have_text("Albania")
        sheet.get_by_role("button", name="Filter", exact=True).click()
        expect(self.rows).to_have_count(1)
        query = parse_qs(urlsplit(self.page.url).query)
        self.assertEqual(query["country"], [country_id])
        expect(country).to_have_text("Albania")
        country.click()
        sheet.get_by_role("option", name=f"All {self.total}", exact=True).click()
        sheet.get_by_role("button", name="Filter", exact=True).click()
        expect(self.page.locator(".mf-list")).to_have_attribute(
            "data-total", str(self.total)
        )

    def test_country_date_menu_narrows_and_broadens_the_same_list(self):
        listing = self.live_server_url + "/atlas/country/?_orderby=name"
        self.page.goto(listing + "&page=2")
        dates = self.page.locator(".mf-header .mf-dates")
        crumbs = dates.get_by_role("navigation", name="Independence day")
        heading = self.page.locator("#title").bounding_box()
        self.assertGreaterEqual(
            dates.bounding_box()["y"], heading["y"] + heading["height"]
        )
        for label, value in (
            ("1960", "1960"),
            ("August", "1960-08"),
            ("August 1", "1960-08-01"),
        ):
            crumbs.get_by_role("button").click()
            dates.get_by_role("menuitem", name=label, exact=True).click()
            expect(self.page).to_have_url(listing + "&_date=" + value)
        expect(self.rows).to_have_count(1)
        expect(self.page.locator("tbody")).to_contain_text("Benin")
        expect(crumbs.locator("[aria-current]")).to_have_text("1")
        for label, value in (("August", "1960-08"), ("1960", "1960"), ("All", "")):
            crumbs.get_by_role("link", name=label, exact=True).click()
            expect(self.page).to_have_url(
                listing + (f"&_date={value}" if value else "")
            )
        expect(self.rows).to_have_count(25)

    def test_narrow_header_keeps_the_date_path_in_the_menu(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.live_server_url + "/atlas/country/?_date=1960-08-01")
        dates = self.page.locator(".mf-header .mf-dates")
        expect(dates.get_by_role("navigation")).to_be_hidden()
        dates.get_by_role("button", name="Aug. 1, 1960").click()
        dates.get_by_role("menuitem", name="August", exact=True).click()
        expect(dates.get_by_role("button")).to_have_accessible_name("August 1960")
        self.page.set_viewport_size({"width": 320, "height": 844})
        dates.get_by_role("button", name="1960-08").click()
        dates.get_by_role("menuitem", name="All", exact=True).click()
        expect(dates.get_by_role("button", name="All")).to_be_visible()
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth"), 320
        )

    def test_open_filter_does_not_slide_in_again_on_list_navigation(self):
        self.page.add_init_script("""
            window.sheetTransitions = [];
            addEventListener("transitionrun", event => {
                if (event.target.id === "filter") sheetTransitions.push(event.propertyName);
            });
        """)
        self.page.goto(
            self.live_server_url + "/atlas/country/?continent=Europe&_date=1960-10"
        )
        sheet = self.page.locator("#filter")
        toggle = self.page.locator("[data-toggle=filter]")
        expect(sheet).to_be_visible()
        position = toggle.bounding_box()
        sheet.get_by_role("combobox", name="Continent").click()
        sheet.get_by_role("option", name="Africa", exact=True).click()
        sheet.get_by_role("button", name="Filter", exact=True).click()
        expect(self.page.locator("tbody")).to_contain_text("Nigeria")
        self.page.locator(".mf-dates").get_by_role("link", name="All").click()
        expect(self.rows).to_have_count(25)
        expect(sheet).to_be_visible()
        self.assertEqual(toggle.bounding_box(), position)
        self.assertEqual(self.page.evaluate("sheetTransitions"), [])

    def test_selection_across_pages_without_a_total(self):
        self.page.goto(self.live_server_url + "/atlas/country/?_search=a&_orderby=name")
        nav = self.page.get_by_role("navigation", name="Pagination")
        expect(nav.get_by_role("button", name="Previous page")).to_be_disabled()
        self.rows.first.click()
        expect(self.counter).to_have_text("1")
        nav.get_by_role("link", name="Next page").click()
        expect(self.page.locator(".mf-list footer")).to_contain_text("26–50")
        self.rows.first.click()
        expect(self.counter).to_have_text("2")
        self.page.locator('[data-select="all"]').click()
        nav.get_by_role("link", name="Previous page").click()
        expect(self.page.locator(".mf-list footer")).to_contain_text("1–25")
        expect(self.counter).to_have_text("All")
        expect(self.page.locator(".mf-spoken")).to_have_text("Selected objects: All")
        expect(self.page.locator("[data-select-all][checked]")).to_be_visible()
        self.page.route("**/action/delete/**", lambda route: route.fulfill(status=204))
        with self.page.expect_request("**/action/delete/**") as submission:
            self.page.locator('.mf-bulk [data-action*="action/delete/"]').click()
        data = parse_qs(submission.value.post_data)
        self.assertEqual(data["select_all"], ["1"])
        self.assertNotIn("pk", data)
        self.assertEqual(
            parse_qs(urlsplit(submission.value.url).query)["_search"], ["a"]
        )

    def bulk_payload(self):
        """Intercept the submission before it reaches the delete view."""
        action = "**/action/delete/**"
        self.page.route(action, lambda route: route.fulfill(status=204))
        with self.page.expect_request(action) as submission:
            self.page.locator(".mf-bulk [data-action]").first.click()
        request = submission.value
        query = parse_qs(urlsplit(request.url).query)
        self.assertEqual(query["is_capital"], ["true"])
        self.assertEqual(query["_search"], ["a"])
        data = parse_qs(request.post_data)
        data.pop("csrfmiddlewaretoken")
        return data

    def select_all_results(self):
        self.rows.first.click()
        self.page.locator('[data-select="all"]').click()
        expect(self.counter).to_have_text(f"{self.total} / {self.total}")

    def go_to_page_two(self):
        self.page.get_by_role("link", name="Page 2", exact=True).click()
        expect(self.page.locator("material-pagination")).to_have_attribute("page", "2")

    def test_show_all_keeps_the_page_and_only_the_checked_rows(self):
        self.page.goto(self.cities + "?is_capital=true&_search=a&_orderby=name&page=2")
        listing = self.page.url
        self.rows.first.click()
        selected = self.rows.first.get_attribute("value")
        self.page.get_by_role("link", name="Show all", exact=True).click()
        expect(self.rows).to_have_count(self.total)
        expect(self.counter).to_have_text(f"1 / {self.total}")
        checked = self.page.locator("tbody material-checkbox[checked]")
        expect(checked).to_have_count(1)
        expect(checked).to_have_attribute("value", selected)
        self.page.get_by_role("link", name="Show pages").click()
        expect(self.page).to_have_url(listing)
        expect(self.rows.first).to_have_attribute("checked", "")
        self.assertEqual(self.bulk_payload(), {"pk": [selected]})

    def test_return_to_the_same_results_after_editing(self):
        self.go_to_page_two()
        listing = self.page.url
        with self.page.expect_request("**/detail/**") as visit:
            self.page.locator("tbody a").first.click()
        self.assertIn("hx-boosted", visit.value.headers)
        self.assertFalse(urlsplit(visit.value.url).query)
        self.page.locator('material-fab[icon="edit"]').click()
        with self.page.expect_request("**/change/") as save:
            self.page.get_by_role("button", name="Save", exact=True).click()
        self.assertEqual(
            parse_qs(save.value.post_data)["_list_query"], [urlsplit(listing).query]
        )
        self.page.wait_for_url("**/detail/**")
        self.page.reload()
        self.assertFalse(urlsplit(self.page.url).query)
        self.page.locator(".mf-header a").click()
        expect(self.page).to_have_url(listing)
        expect(self.page.locator("material-pagination")).to_have_attribute("page", "2")

    def test_full_page_navigation_and_direct_visit(self):
        self.page.route("**/htmx.min.js", lambda route: route.abort())
        listing = self.cities + "?is_capital=true&_search=a&_orderby=population&page=2"
        self.page.goto(listing)
        self.page.locator("tbody a").first.click()
        self.page.wait_for_url("**/detail/")
        detail = self.page.url
        self.page.locator(".mf-header a").click()
        expect(self.page).to_have_url(listing)
        self.page.goto(detail)
        self.page.locator(".mf-header a").click()
        expect(self.page).to_have_url(self.cities)

    def test_invalid_create_form_keeps_the_list_in_its_own_tab(self):
        self.go_to_page_two()
        listing = self.page.url
        self.page.locator('material-fab[icon="add"]').click()
        expect(self.page).to_have_url(self.cities + "add/")
        self.page.locator(".mf-pane form").evaluate(
            "form => { form.noValidate = true; form.requestSubmit(); }"
        )
        expect(self.page.locator(".mf-pane [error]").first).to_be_visible()
        other = self.page.context.new_page()
        other.goto(self.cities + "?is_capital=false")
        self.page.reload()
        self.page.locator(".mf-header a").click()
        expect(self.page).to_have_url(listing)

    def test_return_to_results_after_bulk_delete(self):
        self.go_to_page_two()
        listing = self.page.url
        self.rows.first.click()
        self.page.locator('.mf-bulk [data-action*="action/delete/"]').click()
        self.page.locator('[name="_confirm"]').click()
        expect(self.page.locator(".mf-list")).to_have_attribute(
            "data-total", str(self.total - 1)
        )
        expect(self.page).to_have_url(listing)

    def test_cancel_filtered_bulk_action(self):
        self.go_to_page_two()
        listing = self.page.url
        self.select_all_results()
        self.page.locator('.mf-bulk [data-action*="action/delete/"]').click()
        self.page.get_by_role("link", name="Cancel", exact=True).click()
        expect(self.page).to_have_url(listing)
        expect(self.page.locator("material-pagination")).to_have_attribute("page", "2")

    def test_all_results(self):
        self.select_all_results()
        self.go_to_page_two()
        expect(self.counter).to_have_text(f"{self.total} / {self.total}")
        self.page.locator('th a[href*="_orderby=population"]').click()
        self.page.wait_for_url("**_orderby=population*")
        self.page.reload()
        expect(self.page.locator("[data-select-all][checked]")).to_be_visible()
        expect(self.counter).to_have_text(f"{self.total} / {self.total}")
        self.assertEqual(self.bulk_payload(), {"select_all": ["1"]})

    def test_page_only(self):
        self.page.locator("[data-select-all]").click()
        keys = self.rows.evaluate_all("rows => rows.map(row => row.value)")
        self.go_to_page_two()
        expect(self.counter).to_have_text(f"{len(keys)} / {self.total}")
        expect(self.page.locator("tbody material-checkbox[checked]")).to_have_count(0)
        self.assertEqual(self.bulk_payload(), {"pk": keys})

    def test_unchecking_a_row_ends_all_results_selection(self):
        self.select_all_results()
        self.go_to_page_two()
        keys = self.rows.evaluate_all("rows => rows.map(row => row.value)")
        self.rows.first.click()
        self.assertEqual(self.bulk_payload(), {"pk": keys[1:]})

    def test_clear_and_change_search(self):
        self.select_all_results()
        self.page.locator('[data-select="none"]').click()
        self.page.reload()
        expect(self.counter).to_be_hidden()
        self.select_all_results()
        self.page.goto(self.cities + "?is_capital=true&_search=b")
        expect(self.counter).to_be_hidden()
