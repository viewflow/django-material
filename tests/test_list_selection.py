"""Run with Chrome and uv run --with playwright manage.py test --settings=tests.settings tests.test_list_selection."""

from unittest import skipUnless
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings

from demo.crud.atlas.models import City

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


@skipUnless(sync_playwright, "Requires Playwright and Chrome")
@override_settings(
    ROOT_URLCONF="demo.urls",
    INSTALLED_APPS=["demo.branding", *settings.INSTALLED_APPS],
)
class ListSelectionTests(StaticLiveServerTestCase):
    fixtures = ["atlas.json", "users.json"]

    def setUp(self):
        self.client.force_login(User.objects.get(username="admin"))
        self.total = City.objects.filter(is_capital=True, name__icontains="a").count()
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(channel="chrome")
        self.addCleanup(browser.close)
        self.page = browser.new_page(locale="en-US")
        self.page.set_default_timeout(5000)
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        self.page.context.add_cookies(
            [{"name": cookie.key, "value": cookie.value, "url": self.live_server_url}]
        )
        self.cities = self.live_server_url + "/atlas/city/"
        self.page.goto(self.cities + "?is_capital=true&_search=a")
        self.rows = self.page.locator("tbody .cell-select material-checkbox")
        self.counter = self.page.locator(".mf-bulk [data-count]")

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
