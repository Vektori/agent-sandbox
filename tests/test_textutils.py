import unittest

from app.textutils import slugify, word_count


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


if __name__ == "__main__":
    unittest.main()
