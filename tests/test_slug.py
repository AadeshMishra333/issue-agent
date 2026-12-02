import unittest

from solution.slug import is_valid_slug


class SlugTests(unittest.TestCase):
    def test_valid_slugs(self):
        for text in ("hello", "a-12", "123", "a-b-c"):
            with self.subTest(text=text):
                self.assertIs(is_valid_slug(text), True)

    def test_invalid_slugs(self):
        for text in ("", "-abc", "abc-", "a--b", "Hello", "café",
                     "hello\n", "a_b", "a b"):
            with self.subTest(text=text):
                self.assertIs(is_valid_slug(text), False)


if __name__ == "__main__":
    unittest.main()
