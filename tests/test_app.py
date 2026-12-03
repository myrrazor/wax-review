"""Exercise the HTTP contract via real sockets, with all outbound chat traffic simulated."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from wax_review.__main__ import main
from wax_review.server import make_server, work
from wax_review.store import Store


class BrokerTest(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.store = Store(data.name + "/test.db")
        self.keys = {r: self.store.issue(r, r) for r in ("agent", "reviewer", "admin")}
        self.keys["other"] = self.store.issue("agent", "Other project")
        self.server = make_server("127.0.0.1", 0, self.store)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, role, verb, path, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            hdr = {"Content-Type": "application/json", **(headers or {})}
            if role:
                hdr["Authorization"] = "Bearer " + self.keys[role]
            conn.request(verb, path, json.dumps(body) if body is not None else None, hdr)
            res = conn.getresponse()
            payload = res.read()
            return res.status, json.loads(payload) if "application/json" in res.getheader("Content-Type", "") else payload
        finally:
            conn.close()

    def test_private_fanout_and_first_decision(self):
        urls = ["https://hooks.slack.com/services/T11/B22/secret", "https://discord.com/api/webhooks/123456789012345678/secret"]
        for provider, url in zip(("slack", "discord"), urls):
            self.assertEqual(self.call("admin", "POST", "/api/routes", {"name":provider, "provider":provider, "url":url})[0], 201)
        self.assertNotIn("secret", json.dumps(self.call("admin", "GET", "/api/routes")))
        status, req = self.call("agent", "POST", "/api/requests", {"kind":"approval", "title":"Edit invoice", "detail":"private input"})
        self.assertEqual(status, 201)
        path = "/api/requests/" + req["id"]
        stop = threading.Event()
        posted = []
        def capture(provider, url, kind, review_url):
            posted.append((provider, kind, review_url))
        with patch("wax_review.delivery.send", side_effect=capture):
            worker = threading.Thread(target=work, args=(self.store, self.server.origin, stop))
            worker.start()
            try:
                deadline = time.monotonic() + 3
                while len(posted) < 2 and time.monotonic() < deadline:
                    time.sleep(.01)
            finally:
                stop.set()
                worker.join(3)
        self.assertEqual(set(posted), {(p, "approval", self.server.origin + "/r/" + req["id"]) for p in ("slack","discord")})
        self.assertEqual(self.call(None, "GET", path)[0], 401)
        self.assertEqual(self.call("other", "GET", path)[0], 404)
        for role in ("admin", "agent"):
            self.assertEqual(self.call(role, "POST", path+"/decision", {"decision":"approved"})[0], 403)
        self.assertEqual(self.call("reviewer", "GET", path)[1]["detail"], "private input")
        with ThreadPoolExecutor(2) as ex:
            codes = list(ex.map(lambda decision: self.call("reviewer", "POST", path+"/decision", {"decision":decision})[0], ("approved","denied")))
        self.assertEqual(sorted(codes), [200, 409])
        record = self.call("agent", "GET", path)[1]
        self.assertEqual(record["reviewer_name"], "reviewer")
        self.assertIn(record["status"], ("approved","denied"))

    def test_duplicate_submission_never_reissues_a_closed_request(self):
        headers = {"Idempotency-Key": "release-attempt-1"}
        body = {"kind": "approval", "title": "Review a release"}
        code, original = self.call("agent", "POST", "/api/requests", body, headers)
        self.assertEqual(code, 201)
        path = "/api/requests/" + original["id"]
        self.assertEqual(self.call("reviewer", "POST", path + "/decision", {"decision": "denied"})[0], 200)
        code, duplicate = self.call("agent", "POST", "/api/requests", {**body, "title": "Changed"}, headers)
        self.assertEqual(code, 409)
        self.assertEqual(duplicate["request_id"], original["id"])
        self.assertNotIn("status", duplicate)
        self.assertEqual(len(self.call("admin", "GET", "/api/requests")[1]), 1)
        self.assertEqual(self.call("agent", "GET", path)[1]["status"], "denied")
        self.assertEqual(self.call("agent", "POST", "/api/requests", body, {"Idempotency-Key": "bad key"})[0], 400)

    def test_ambiguous_decision_body_is_rejected_without_closing_request(self):
        _, request = self.call("agent", "POST", "/api/requests", {"kind": "approval", "title": "Review changes"})
        path = "/api/requests/" + request["id"]
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request("POST", path + "/decision", b'{"decision":"denied","decision":"approved"}',
                         {"Content-Type": "application/json", "Authorization": "Bearer " + self.keys["reviewer"]})
            res = conn.getresponse()
            self.assertEqual(res.status, 400)
            res.read()
        finally:
            conn.close()
        self.assertEqual(self.call("agent", "GET", path)[1]["status"], "pending")

    def test_question_and_revocation(self):
        _, key = self.call("admin","POST","/api/identities", {"name":"Ada","role":"reviewer"})
        self.keys["ada"] = key["token"]
        actor = self.call("ada", "GET", "/api/me")[1]
        _, req = self.call("agent", "POST","/api/requests", {"kind":"question","title":"Which branch?"})
        path = "/api/requests/" + req["id"]
        self.assertEqual(self.call("ada","POST",path+"/decision", {"decision":"answered","answer":"main"})[0],200)
        self.assertEqual(self.call("agent","GET",path)[1]["answer"], "main")
        self.assertEqual(self.call("admin","DELETE","/api/identities/"+actor["id"])[0],200)
        self.assertEqual(self.call("ada","GET",path)[0],401)

    def test_browser_cookie_needs_origin_and_revocation_ends_it(self):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request("POST", "/api/session", headers={"Authorization": "Bearer " + self.keys["reviewer"]})
            res = conn.getresponse()
            self.assertEqual(res.status, 200)
            cookie = res.getheader("Set-Cookie")
            self.assertIn("HttpOnly", cookie)
            self.assertNotIn(self.keys["reviewer"], cookie)
            res.read()
        finally:
            conn.close()
        headers = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.call(None, "GET", "/api/me", headers=headers)[0], 200)
        req = self.call("agent", "POST", "/api/requests", {"title":"test", "kind":"approval"})[1]
        path = "/api/requests/" + req["id"] + "/decision"
        self.assertEqual(self.call(None, "POST", path, {"decision":"approved"}, headers)[0], 403)
        headers["Origin"] = self.server.origin
        self.assertEqual(self.call(None, "POST", path, {"decision":"denied"}, headers)[0], 200)
        reviewer_id = self.call(None, "GET", "/api/me", headers=headers)[1]["id"]
        self.call("admin", "DELETE", "/api/identities/" + reviewer_id)
        self.assertEqual(self.call(None, "GET", "/api/me", headers=headers)[0], 401)

    def test_rejects_untrusted_browser_and_host(self):
        for name, value, expected in (("Origin","https://outside.example",403), ("Host","outside.example",400)):
            self.assertEqual(self.call("admin","GET","/api/identities",headers={name:value})[0],expected)
        self.assertEqual(self.call("agent","GET","/api/identities")[0],403)
        self.assertEqual(self.call("reviewer","GET","/api/routes")[0],403)
        self.assertEqual(self.call("agent","POST","/api/requests", {"kind":"approval", "title":"a","agent_id":"other"})[0],400)
        self.assertEqual(self.call("admin","POST","/api/routes", {"provider":"slack","name":"bad","url":"https://localhost/"})[0],400)

    def test_second_administrator_can_revoke_the_first(self):
        first = self.call("admin", "GET", "/api/me")[1]
        self.keys["second"] = self.store.issue("admin", "Second administrator")
        status, body = self.call("second", "DELETE", "/api/identities/" + first["id"])
        self.assertEqual(status, 200)
        self.assertEqual(body, {"revoked": True})
        self.assertEqual(self.call("admin", "GET", "/api/me")[0], 401)
        self.assertEqual(self.call("second", "GET", "/api/me")[1]["role"], "admin")

    def test_administrator_cannot_revoke_self(self):
        self.keys["second"] = self.store.issue("admin", "Second administrator")
        me = self.call("admin", "GET", "/api/me")[1]
        status, body = self.call("admin", "DELETE", "/api/identities/" + me["id"])
        self.assertEqual(status, 400)
        self.assertIn("another administrator", body["error"].lower())
        self.assertEqual(self.call("admin", "GET", "/api/me")[0], 200)
        self.assertEqual(self.call("second", "GET", "/api/me")[0], 200)

    def test_last_administrator_cannot_be_revoked(self):
        me = self.call("admin", "GET", "/api/me")[1]
        status, body = self.call("admin", "DELETE", "/api/identities/" + me["id"])
        self.assertEqual(status, 400)
        self.assertIn("active administrator", body["error"].lower())
        self.assertEqual(self.call("admin", "GET", "/api/me")[0], 200)
        with self.assertRaisesRegex(ValueError, "active administrator"):
            self.store.revoke(me["id"])
        self.assertEqual(self.store.active_identity(me["id"])["role"], "admin")

    def test_access_page_offers_revoke_for_another_administrator(self):
        source = Path(__file__).resolve().parents[1].joinpath("wax_review", "static", "app.js").read_text()
        start = source.index("function accessPage")
        body = source[start:source.index("if (sessionChanges)", start)]
        self.assertNotIn('person.role === "admin"', body)
        self.assertIn("person.id === me.id", body)
        self.assertIn('"Revoke"', body)

    def test_admin_key_rotation_rejects_the_previous_key(self):
        previous_mask = os.umask(0o077)
        os.umask(previous_mask)
        self.addCleanup(os.umask, previous_mask)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "relay.sqlite3"
        Store(database)

        def command():
            output = StringIO()
            with redirect_stdout(output):
                status = main(["--data", directory.name, "admin-key"])
            self.assertEqual(status, 0)
            key = output.getvalue().splitlines()[-1]
            self.assertTrue(key.startswith("rr_"))
            self.assertEqual(len(key), 46)
            return key

        first = command()
        store = Store(database)
        self.assertEqual(store.authenticate(first)["role"], "admin")
        extra = store.issue("admin", "Extra administrator")
        agent = store.issue("agent", "Build")
        server = make_server("127.0.0.1", 0, store)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        def request(key):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                conn.request("GET", "/api/me", headers={"Authorization": "Bearer " + key})
                res = conn.getresponse()
                payload = res.read()
                return res.status, payload
            finally:
                conn.close()

        second = command()
        self.assertEqual(request(first)[0], 401)
        self.assertIsNone(store.authenticate(extra))
        status, payload = request(second)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["role"], "admin")
        self.assertEqual(store.authenticate(agent)["role"], "agent")
        admins = [item for item in store.identities() if item["role"] == "admin"]
        self.assertEqual(len(admins), 1)
