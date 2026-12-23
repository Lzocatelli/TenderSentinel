import unittest
from unittest.mock import patch

from app.services.auto_classifier import upsert_decision


@patch("app.services.auto_classifier.release_connection")
@patch("app.services.auto_classifier.get_connection")
class TestUpsertDecision(unittest.TestCase):
    def run_upsert(self, get_connection, rowcount):
        cur = get_connection.return_value.cursor.return_value
        cur.fetchone.return_value = ("go",)
        cur.rowcount = rowcount
        upsert_decision(1, 2, "skip", auto_classified=True)
        return [call.args[0] for call in cur.execute.call_args_list]

    def test_automatic_decision_only_replaces_automatic_ones(self, get_connection, _release):
        upsert = self.run_upsert(get_connection, rowcount=1)[1]
        self.assertIn("WHERE opportunity_decisions.auto_classified OR NOT EXCLUDED.auto_classified", upsert)

    def test_logs_a_change_that_was_saved(self, get_connection, _release):
        self.assertIn("decision_history", self.run_upsert(get_connection, rowcount=1)[-1])

    def test_does_not_log_a_change_that_was_not_saved(self, get_connection, _release):
        queries = self.run_upsert(get_connection, rowcount=0)
        self.assertFalse(any("decision_history" in q for q in queries))


if __name__ == "__main__":
    unittest.main()
