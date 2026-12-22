import os
import unittest
from unittest.mock import Mock, patch

import requests

from app import alertas

RESEND = {"RESEND_API_KEY": "re_fake", "RESEND_FROM_EMAIL": "TenderSentinel <alerts@example.com>"}
SENDGRID = {"SENDGRID_API_KEY": "SG.fake", "SENDGRID_FROM_EMAIL": "old@example.com"}


class TestSendEmail(unittest.TestCase):
    def send(self, env, **post_behavior):
        with patch.dict(os.environ, env, clear=True), \
                patch.object(alertas, "logger"), \
                patch.object(alertas.requests, "post", **post_behavior) as post:
            return alertas.send_email("client@example.com", "Hi", "<p>Body</p>"), post

    def test_resend_request(self):
        sent, post = self.send(RESEND, return_value=Mock(status_code=200))
        self.assertTrue(sent)
        self.assertEqual(post.call_args.args, ("https://api.resend.com/emails",))
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer re_fake")
        self.assertEqual(post.call_args.kwargs["json"], {
            "from": "TenderSentinel <alerts@example.com>", "to": ["client@example.com"],
            "subject": "Hi", "html": "<p>Body</p>",
        })

    def test_resend_failure_returns_false_without_trying_sendgrid(self):
        for behavior in ({"return_value": Mock(status_code=403, text="domain not verified")},
                         {"side_effect": requests.exceptions.Timeout()}):
            sent, post = self.send({**RESEND, **SENDGRID}, **behavior)
            self.assertFalse(sent)
            post.assert_called_once()

    def test_sendgrid_still_used_until_resend_is_fully_configured(self):
        for env in (SENDGRID, {**SENDGRID, "RESEND_API_KEY": "re_fake"}):
            sent, post = self.send(env, return_value=Mock(status_code=202))
            self.assertTrue(sent)
            self.assertIn("sendgrid.com", post.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
