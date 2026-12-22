"""Unit tests for app/utils.py"""
import unittest
from app.utils import csv_safe, safe_url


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


class TestCsvSafe(unittest.TestCase):
    def test_neutralizes_formulas(self):
        for text in ('=HYPERLINK("https://evil.example","Open")', "+1", "-1", "@SUM(A1)", "\t=1", "\r=1"):
            self.assertEqual(csv_safe(text), "'" + text)

    def test_leaves_normal_text_alone(self):
        for text in ("R&D \"A\" = B", "https://sam.gov/opp/1", ""):
            self.assertEqual(csv_safe(text), text)
        self.assertEqual(csv_safe(None), "")


if __name__ == "__main__":
    unittest.main()
