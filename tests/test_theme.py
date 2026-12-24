import re
from pathlib import Path

from django.test import SimpleTestCase

import material
from material.theme import DEFAULT_COLOR, color_scheme
from material.urls import Site

THEME_CSS = Path(material.__file__).parent / "static/material/css/theme.css"


class Test(SimpleTestCase):
    def test_same_colors_as_the_theme_of_google(self):
        css = THEME_CSS.read_text()
        for selector, colors in zip(
            (":root,.light", ".dark"), color_scheme(DEFAULT_COLOR)
        ):
            with self.subTest(selector=selector):
                rules = css[css.index(selector + "{") :].split("}")[0]
                expected = dict(re.findall(r"--md-sys-color-([\w-]+):(#\w+)", rules))

                # the file has #fff for #ffffff
                short = {
                    role: re.sub(r"^#(.)\1(.)\2(.)\3$", r"#\1\2\3", color)
                    for role, color in colors.items()
                }
                self.assertEqual(short, expected)

    def test_any_color_has_a_scheme(self):
        for color in ("#000", "#fff", "#f00", "#00ff00", "#0000FF", "#ffeb3b"):
            for colors in color_scheme(color):
                for role, value in colors.items():
                    self.assertRegex(value, "^#[0-9a-f]{6}$", f"{color} {role}")

    def test_secondary_color_changes_only_its_roles(self):
        plain, _ = color_scheme("#769cdf")
        mixed, _ = color_scheme("#769cdf", "#b3261e")

        changed = {role for role in plain if plain[role] != mixed[role]}
        self.assertTrue(changed)
        self.assertTrue(all("secondary" in role for role in changed), changed)

    def test_wrong_color(self):
        for color in ("teal", "769cdf", "#769cd", "#769cdf;}"):
            with self.subTest(color=color), self.assertRaises(ValueError):
                color_scheme(color)

    def test_site_color(self):
        self.assertIsNone(Site().theme_css)
        self.assertIn(".dark{", Site(primary_color="#00695c").theme_css)
