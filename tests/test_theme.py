import re
from pathlib import Path

from django.contrib.auth.models import User
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import path

import material
from material.contrib.auth import AuthViewset
from material.theme import ERROR, ROLES, _color, _hct, brand_colors, color_scheme
from material.urls import Application, ModelViewset, Site

THEME_CSS = Path(material.__file__).parent / "static/material/css/theme.css"

# Cyan, light green, brown, indigo, light blue, teal and blue grey from #508.
COLOR_SAMPLES = "#00bcd4 #8bc34a #795548 #3f51b5 #03a9f4 #009688 #607d8b".split()

BRANDS = """
    #0b4f9e #00703c #8c1d40 #37474f #e8590c #ffc107
    #000 #fff #808080 #f00 #00ff00 #0000FF
""".split() + COLOR_SAMPLES


def contrast(one, other):
    """The contrast of two colours by WCAG, from 1 to 21."""

    def luminance(color):
        channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        red, green, blue = (
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        )
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    dark, light = sorted((luminance(one), luminance(other)))
    return (light + 0.05) / (dark + 0.05)


class Test(SimpleTestCase):
    def test_same_colors_as_google(self):
        # The file is Google's calmer scheme for this colour
        hue = _hct("#769cdf")[0]
        palettes = {
            "primary": (hue, 36),
            "secondary": (hue, 16),
            "tertiary": ((hue + 60) % 360, 24),
            "neutral": (hue, 6),
            "variant": (hue, 8),
            "error": ERROR,
        }
        css = THEME_CSS.read_text()
        themes = ":root,.light .dark .light-high-contrast .dark-high-contrast".split()
        for tone, selector in enumerate(themes, 1):
            rules = css[css.index(selector + "{--md") :].split("}")[0]
            expected = dict(re.findall(r"--md-sys-color-([\w-]+):(#\w+)", rules))
            self.assertEqual(set(ROLES), set(expected))

            for role, value in expected.items():
                with self.subTest(selector=selector, role=role):
                    if len(value) == 4:
                        value = "#" + "".join(c * 2 for c in value[1:])
                    color = _color(*palettes[ROLES[role][0]], ROLES[role][tone])
                    far = max(
                        abs(int(color[i : i + 2], 16) - int(value[i : i + 2], 16))
                        for i in (1, 3, 5)
                    )
                    # With more contrast Google's tones aren't whole numbers
                    self.assertLessEqual(far, 2 if tone > 2 else 0, (color, value))

    def test_exact_color_of_the_brand(self):
        for color in ("#0b4f9e", "#00703c", "#8c1d40", "#37474f"):
            with self.subTest(color=color):
                self.assertEqual(color_scheme(color)[0]["primary-container"], color)
        for color in ("#0b4f9e", "#e8590c", "#ffc107", "#808080"):
            with self.subTest(color=color):
                self.assertEqual(brand_colors(color)[0]["brand"], color)

    def test_text_is_readable(self):
        self.check_contrast(4.5, high_contrast=False)

    def test_more_contrast_on_request(self):
        self.check_contrast(7, high_contrast=True)

    def check_contrast(self, enough, high_contrast):
        for color in BRANDS:
            for scheme in color_scheme(
                color, tertiary=color, high_contrast=high_contrast
            ):
                names = ("primary", "secondary", "tertiary", "error")
                pairs = [(f"on-{name}", name) for name in names]
                pairs += [
                    (f"on-{name}-container", f"{name}-container") for name in names
                ]
                for surface in ("surface", "surface-container", "surface-bright"):
                    for text in ("on-surface", "on-surface-variant", *names[:3]):
                        pairs.append((text, surface))
                for text, background in pairs:
                    with self.subTest(color=color, text=text, background=background):
                        self.assertGreaterEqual(
                            contrast(scheme[text], scheme[background]), enough
                        )
            for area in brand_colors(color, high_contrast):
                for end in ("brand", "brand-deep"):
                    with self.subTest(color=color, area=area, end=end):
                        self.assertGreaterEqual(
                            contrast(area["on-brand"], area[end]), enough
                        )

    def test_dark_brand_is_visible_on_a_dark_page(self):
        for color in BRANDS:
            _, scheme = color_scheme(color)
            _, area = brand_colors(color)
            for part in (scheme["primary-container"], area["brand"]):
                with self.subTest(color=color, part=part):
                    self.assertGreaterEqual(contrast(part, scheme["surface"]), 1.4)

    def test_gray_brand_stays_gray(self):
        for scheme in color_scheme("#808080"):
            for role, value in scheme.items():
                if "error" not in role and "tertiary" not in role:
                    channels = [int(value[i : i + 2], 16) for i in (1, 3, 5)]
                    self.assertLessEqual(max(channels) - min(channels), 1, role)

    def test_automatic_secondary_uses_the_available_chroma(self):
        for color in COLOR_SAMPLES + ["#f00", "#0f0", "#00f"]:
            for high in (False, True):
                for scheme in color_scheme(color, high_contrast=high):
                    for suffix in ("", "-container", "-fixed", "-fixed-dim"):
                        primary = _hct(scheme["primary" + suffix])
                        secondary = _hct(scheme["secondary" + suffix])
                        if abs(primary[2] - secondary[2]) < 0.5:
                            with self.subTest(color=color, high=high, suffix=suffix):
                                self.assertGreater(primary[1] - secondary[1], 2)

    def test_other_colors_change_only_their_roles(self):
        plain, _ = color_scheme("#769cdf")
        for name in ("secondary", "tertiary"):
            with self.subTest(name=name):
                mixed, _ = color_scheme("#769cdf", **{name: "#b3261e"})
                changed = {role for role in plain if plain[role] != mixed[role]}
                self.assertTrue(changed)
                self.assertTrue(all(name in role for role in changed), changed)

    def test_neutral_tints_surfaces_without_changing_accents(self):
        for high in (False, True):
            red = color_scheme("#b71d28", high_contrast=high)
            self.assertEqual(
                red, color_scheme("#b71d28", neutral="#b71d28", high_contrast=high)
            )
            cool = color_scheme("#b71d28", neutral="#64748b", high_contrast=high)
            for before, after in zip(red, cool):
                changed = {role for role in before if before[role] != after[role]}
                self.assertIn("surface", changed)
                self.assertIn("surface-container", changed)
                self.assertIn("outline", changed)
                for role in changed:
                    self.assertIn(ROLES[role][0], ("neutral", "variant"))
                for text in (
                    "primary",
                    "secondary",
                    "on-surface",
                    "on-surface-variant",
                ):
                    for bg in ("surface", "surface-container"):
                        self.assertGreaterEqual(
                            contrast(after[text], after[bg]), 7 if high else 4.5
                        )

    def test_secondary_does_not_depend_on_the_primary_colour(self):
        for high in (False, True):
            for a, b in zip(
                color_scheme("#00bcd4", secondary="#00bcd4", high_contrast=high),
                color_scheme("#f00", secondary="#00bcd4", high_contrast=high),
            ):
                for role in a:
                    if "secondary" in role:
                        self.assertEqual(a[role], b[role])

    def test_wrong_color(self):
        with self.assertRaises(ValueError):
            color_scheme(neutral="red")
        for color in ("teal", "769cdf", "#769cd", "#769cdf;}"):
            with self.subTest(color=color), self.assertRaises(ValueError):
                color_scheme(color)

    def test_site(self):
        self.assertIsNone(Site().theme_css)
        self.assertIn(
            "--md-sys-color-surface:", Site(neutral_color="#64748b").theme_css
        )
        self.assertIn(".dark{", Site(primary_color="#00695c").theme_css)
        self.assertIn("--mf-brand:", Site(brand_areas=("menu", "bar")).theme_css)
        self.assertEqual(Site(brand_areas="menu").brand_areas, ("menu",))
        with self.assertRaisesMessage(ValueError, "'footer'"):
            Site(brand_areas=("menu", "footer"))


staff = Site(title="Staff", app_name="staff", viewsets=[ModelViewset(model=User)])

partners = Site(
    title="Partners",
    app_name="partners",
    primary_color="#00703c",
    viewsets=[Application(title="Orders", app_name="orders")],
)

site = Site(
    title="Atlas",
    logo="material/img/favicon.png",
    primary_color="#0b4f9e",
    tertiary_color="#ffb000",
    brand_areas=("menu", "bar"),
    viewsets=[staff, partners],
)

urlpatterns = [path("accounts/", AuthViewset().urls), path("", site.urls)]


@override_settings(ROOT_URLCONF=__name__)
class BrandingTest(TestCase):
    fixtures = ["users.json"]

    def setUp(self):
        self.client.force_login(User.objects.get(username="admin"))

    def assertBrand(self, response, title, color, index):
        self.assertContains(response, f'<a class="mf-brand" href="{index}">')
        self.assertContains(response, f"<span>{title}</span></a>")
        self.assertContains(response, f"--md-sys-color-primary-container:{color}")

    def test_page(self):
        response = self.client.get("/staff/user/")
        # A site without a look of its own takes it from the parent
        self.assertBrand(response, "Atlas", "#0b4f9e", "/")
        self.assertContains(response, 'data-brand="menu bar"')
        self.assertContains(response, '<img src="/static/material/img/favicon.png"')
        self.assertContains(response, 'variant="tertiary-container" icon="add"')
        self.assertContains(response, 'data-setting="theme"')
        self.assertContains(response, "<title>Users - Atlas</title>")

    def test_nested_site(self):
        staff, partners = site.menu_items()
        self.assertIs(staff.get_branding(None), site)
        self.assertIs(partners.get_branding(None), partners)

    def test_page_outside_of_the_site(self):
        self.client.logout()
        response = self.client.get("/accounts/login/")
        self.assertBrand(response, "Atlas", "#0b4f9e", "/")
        self.assertContains(response, "<title>Log in - Atlas</title>")

    def test_no_request(self):
        content = Template("{% extends 'material/base_lockscreen.html' %}").render(
            Context()
        )
        self.assertIn("<span>Atlas</span></a>", content)

    @override_settings(ROOT_URLCONF="tests.urls")
    def test_no_site(self):
        content = Template("{% extends 'material/base_page.html' %}").render(Context())
        self.assertNotIn("mf-brand", content)
        self.assertIn("material/img/favicon.png", content)
