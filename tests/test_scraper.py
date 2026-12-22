"""The scraper's SAM.gov key (never leaked, never silently missing) and fetch limit."""
import os
import traceback
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, Mock, patch

import requests

from app import config, scraper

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


class TestMissingApiKey(unittest.TestCase):
    def test_raises_without_calling_sam(self):
        for env in ({}, {"SAM_API_KEY": ""}):
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(scraper.requests, "get") as get:
                with self.assertRaisesRegex(RuntimeError, "SAM_API_KEY not set"):
                    scraper.fetch_opportunities()
                get.assert_not_called()


class TestPagination(unittest.TestCase):
    """SAM.gov's `offset` is a page number, not a count of records to skip."""

    def fetch(self, total, available=None):
        """Runs against a fake SAM.gov holding `available` of the `total` it reports."""
        records = list(range(total if available is None else available))

        def get(url, params, timeout):
            start = params["offset"] * params["limit"]
            page = records[start:start + params["limit"]]
            return Mock(status_code=200, json=lambda: {"totalRecords": total, "opportunitiesData": page})

        with patch.dict(os.environ, {"SAM_API_KEY": KEY}), patch.object(scraper.time, "sleep"), \
                patch.object(scraper.requests, "get", side_effect=get) as request:
            return scraper.fetch_opportunities(), request.call_count

    def test_reads_every_page(self):
        for total, calls in ((0, 1), (999, 1), (1000, 1), (1001, 2), (3208, 4)):
            with self.subTest(total=total):
                self.assertEqual(self.fetch(total), (list(range(total)), calls))

    def test_incomplete_fetch_is_logged(self):
        with self.assertLogs(scraper.logger, "WARNING") as logs:
            results, _ = self.fetch(3208, available=1000)
        self.assertEqual(len(results), 1000)
        self.assertIn("got 1000 of 3208", logs.output[0])


class TestFetchClaim(unittest.TestCase):
    """The SQL itself needs Postgres; these cover the Python around it."""

    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.conn.__exit__.return_value = False
        self.release = self.start(patch.object(scraper, "release_connection"))
        self.start(patch.object(scraper, "get_connection", return_value=self.conn))

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_claim_is_the_time_stored(self):
        now = datetime.now(timezone.utc)
        self.cur.fetchone.return_value = (now,)
        with patch.object(scraper, "SAM_MIN_FETCH_INTERVAL_HOURS", 3):
            self.assertEqual(scraper.claim_sam_fetch(), now)
        self.assertEqual(self.cur.execute.call_args.args[1], (3,))
        self.release.assert_called_once_with(self.conn)

    def test_no_claim_when_fetched_recently(self):
        self.cur.fetchone.return_value = None
        self.assertIsNone(scraper.claim_sam_fetch())

    def test_database_errors_are_logged_not_raised(self):
        self.cur.execute.side_effect = RuntimeError("no such table")
        for call in (scraper.claim_sam_fetch, lambda: scraper.release_sam_fetch("claim"),
                     scraper.record_sam_fetch):
            self.release.reset_mock()
            with self.assertLogs(scraper.logger, "ERROR"):
                self.assertIsNone(call())
            self.release.assert_called_once_with(self.conn)


class TestFetchIntervalSetting(unittest.TestCase):
    def test_values(self):
        for raw, expected in ((None, 6), ("", 6), ("12", 12), (" 1 ", 1)):
            env = {} if raw is None else {"SAM_MIN_FETCH_INTERVAL_HOURS": raw}
            with self.subTest(raw=raw), patch.dict(os.environ, env, clear=True):
                self.assertEqual(config._sam_fetch_interval_hours(), expected)

    def test_invalid_values_warn_and_use_the_default(self):
        for raw in ("six", "1.5", "0", "-2"):
            with self.subTest(raw=raw), self.assertLogs(config.logger, "WARNING"), \
                    patch.dict(os.environ, {"SAM_MIN_FETCH_INTERVAL_HOURS": raw}):
                self.assertEqual(config._sam_fetch_interval_hours(), 6)


if __name__ == "__main__":
    unittest.main()
