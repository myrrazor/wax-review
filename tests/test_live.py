"""Notifications, deadline ordering and cancellable HTTP waits, entirely on loopback."""

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from tests.test_delivery import ENDPOINTS
from wax_review import delivery
from wax_review.server import make_server
from wax_review.store import Store

MESSAGE_ID = "123456789123456789"
LINK = "https://relay.example.com/r/8c42e7b15f204a9c8d710abcde789012"


class NotificationTests(unittest.TestCase):
    def test_actionable_notices_with_matching_reference_and_deadline(self):
        for provider in ENDPOINTS:
            for kind, prompt in (("question", "Answer question"), ("approval", "Review action")):
                with self.subTest(provider=provider, kind=kind):
                    target = delivery.Destination(ENDPOINTS[provider], "Release bot", 36001)
                    body = json.dumps(delivery._message(provider, kind, LINK, target))
                    for text in (LINK, "#8C42E7B1", "Release bot", prompt, "Due",
                                 "36001" if provider == "discord" else "10:00:01 UTC"):
                        self.assertIn(text, body)
                    self.assertNotIn("secret", body)
                    self.assertNotIn("secret", repr(target))

    def test_discord_only_edits_the_post_returned_by_the_same_webhook(self):
        url = ENDPOINTS["discord"]
        target = delivery.Destination(url, "Release bot", 36001)
        content = delivery._message("discord", "approval", LINK, target)["content"]
        ack = {"id": MESSAGE_ID, "webhook_id": url.split("/")[-2], "content": content}
        with patch.object(delivery, "_PinnedHTTPSConnection") as factory:
            conn = factory.return_value
            res = conn.getresponse.return_value
            res.status = 200
            for invalid in (b"not json", b"{" * 65537, b"[]",
                            json.dumps(dict(ack, id="invalid")).encode(),
                            json.dumps(dict(ack, webhook_id="other")).encode(),
                            json.dumps(dict(ack, content="another request")).encode()):
                res.read.return_value = invalid
                self.assertIsNone(delivery.send("discord", target, "approval", LINK))
            res.read.return_value = json.dumps(ack).encode()
            self.assertEqual(delivery.send("discord", target, "approval", LINK), MESSAGE_ID)
            self.assertTrue(conn.request.call_args.args[1].endswith("?wait=true"))
            edit = delivery.Destination(url, message_id=MESSAGE_ID)
            self.assertIsNone(delivery.send("discord", edit, "approval", LINK))
            method, path, raw, _ = conn.request.call_args.args
            self.assertEqual((method, path), ("PATCH", url.split("discord.com")[1] + "/messages/" + MESSAGE_ID))
            message = json.loads(raw)
            self.assertEqual(message["allowed_mentions"], {"parse": []})
            self.assertEqual(message["content"], "**Review closed**   `#8C42E7B1`\n[View outcome →](<" + LINK + ">)")
            with self.assertRaises(ValueError):
                delivery.send("discord", delivery.Destination(url, message_id="../bad"), "approval", LINK)


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "relay.sqlite3"
        self.store = Store(self.path)
        self.agent_key = self.store.issue("agent", "Private agent", chat_label="Release bot")
        self.reviewer_key = self.store.issue("reviewer", "Reviewer")
        self.agent = self.store.authenticate(self.agent_key)["id"]
        self.reviewer = self.store.authenticate(self.reviewer_key)["id"]

    def create(self, ttl=300):
        return self.store.create(self.agent, "approval", "Private title", "Private details", ttl)["id"]


class QueueTests(Workspace):
    def test_labels_are_admin_controlled_and_safe_for_chat_markup(self):
        for role, label in (("reviewer", "Reviewer"), ("agent", "@everyone"), ("agent", "x\ny"),
                            ("agent", "x" * 33), ("agent", "<link>"), ("agent", None)):
            with self.subTest(label=label), self.assertRaises(ValueError):
                self.store.issue(role, "Name", chat_label=label)
        self.store.add_route("Reviews", "slack", ENDPOINTS["slack"])
        run = self.create()
        self.assertEqual(self.store.inbox()[0]["chat_label"], "Release bot")
        job = self.store.claim_delivery()
        self.assertEqual(job["chat_label"], "Release bot")
        self.assertEqual(job["expires_at"], self.store.get(run)["expires_at"])
        self.assertNotIn("Private", str(job))

    def test_nearest_expiry_is_visible_even_beyond_inbox_limit(self):
        with patch("wax_review.store.time.time", return_value=1000):
            urgent = self.create(10)
            self.agent = self.store.authenticate(self.store.issue("agent", "Second agent"))["id"]
        with patch("wax_review.store.time.time", return_value=1001):
            submissions = [self.create() for _ in range(100)]
            inbox = self.store.inbox()
            # The public API returns newest first, including the urgent item
            # instead of the oldest low-priority one. The UI sorts this set.
            self.assertEqual([item["id"] for item in inbox], submissions[:0:-1] + [urgent])
            self.assertIsNone(inbox[0]["chat_label"])

    def test_late_acknowledgment_edits_once_after_restart_and_preserves_delivery(self):
        self.store.add_route("Reviews", "discord", ENDPOINTS["discord"])
        run = self.create()
        job = self.store.claim_delivery()
        self.store.decide(run, self.reviewer, "approved")
        self.assertIsNone(self.store.claim_update())
        self.store.finish_delivery(job["id"], 1, True, message_id=MESSAGE_ID)
        restarted = Store(self.path)
        self.assertIsNone(restarted.claim_delivery())
        edit = restarted.claim_update()
        self.assertEqual(edit["message_id"], MESSAGE_ID)
        self.assertIsNone(restarted.claim_update())
        restarted.finish_update(edit["id"], 1, True)
        self.assertIsNone(restarted.claim_update())
        self.assertEqual(restarted.get(run)["deliveries"][0]["status"], "delivered")

    def test_rate_limit_on_edit_applies_to_route_and_stale_worker_is_ignored(self):
        with patch("wax_review.store.time.time", return_value=1000):
            route = self.store.add_route("Reviews", "discord", ENDPOINTS["discord"])
            run = self.create()
            job = self.store.claim_delivery()
            self.store.finish_delivery(job["id"], 1, True, message_id=MESSAGE_ID)
            self.assertIsNone(self.store.claim_update())
            self.store.cancel(run, self.agent)
            edit = self.store.claim_update()
            self.store.finish_update(edit["id"], 1, False, retry_after=30)
            self.create()
        with patch("wax_review.store.time.time", return_value=1029):
            self.assertIsNone(self.store.claim_delivery())
            self.assertIsNone(self.store.claim_update())
        with patch("wax_review.store.time.time", return_value=1030):
            self.assertEqual(self.store.claim_update()["attempt"], 2)
            self.store.finish_update(edit["id"], 1, False, retry_after=300)
            self.assertIsNotNone(self.store.claim_delivery())
            self.store.remove_route(route)
        with patch("wax_review.store.time.time", return_value=1500):
            self.assertIsNone(self.store.claim_update())


class LiveHttpTests(Workspace):
    def setUp(self):
        super().setUp()
        self.server = make_server("127.0.0.1", 0, self.store)
        thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, token, path="", **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        try:
            if token:
                headers["Authorization"] = "Bearer " + token
            conn.request("GET", "/api/requests" + path, headers=headers)
            response = conn.getresponse()
            self.assertTrue(response.getheader("X-Wax-Time").isdigit())
            return response.status, response.getheader("X-Wax-Cursor"), json.loads(response.read())
        finally:
            conn.close()

    def during_wait(self, event, read, change):
        entered = threading.Event()
        wait = event.wait

        def observed(timeout):
            entered.set()
            return wait(timeout)

        with patch.object(event, "wait", observed), ThreadPoolExecutor(1) as pool:
            result = pool.submit(read)
            self.assertTrue(entered.wait(2))
            change()
            return result.result(timeout=2)

    def test_inbox_cursor_wakes_from_committed_submission_and_catches_intervening_change(self):
        status, cursor, initial = self.get(self.reviewer_key)
        self.assertEqual((status, initial), (200, []))
        self.assertTrue(cursor)
        read = lambda: self.get(self.reviewer_key, **{"X-Wax-Cursor": cursor})
        status, current, inbox = self.during_wait(self.store.changes[1], read, self.create)
        self.assertNotEqual(current, cursor)
        self.assertEqual((status, inbox[0]["status"]), (200, "pending"))
        self.store.cancel(inbox[0]["id"], self.agent)
        self.assertEqual(read()[2][0]["status"], "cancelled")

    def test_waiting_agent_wakes_and_foreign_request_stays_private(self):
        path = "/" + self.create()
        other = self.store.issue("agent", "Second agent")
        with patch.object(self.store.decisions, "wait", side_effect=AssertionError("foreign wait")):
            self.assertEqual(self.get(other, path, Prefer="wait=3")[:2], (404, None))
        status, cursor, result = self.during_wait(
            self.store.decisions, lambda: self.get(self.agent_key, path, Prefer="wait=3"),
            lambda: self.store.decide(path[1:], self.reviewer, "denied"))
        self.assertEqual((status, cursor, result["status"]), (200, None, "denied"))

    def test_logout_during_wait_cannot_return_private_content(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        self.addCleanup(conn.close)
        conn.request("POST", "/api/session", headers={"Authorization": "Bearer " + self.reviewer_key})
        response = conn.getresponse()
        cookie = response.getheader("Set-Cookie").split(";", 1)[0]
        self.assertEqual(json.loads(response.read())["id"], self.reviewer)
        _, cursor, _ = self.get(None, Cookie=cookie)
        self.assertTrue(cursor)

        def logout():
            conn.request("DELETE", "/api/session", headers={"Cookie": cookie, "Origin": self.server.origin})
            self.assertTrue(json.loads(conn.getresponse().read())["signed_out"])
            self.create()

        status, _, body = self.during_wait(
            self.store.changes[1], lambda: self.get(None, Cookie=cookie, **{"X-Wax-Cursor": cursor}), logout)
        self.assertEqual(status, 401)
        self.assertNotIn("Private", str(body))

    def test_wait_capacity_falls_back_to_ordinary_reads(self):
        self.server.wait_slots = threading.BoundedSemaphore(0)
        cursor = self.store.changes[0]
        self.assertEqual(self.get(self.reviewer_key, **{"X-Wax-Cursor": cursor}), (200, None, []))
        run = self.create()
        with patch.object(self.store, "wait_for_decision") as wait:
            self.assertEqual(self.get(self.agent_key, "/" + run, Prefer="wait=2")[2]["status"], "pending")
            wait.assert_not_called()
