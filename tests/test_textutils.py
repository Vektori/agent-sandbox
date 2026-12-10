import unittest

from app.textutils import slugify, truncate, word_count


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_extra_spaces(self):
        self.assertEqual(slugify("  Hello   World  "), "hello-world")


class TestWordCount(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(word_count("yksi kaksi kolme"), 3)

    def test_empty(self):
        self.assertEqual(word_count(""), 0)


class TestTruncate(unittest.TestCase):
    def test_shortened(self):
        self.assertEqual(truncate("Hello World", 5), "Hell…")

    def test_exact_length(self):
        self.assertEqual(truncate("abcde", 5), "abcde")

    def test_shorter_than_n(self):
        self.assertEqual(truncate("abc", 10), "abc")

    def test_empty(self):
        self.assertEqual(truncate("", 3), "")
        self.assertEqual(truncate("", 0), "")

    def test_n_zero(self):
        self.assertEqual(truncate("abc", 0), "")

    def test_n_one(self):
        self.assertEqual(truncate("abc", 1), "…")
        self.assertEqual(truncate("a", 1), "a")

    def test_negative(self):
        with self.assertRaises(ValueError):
            truncate("abc", -1)


if __name__ == "__main__":
    unittest.main()
