import unittest

from app.textutils import is_palindrome, slugify, word_count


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


class TestIsPalindrome(unittest.TestCase):
    def test_simple(self):
        self.assertTrue(is_palindrome("Saippuakauppias"))

    def test_punctuation_and_case(self):
        self.assertTrue(is_palindrome("A man, a plan, a canal: Panama"))

    def test_empty(self):
        self.assertTrue(is_palindrome(""))
        self.assertTrue(is_palindrome(" ,. "))

    def test_not_palindrome(self):
        self.assertFalse(is_palindrome("Hello"))

    def test_single_char(self):
        self.assertTrue(is_palindrome("a"))

    def test_digits_and_umlauts(self):
        self.assertTrue(is_palindrome("12321"))
        self.assertTrue(is_palindrome("Äiti, itä"))

    def test_casefold_multichar(self):
        self.assertTrue(is_palindrome("ßs"))


if __name__ == "__main__":
    unittest.main()
