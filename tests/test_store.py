import concurrent.futures
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from reviewrelay.store import Conflict, Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name, "state", "relay.db")
        self.store = Store(self.db)
        self.agent = self.credential("agent")["id"]
        self.reviewer = self.credential("reviewer")["id"]

    def credential(self, role):
        return self.store.authenticate(self.store.issue(role, role.capitalize()))

    def request(self, kind="approval", ttl=600):
        return self.store.create(self.agent, kind, "Check input", "Exact input", ttl)

    def test_competing_approvals_commit_once(self):
        request = self.request()["id"]
        barrier = threading.Barrier(2)

        def decide(decision):
            barrier.wait()
            try:
                return self.store.decide(request, self.reviewer, decision)["status"]
            except Conflict:
                return "conflict"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(decide, ("approved", "denied")))
        self.assertEqual(results.count("conflict"), 1)
        final = self.store.get(request)
        self.assertIn(final["status"], results)
        self.assertEqual(final["reviewer_id"], self.reviewer)
        self.assertIsNotNone(final["decided_at"])

    def test_expiry_survives_restart_and_blocks_late_action_and_notice(self):
        self.store.add_route("Room", "slack", "https://example.org/a")
        with patch("reviewrelay.store.time.time", return_value=1000):
            request = self.request(ttl=10)["id"]
        store = Store(self.db)
        with patch("reviewrelay.store.time.time", return_value=1010):
            with self.assertRaises(Conflict):
                store.decide(request, self.reviewer, "approved")
            self.assertIsNone(store.claim_delivery())
            self.assertEqual(store.get(request)["status"], "expired")
            self.assertEqual(store.inbox()[0]["deliveries"][0]["status"], "cancelled")

    def test_only_authorized_reviewer_can_decide_and_agent_owns_cancellation(self):
        other = self.credential("agent")["id"]
        request = self.request()["id"]
        with self.assertRaises(KeyError):
            self.store.cancel(request, other)
        with self.assertRaises(PermissionError):
            self.store.decide(request, self.agent, "approved")
        with self.assertRaises(PermissionError):
            self.store.decide(request, self.credential("admin")["id"], "approved")
        self.store.revoke(self.reviewer)
        with self.assertRaises(PermissionError):
            self.store.decide(request, self.reviewer, "approved")
        self.assertEqual(self.store.cancel(request, self.agent)["status"], "cancelled")
        with self.assertRaises(Conflict):
            self.store.decide(request, self.credential("reviewer")["id"], "approved")

    def test_agent_revocation_retires_capability_and_pending_requests(self):
        token = self.store.issue("agent", "Build")
        owner = self.store.authenticate(token)["id"]
        request = self.store.create(owner, "approval", "Deploy", "staging", 40)
        self.store.revoke(owner)
        self.assertIsNone(self.store.authenticate(token))
        self.assertNotIn(owner, [item["id"] for item in self.store.identities()])
        with self.assertRaises(PermissionError):
            self.store.create(owner, "approval", "Deploy", "production", 40)
        with self.assertRaises(Conflict):
            self.store.decide(request["id"], self.reviewer, "approved")
        with sqlite3.connect(self.db) as db:
            self.assertNotIn(token, "\n".join(db.iterdump()))

    def test_fanout_snapshots_and_revocation_cancel_retries(self):
        first = self.store.add_route("First", "slack", "https://example.org/one")
        self.store.add_route("Second", "discord", "https://example.org/two")
        self.assertNotIn("url", self.store.routes()[0])
        request = self.request()
        self.store.add_route("Later", "teams", "https://example.org/three")
        first_job = self.store.claim_delivery()
        self.assertEqual(first_job["url"], "https://example.org/one")
        self.store.finish_delivery(first_job["id"], False)
        self.store.remove_route(first)
        second_job = self.store.claim_delivery()
        self.assertEqual(second_job["url"], "https://example.org/two")
        self.store.finish_delivery(second_job["id"], True)
        self.assertIsNone(self.store.claim_delivery())
        self.assertEqual(self.store.get(request["id"])["deliveries"], [
            {"route_name": "First", "status": "cancelled"},
            {"route_name": "Second", "status": "delivered"},
        ])

    def test_outbox_recovers_after_abandoned_attempt_and_eventually_stops(self):
        self.store.add_route("Room", "slack", "https://example.org/a")
        with patch("reviewrelay.store.time.time", return_value=1000):
            request = self.request()
            first = self.store.claim_delivery()
        with patch("reviewrelay.store.time.time", return_value=1001):
            self.assertIsNone(self.store.claim_delivery())
        for moment in (1060, 1070, 1090):
            restarted = Store(self.db)
            with patch("reviewrelay.store.time.time", return_value=moment):
                retried = restarted.claim_delivery()
                self.assertEqual(retried, first)
                restarted.finish_delivery(first["id"], False)
        with patch("reviewrelay.store.time.time", return_value=1300):
            self.assertIsNone(self.store.claim_delivery())
            self.assertEqual(self.store.get(request["id"])["deliveries"][0]["status"], "failed")

    def test_pending_cap_and_bounded_inbox(self):
        requests = [self.request()["id"] for _ in range(100)]
        with self.assertRaisesRegex(ValueError, "100 pending"):
            self.request()
        self.store.decide(requests[0], self.reviewer, "approved")
        newest = self.request()["id"]
        inbox = self.store.inbox()
        self.assertEqual(len(inbox), 100)
        self.assertEqual(inbox[0]["id"], newest)
        self.assertNotIn("detail", inbox[0])
        self.assertNotIn("answer", inbox[0])
        self.assertEqual(self.store.get(requests[0])["status"], "approved")

    def test_route_cap_invalid_unicode_and_revoked_administrator(self):
        admin = self.credential("admin")["id"]
        for i in range(32):
            self.store.add_route(str(i), "slack", "https://example.org/hook", admin_id=admin)
        with self.assertRaisesRegex(ValueError, "32 destinations"):
            self.store.add_route("Extra", "slack", "https://example.org/extra", admin_id=admin)
        with self.assertRaisesRegex(ValueError, "invalid Unicode"):
            self.store.create(self.agent, "question", chr(0xDFFF), "", 100)
        self.store.revoke(admin)
        with self.assertRaises(PermissionError):
            self.store.issue("reviewer", "Stale admin", admin_id=admin)

    def test_question_requires_written_answer_and_shared_inbox_returns_history(self):
        question = self.request("question")
        for decision, answer in [("approved", ""), ("answered", " "), ("answered", "a" * 8193)]:
            with self.assertRaises(ValueError):
                self.store.decide(question["id"], self.reviewer, decision, answer)
        self.store.decide(question["id"], self.reviewer, "answered", "Tomorrow")
        pending = self.request()
        self.assertEqual([item["id"] for item in self.store.inbox()], [pending["id"], question["id"]])
        self.assertEqual(self.store.get(question["id"])["answer"], "Tomorrow")


if __name__ == "__main__":
    unittest.main()
