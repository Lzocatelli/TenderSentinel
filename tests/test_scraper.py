"""The SAM.gov key must never reach error messages (they are logged and emailed)."""
import os
import traceback
import unittest
from unittest.mock import Mock, patch

import requests

from app import scraper

KEY = "SAM-fake+key/123"
URL_IN_ERROR = "Max retries exceeded with url: /opportunities/v2/search?api_key=SAM-fake%2Bkey%2F123&limit=1"


@patch.dict(os.environ, {"SAM_API_KEY": KEY})
@patch.object(scraper.time, "sleep", Mock())
class TestApiKeyNotLeaked(unittest.TestCase):
    def failure_text(self, **get_behavior):
        """The full traceback, exactly as the scheduler logs and emails it."""
        with patch.object(scraper.requests, "get", **get_behavior):
            try:
                scraper.fetch_opportunities()
            except Exception:
                return traceback.format_exc()
        self.fail("fetch_opportunities() should have raised")

    def assert_no_key(self, text):
        self.assertNotIn(KEY, text)
        self.assertNotIn("SAM-fake%2Bkey%2F123", text)

    def test_connection_error(self):
        text = self.failure_text(side_effect=requests.exceptions.ConnectionError(URL_IN_ERROR))
        self.assert_no_key(text)
        self.assertIn("ConnectionError", text)
        self.assertIn("api_key=***&limit=1", text)

    def test_timeout_after_retries(self):
        text = self.failure_text(side_effect=requests.exceptions.ConnectTimeout(URL_IN_ERROR))
        self.assert_no_key(text)
        self.assertIn("did not respond after 3 attempts", text)

    def test_error_response_that_echoes_the_key(self):
        text = self.failure_text(return_value=Mock(status_code=403, text=f"Invalid key {KEY}"))
        self.assert_no_key(text)
        self.assertIn("status 403: Invalid key ***", text)


if __name__ == "__main__":
    unittest.main()
