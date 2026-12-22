"""The "Search now" button: when it calls SAM.gov, and what it does when it doesn't."""
import unittest
from unittest.mock import MagicMock, patch

from app import scraper

# web.app migrates the database when imported; keep that away from any real one.
with patch("app.database.create_tables"):
    from web import app as web_app

MATCH = (7, "sam-7", "Navy", "Cloud services", None, "https://sam.gov/7")


class InlineThread:
    def __init__(self, target, args, daemon):
        self.start = lambda: target(*args)


class TestSearchNow(unittest.TestCase):
    def setUp(self):
        self.user = web_app.Client(1, "Ann", "ann@example.com", ["cloud"], "profissional")
        self.conn = MagicMock()
        # First query: matching opportunities. Second: the ones already emailed.
        self.conn.cursor.return_value.fetchall.side_effect = [[MATCH], []]

        self.start(patch.object(web_app.login_manager, "_user_callback", lambda _: self.user))
        self.start(patch.object(web_app.threading, "Thread", InlineThread))
        self.start(patch.object(web_app, "get_connection", return_value=self.conn))
        self.start(patch.object(web_app, "release_connection"))
        self.send_email = self.start(patch.object(web_app, "send_email", return_value=True))
        self.claim = self.start(patch.object(scraper, "claim_sam_fetch", return_value="claim"))
        self.release = self.start(patch.object(scraper, "release_sam_fetch"))
        self.fetch = self.start(patch.object(scraper, "fetch_opportunities", return_value=["opp"]))
        self.save = self.start(patch.object(scraper, "save_opportunities"))

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def click(self):
        """Press the button; returns the flash message."""
        client = web_app.app.test_client()
        with client.session_transaction() as session:
            session.update(_user_id="1", _fresh=True, _csrf_token="token")
        response = client.post("/search-now", data={"csrf_token": "token"})
        self.assertEqual((response.status_code, response.location), (302, "/dashboard"))
        with client.session_transaction() as session:
            return session["_flashes"][0][1]

    def test_fetches_saves_and_emails_when_allowed(self):
        self.click()
        self.save.assert_called_once_with(["opp"])
        self.release.assert_not_called()
        self.send_email.assert_called_once()

    def test_still_emails_matches_when_not_allowed_to_fetch(self):
        self.claim.return_value = None
        self.click()
        self.fetch.assert_not_called()
        self.save.assert_not_called()
        self.send_email.assert_called_once()

    def test_failed_fetch_releases_the_claim(self):
        self.fetch.side_effect = RuntimeError("SAM.gov returned status 403")
        with self.assertLogs(web_app.logger, "ERROR"):
            self.click()
        self.release.assert_called_once_with("claim")
        self.send_email.assert_not_called()

    def test_message_states_the_interval(self):
        for hours, text in ((6, "at most once every 6 hours."), (1, "at most once every hour.")):
            with self.subTest(hours=hours), \
                    patch.object(web_app, "SAM_MIN_FETCH_INTERVAL_HOURS", hours):
                self.conn.cursor.return_value.fetchall.side_effect = [[], []]
                self.assertIn(text, self.click())

    def test_no_keywords_asks_for_them_and_does_nothing_else(self):
        self.user.keywords = []
        self.assertIn("Add at least one keyword", self.click())
        self.claim.assert_not_called()
        self.fetch.assert_not_called()
        self.send_email.assert_not_called()


if __name__ == "__main__":
    unittest.main()
