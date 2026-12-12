import unittest

from app.textutils import (
    count_sentences,
    is_palindrome,
    normalize_whitespace,
    reading_time,
    slugify,
    strip_accents,
    truncate,
    word_count,
    word_frequencies,
)


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_extra_spaces(self):
        self.assertEqual(slugify("  Hello   World  "), "hello-world")

    def test_umlauts(self):
        self.assertEqual(slugify("Älä tee ÖLJYÄ"), "ala-tee-oljya")
        self.assertEqual(slugify("ÄÖÅ"), "aoa")

    def test_nfd_input(self):
        self.assertEqual(slugify("a\u0308"), "a")

    def test_other_accents_and_compat(self):
        self.assertEqual(slugify("é ñ"), "e-n")
        self.assertEqual(slugify("Foo™ ﬁx²"), "footm-fix2")

    def test_special_letters(self):
        self.assertEqual(slugify("Straße"), "strasse")
        self.assertEqual(slugify("Øresund"), "oresund")
        self.assertEqual(slugify("Æble Œuvre"), "aeble-oeuvre")

    def test_punctuation_removed(self):
        self.assertEqual(slugify("don't a!b"), "dont-ab")
        self.assertEqual(slugify("don\u2019t \u201cx\u201d \u2018y\u2019"), "dont-x-y")
        self.assertEqual(slugify("!?'\""), "")

    def test_repeated_dashes(self):
        self.assertEqual(slugify("a -- b"), "a-b")
        self.assertEqual(slugify("--a--"), "a")
        self.assertEqual(slugify("a_b"), "a-b")

    def test_empty_result(self):
        self.assertEqual(slugify(""), "")
        self.assertEqual(slugify("   "), "")
        self.assertEqual(slugify("日本語"), "")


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
        self.assertTrue(is_palindrome("Ää, kää"))

    def test_casefold_multichar(self):
        self.assertTrue(is_palindrome("ßs"))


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


class TestNormalizeWhitespace(unittest.TestCase):
    def test_example(self):
        self.assertEqual(normalize_whitespace("  a \t b\n\nc "), "a b c")

    def test_empty_and_only_whitespace(self):
        self.assertEqual(normalize_whitespace(""), "")
        self.assertEqual(normalize_whitespace(" \t\n\r \u00a0 "), "")

    def test_nbsp_and_unicode_spaces(self):
        self.assertEqual(normalize_whitespace("a\u00a0\u00a0b"), "a b")
        self.assertEqual(normalize_whitespace("\u00a0a\u2003b\u3000c\u00a0"), "a b c")

    def test_umlauts_preserved(self):
        self.assertEqual(normalize_whitespace("  äö \n å  Ä "), "äö å Ä")

    def test_no_change_needed(self):
        self.assertEqual(normalize_whitespace("a b c"), "a b c")

    def test_long_input(self):
        self.assertEqual(normalize_whitespace(" " * 10000 + "x" + "\n" * 10000 + "y"), "x y")


class TestWordFrequencies(unittest.TestCase):
    def test_case_and_punctuation(self):
        self.assertEqual(word_frequencies("Kissa kissa, KISSA!"), {"kissa": 3})

    def test_whitespace_and_umlauts(self):
        self.assertEqual(word_frequencies("Hää  hää\tjuhla"), {"hää": 2, "juhla": 1})

    def test_empty_and_only_punctuation(self):
        self.assertEqual(word_frequencies(""), {})
        self.assertEqual(word_frequencies("  \n "), {})
        self.assertEqual(word_frequencies("... !? ;: \"' ,"), {})

    def test_inner_punctuation_kept(self):
        self.assertEqual(word_frequencies("don't e.g. a-b, 3.14."), {"don't": 1, "e.g": 1, "a-b": 1, "3.14": 1})

    def test_nbsp_and_uppercase_umlauts(self):
        self.assertEqual(word_frequencies("Äiti\u00a0äiti: ÄITI?"), {"äiti": 3})

    def test_long_input(self):
        self.assertEqual(word_frequencies("a, " * 10000), {"a": 10000})


if __name__ == "__main__":
    unittest.main()


class TestReadingTime(unittest.TestCase):
    def test_empty_and_whitespace(self):
        self.assertEqual(reading_time(""), 0)
        self.assertEqual(reading_time(" \n\t "), 0)

    def test_rounds_up(self):
        self.assertEqual(reading_time("sana"), 1)
        self.assertEqual(reading_time("a " * 200), 1)
        self.assertEqual(reading_time("a " * 201), 2)
        self.assertEqual(reading_time("a " * 400), 2)

    def test_custom_wpm(self):
        self.assertEqual(reading_time("a b c d e", wpm=2), 3)

    def test_invalid_wpm(self):
        with self.assertRaises(ValueError):
            reading_time("a", wpm=0)
        with self.assertRaises(ValueError):
            reading_time("a", wpm=-5)
        with self.assertRaises(ValueError):
            reading_time("", wpm=0)


class TestCountSentences(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(count_sentences("Hei. Mitä kuuluu? Hyvää!"), 3)

    def test_missing_final_terminator(self):
        self.assertEqual(count_sentences("Hei. Mitä kuuluu"), 2)

    def test_single_sentence_without_terminator(self):
        self.assertEqual(count_sentences("Hei"), 1)

    def test_repeated_terminators_count_once(self):
        self.assertEqual(count_sentences("Mitä?! Ei... Joo!!!"), 3)

    def test_empty(self):
        self.assertEqual(count_sentences(""), 0)

    def test_whitespace_only(self):
        self.assertEqual(count_sentences(" \t\n\u00a0"), 0)

    def test_punctuation_only(self):
        self.assertEqual(count_sentences("...?!. !"), 0)

    def test_extra_whitespace_and_newlines(self):
        self.assertEqual(count_sentences("  Hei.\n\nMoi!  "), 2)

    def test_leading_terminators(self):
        self.assertEqual(count_sentences("... Hei"), 1)

    def test_digits_count_as_content(self):
        self.assertEqual(count_sentences("42"), 1)


class TestStripAccents(unittest.TestCase):
    def test_example(self):
        self.assertEqual(
            strip_accents("Crème brûlée, mañana, Ääkkönen"),
            "Creme brulee, manana, Aakkonen",
        )

    def test_empty(self):
        self.assertEqual(strip_accents(""), "")

    def test_plain_ascii_unchanged(self):
        self.assertEqual(strip_accents("Hello, World 123!"), "Hello, World 123!")

    def test_non_latin_and_emoji_unchanged(self):
        self.assertEqual(strip_accents("漢字 😀 한국어"), "漢字 😀 한국어")

    def test_already_decomposed_input(self):
        self.assertEqual(strip_accents("éñ"), "en")

    def test_uppercase(self):
        self.assertEqual(strip_accents("ÉÑÅÖ"), "ENAO")

    def test_non_decomposable_letters_unchanged(self):
        self.assertEqual(strip_accents("ßøæ"), "ßøæ")

    def test_strip_accents_preserves_compound_emoji(self):
        for emoji in ("1\ufe0f\u20e3", "\u2764\ufe0f", "\U0001f468\u200d\U0001f469"):
            self.assertEqual(strip_accents(emoji), emoji)
        self.assertEqual(strip_accents("é1\ufe0f\u20e3"), "e1\ufe0f\u20e3")
