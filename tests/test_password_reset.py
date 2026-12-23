import re
import unittest
from unittest.mock import MagicMock, patch

from werkzeug.security import check_password_hash

# web.app migrates the database when imported; keep that away from any real one.
with patch("app.database.create_tables"):
    from web import app as web_app


class InlineThread:
    def __init__(self, target, args, daemon):
        self.start = lambda: target(*args)


class FakeCursor:
    """Just enough of `clientes` for the reset flow."""
    def __init__(self, clients):
        self.clients = clients

    def execute(self, sql, params):
        if sql.startswith("UPDATE clientes SET senha"):
            self.clients[params[1]]["senha"] = params[0]
        elif "WHERE email" in sql:
            self.row = next(((i, c["nome"], c["senha"]) for i, c in self.clients.items()
                             if c["email"] == params[0]), None)
        else:
            client = self.clients.get(params[0])
            self.row = client and (client["senha"],)

    def fetchone(self):
        return self.row

    def close(self):
        pass


class TestPasswordReset(unittest.TestCase):
    def setUp(self):
        self.clients = {1: {"nome": "Ann <b>", "email": "ann@example.com", "senha": "old-hash"},
                        2: {"nome": "Bob", "email": "bob@example.com", "senha": None}}  # Google account
        conn = MagicMock()
        conn.cursor.side_effect = lambda: FakeCursor(self.clients)

        self.start(patch.object(web_app.limiter, "enabled", False))
        self.start(patch.object(web_app.threading, "Thread", InlineThread))
        self.start(patch.object(web_app, "get_connection", return_value=conn))
        self.start(patch.object(web_app, "release_connection"))
        self.send_email = self.start(patch.object(web_app, "send_email", return_value=True))
        self.http = web_app.app.test_client()
        with self.http.session_transaction() as session:
            session["_csrf_token"] = "t"

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def post(self, path, **form):
        return self.http.post(path, data={"csrf_token": "t", **form})

    def request_link(self, email="ann@example.com"):
        self.post("/forgot-password", email=email)
        return re.search(r'href="\S+?(/reset-password/[^"]+)"', self.send_email.call_args.args[2]).group(1)

    def choose(self, link, password="new-password", confirm=None):
        return self.post(link, nova_senha=password, confirmar_senha=confirm or password)

    def test_link_changes_the_password_once(self):
        link = self.request_link(" ANN@example.com ")
        self.assertEqual(self.http.get(link).status_code, 200)
        self.assertEqual(self.choose(link).location, "/login")
        self.assertTrue(check_password_hash(self.clients[1]["senha"], "new-password"))

        self.assertEqual(self.choose(link, "another-one").location, "/forgot-password")
        self.assertTrue(check_password_hash(self.clients[1]["senha"], "new-password"))

    def test_google_account_can_create_a_password(self):
        self.choose(self.request_link("bob@example.com"))
        self.assertTrue(check_password_hash(self.clients[2]["senha"], "new-password"))

    def test_same_answer_for_unknown_email(self):
        known = self.post("/forgot-password", email="ann@example.com")
        self.assertEqual(self.send_email.call_count, 1)
        unknown = self.post("/forgot-password", email="nobody@example.com")
        self.assertEqual(self.send_email.call_count, 1)
        self.assertEqual((known.status_code, known.location, known.data),
                         (unknown.status_code, unknown.location, unknown.data))

    def test_expired_or_altered_link_is_refused(self):
        link = self.request_link()
        with patch.object(web_app, "PASSWORD_RESET_MAX_AGE", -1):
            self.assertEqual(self.choose(link).location, "/forgot-password")
        self.assertEqual(self.choose(link[:-2] + "xx").location, "/forgot-password")
        self.assertEqual(self.clients[1]["senha"], "old-hash")

    def test_short_or_different_passwords_are_refused(self):
        link = self.request_link()
        self.assertIn(b"at least 8 characters", self.choose(link, "short").data)
        self.assertIn(b"do not match", self.choose(link, "new-password", "other-password").data)
        self.assertEqual(self.clients[1]["senha"], "old-hash")

    def test_page_does_not_leak_the_link(self):
        page = self.http.get(self.request_link())
        self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
        self.assertNotIn(b"googletagmanager", page.data)

    def test_email_escapes_the_name(self):
        self.request_link()
        self.assertIn("Ann &lt;b&gt;", self.send_email.call_args.args[2])


if __name__ == "__main__":
    unittest.main()
