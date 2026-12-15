"""Visible standard-library tests for slug generation."""

import unittest

from src.slug import slugify


class SlugTests(unittest.TestCase):
    def test_punctuation_collapses(self):
        self.assertEqual(slugify(" Release:  Ready?! ", 40), "release-ready")

    def test_diacritic_is_normalized(self):
        self.assertEqual(slugify("Café déjà vu", 40), "cafe-deja-vu")


if __name__ == "__main__":
    unittest.main()

