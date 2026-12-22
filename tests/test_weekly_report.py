"""The production job sends the weekly report on Mondays, once per client, whatever else fails."""
import os
import unittest
from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

import main
from app import relatorio, utils

MONDAY = date(2026, 12, 21)
TUESDAY = date(2026, 12, 22)


class TestNewYorkToday(unittest.TestCase):
    def today_at(self, *utc):
        instant = datetime(*utc, tzinfo=timezone.utc)
        with patch.object(utils, "datetime", Mock(now=instant.astimezone)):
            return utils.new_york_today()

    def test_uses_new_york_date_not_utc(self):
        # Winter: New York is UTC-5
        self.assertEqual(self.today_at(2026, 12, 21, 4, 59), date(2026, 12, 20))
        self.assertEqual(self.today_at(2026, 12, 21, 5, 0), MONDAY)
        self.assertEqual(self.today_at(2026, 12, 22, 4, 59), MONDAY)
        # Summer: UTC-4
        self.assertEqual(self.today_at(2026, 7, 6, 4, 0), date(2026, 7, 6))


@patch.dict(os.environ, {"ADMIN_EMAIL": "admin@example.com"})
class TestMain(unittest.TestCase):
    def setUp(self):
        self.calls = Mock()
        self.calls.fetch_opportunities.return_value = ["opp"]
        self.calls.save_opportunities.return_value = 1
        for name in ("fetch_opportunities", "record_sam_fetch", "save_opportunities",
                     "dispatch_alerts", "generate_weekly_report", "send_email"):
            self.patch_main(name, getattr(self.calls, name))
        self.patch_main("logger", Mock())
        self.set_today(MONDAY)

    def patch_main(self, name, value):
        patcher = patch.object(main, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_today(self, day):
        self.patch_main("new_york_today", Mock(return_value=day))

    def call_names(self):
        return [c[0] for c in self.calls.mock_calls]

    def test_monday_runs_report_after_daily_part(self):
        self.assertEqual(main.main(), 0)
        self.assertEqual(self.call_names(), [
            "fetch_opportunities", "record_sam_fetch", "save_opportunities",
            "dispatch_alerts", "generate_weekly_report",
        ])

    def test_other_days_skip_report(self):
        self.set_today(TUESDAY)
        self.assertEqual(main.main(), 0)
        self.calls.dispatch_alerts.assert_called_once()
        self.calls.generate_weekly_report.assert_not_called()

    def test_report_day_follows_new_york(self):
        self.patch_main("new_york_today", utils.new_york_today)
        for utc_hour, expected_calls in ((3, 0), (12, 1)):  # Sunday 22:00 / Monday 07:00 in New York
            instant = datetime(2026, 12, 21, utc_hour, tzinfo=timezone.utc)
            with patch.object(utils, "datetime", Mock(now=instant.astimezone)):
                main.main()
            self.assertEqual(self.calls.generate_weekly_report.call_count, expected_calls)

    def test_report_runs_when_fetch_fails(self):
        self.calls.fetch_opportunities.side_effect = RuntimeError("SAM.gov down")
        self.assertEqual(main.main(), 1)
        self.calls.record_sam_fetch.assert_not_called()
        self.calls.generate_weekly_report.assert_called_once()
        recipient, subject, body = self.calls.send_email.call_args.args
        self.assertEqual((recipient, subject), ("admin@example.com", "TenderSentinel — Daily job failure"))
        self.assertIn("SAM.gov down", body)

    def test_report_failure_is_reported(self):
        self.calls.generate_weekly_report.side_effect = RuntimeError("1 of 2 clients")
        self.assertEqual(main.main(), 1)
        self.calls.dispatch_alerts.assert_called_once()
        _, subject, body = self.calls.send_email.call_args.args
        self.assertEqual(subject, "TenderSentinel — Weekly report failure")
        self.assertIn("1 of 2 clients", body)

    def test_both_failures_are_reported_even_if_email_is_broken(self):
        self.calls.fetch_opportunities.side_effect = RuntimeError("SAM.gov down")
        self.calls.generate_weekly_report.side_effect = RuntimeError("1 of 2 clients")
        self.calls.send_email.side_effect = RuntimeError("Email configuration incomplete")
        self.assertEqual(main.main(), 1)
        self.assertEqual(self.calls.send_email.call_count, 2)
        self.assertEqual(main.logger.error.call_count, 2)

    def test_no_admin_email(self):
        self.calls.fetch_opportunities.side_effect = RuntimeError("SAM.gov down")
        with patch.dict(os.environ):
            del os.environ["ADMIN_EMAIL"]
            self.assertEqual(main.main(), 1)
        self.calls.send_email.assert_not_called()


class FakeDb:
    """Stands in for connection and cursor; only committed dates survive a rollback."""

    def __init__(self, client_ids, without_alerts=()):
        self.sent_on = dict.fromkeys(client_ids)
        self.pending = {}
        self.without_alerts = without_alerts
        self.result = []

    def cursor(self):
        return self

    def close(self):
        pass

    def execute(self, sql, params):
        if "UPDATE clientes" in sql:
            day, client_id = params
            self.pending[client_id] = day
        elif "FROM alertas_enviados" in sql:
            self.result = [] if params[0] in self.without_alerts else [
                ("sam-1", "Navy", "Cloud services", 1000, MONDAY, "https://sam.gov/1", None)
            ]
        else:
            self.result = [
                (i, f"Client {i}", f"c{i}@example.com", ["cloud"])
                for i, day in self.sent_on.items() if day != params[0]
            ]

    def fetchall(self):
        return self.result

    def commit(self):
        self.sent_on.update(self.pending)
        self.pending = {}

    def rollback(self):
        self.pending = {}


class TestGenerateWeeklyReport(unittest.TestCase):
    def run_report(self, db, send_email, today=MONDAY):
        with patch.object(relatorio, "get_connection", return_value=db), \
                patch.object(relatorio, "release_connection") as release, \
                patch.object(relatorio, "new_york_today", return_value=today), \
                patch.object(relatorio, "logger"), \
                patch.object(relatorio, "send_email", send_email):
            try:
                relatorio.generate_weekly_report()
            finally:
                release.assert_called_once_with(db)

    def recipients(self, send_email):
        return [c.args[0] for c in send_email.call_args_list]

    def test_not_sent_twice_on_the_same_day(self):
        db = FakeDb([1, 2])
        send_email = Mock(return_value=True)
        self.run_report(db, send_email)
        self.run_report(db, send_email)
        self.assertEqual(self.recipients(send_email), ["c1@example.com", "c2@example.com"])

        self.run_report(db, send_email, today=date(2026, 12, 28))
        self.assertEqual(send_email.call_count, 4)

    def test_not_marked_when_send_fails(self):
        db = FakeDb([1])
        with self.assertRaisesRegex(RuntimeError, "failed for 1 of 1 clients"):
            self.run_report(db, Mock(return_value=False))
        self.assertIsNone(db.sent_on[1])

        retry = Mock(return_value=True)
        self.run_report(db, retry)
        retry.assert_called_once()
        self.assertEqual(db.sent_on[1], MONDAY)

    def test_one_failing_client_does_not_stop_the_rest(self):
        for failure in (False, RuntimeError("Could not send to c2@example.com")):
            db = FakeDb([1, 2, 3])
            send_email = Mock(side_effect=[True, failure, True])
            with self.assertRaises(RuntimeError) as raised:
                self.run_report(db, send_email)
            self.assertEqual(str(raised.exception), "Weekly report failed for 1 of 3 clients")
            self.assertEqual(db.sent_on, {1: MONDAY, 2: None, 3: MONDAY})

    def test_client_without_alerts_gets_nothing(self):
        db = FakeDb([1], without_alerts=[1])
        send_email = Mock(return_value=True)
        self.run_report(db, send_email)
        send_email.assert_not_called()
        self.assertIsNone(db.sent_on[1])

    def test_connection_released_when_query_fails(self):
        db = FakeDb([1])
        db.execute = Mock(side_effect=RuntimeError("no such column"))
        with self.assertRaisesRegex(RuntimeError, "no such column"):
            self.run_report(db, Mock())


if __name__ == "__main__":
    unittest.main()
