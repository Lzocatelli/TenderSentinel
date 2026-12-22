"""Unit tests for app/utils.py"""
import unittest
from app.utils import safe_url


class TestSafeUrl(unittest.TestCase):
    def test_keeps_http_and_https(self):
        for url in ("https://sam.gov/opp/abc/view", "http://sam.gov/x?a=1&b=2"):
            self.assertEqual(safe_url(url), url)

    def test_rejects_script_and_data_schemes(self):
        for url in ("javascript:alert(1)", " JavaScript:alert(1)", "java\nscript:alert(1)",
                    "data:text/html,<script>1</script>", "vbscript:x"):
            self.assertEqual(safe_url(url), "", url)

    def test_rejects_missing_relative_and_malformed(self):
        for url in (None, "", "null", "/dashboard", "//evil.example", "https://", "http://[bad"):
            self.assertEqual(safe_url(url), "", url)


if __name__ == "__main__":
    unittest.main()
