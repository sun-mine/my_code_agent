"""Visible tests for the pagination repair."""

import unittest

from src.pagination import paginate


class PaginationTests(unittest.TestCase):
    def test_pages_are_one_based(self):
        values = ["a", "b", "c", "d"]
        self.assertEqual(paginate(values, 1, 2), ["a", "b"])
        self.assertEqual(paginate(values, 2, 2), ["c", "d"])

    def test_page_must_be_positive(self):
        with self.assertRaises(ValueError):
            paginate([1, 2], 0, 1)

    def test_input_is_not_modified(self):
        values = [[1], [2], [3]]
        self.assertEqual(paginate(values, 1, 2), [[1], [2]])
        self.assertEqual(values, [[1], [2], [3]])


if __name__ == "__main__":
    unittest.main()
