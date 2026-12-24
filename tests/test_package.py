from pathlib import Path

from django.test import SimpleTestCase

import material

ROOT = Path(__file__).parents[1]


class Test(SimpleTestCase):
    def test_one_version(self):
        self.assertIn(
            f'\nversion = "{material.__version__}" ',
            (ROOT / "pyproject.toml").read_text(),
        )

    def test_catalogs_are_compiled(self):
        for source in ROOT.glob("material/locale/*/LC_MESSAGES/*.po"):
            with self.subTest(source=source):
                self.assertTrue(source.with_suffix(".mo").exists())
