"""Black-box checks for separate requests, stale links, and competing reviewers."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import sqlite3
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from reviewrelay.server import dispatchers, make_server, work
from reviewrelay.store import Store


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name, "broker.db")
        self.start_broker()
        self.addCleanup(self.stop_broker)
        self.keys = {name: self.store.issue(role, name) for name, role in (
            ("caller", "agent"), ("Alice", "reviewer"), ("Bob", "reviewer"))}

    def start_broker(self):
        self.store = Store(self.database)
        self.server = make_server("127.0.0.1", 0, self.store, "https://relay.example")
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01})
        self.thread.start()

    def stop_broker(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)

    def call(self, actor, method, path, payload=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            body = json.dumps(payload) if payload is not None else None
            headers = {"Host": "relay.example", "Content-Type": "application/json",
                       "Authorization": "Bearer " + self.keys[actor]}
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, json.load(response)
        finally:
            connection.close()

    def submit(self, ttl=300):
        # Identical human-visible prompts may represent distinct invocations.
        status, request = self.call("caller", "POST", "/api/requests", {
            "kind": "approval", "title": "Publish release?", "detail": "git push origin main", "ttl": ttl})
        self.assertEqual(status, 201)
        return "/api/requests/" + request["id"]

    def get(self, path):
        status, record = self.call("caller", "GET", path)
        self.assertEqual(status, 200)
        return record

    def test_racing_chat_copies_cannot_cross_two_identical_live_requests(self):
        for route in ("slack", "discord"):
            self.store.add_route(route, route, "https://unused.example/" + route)
        first, second = self.submit(), self.submit()
        self.assertNotEqual(first, second)

        notices = Queue()
        stop = Event()
        def capture(provider, url, kind, link):
            notices.put((provider, link))
        with patch("reviewrelay.delivery.send", side_effect=capture):
            worker = Thread(target=work, args=(self.store, self.server.origin, stop))
            worker.start()
            try:
                copies = [notices.get(timeout=5) for _ in range(4)]
            finally:
                stop.set()
                worker.join(3)
        self.assertCountEqual(copies, [
            (provider, self.server.origin + "/r/" + path.rsplit("/", 1)[1])
            for path in (first, second) for provider in ("slack", "discord")])

        barrier = Barrier(4, timeout=5)
        def decide(copy):
            provider, link = copy
            path = "/api/requests/" + urlsplit(link).path.split("/")[-1]
            actor = "Alice" if provider == "slack" else "Bob"
            decision = "approved" if (provider == "slack") == (path == first) else "denied"
            note = f"{provider} on {path}"
            barrier.wait()
            status, _ = self.call(actor, "POST", path + "/decision", {"decision": decision, "answer": note})
            return path, status, (actor, decision, note)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(decide, copies))
        self.stop_broker()
        self.start_broker()
        for path in (first, second):
            attempts = [(status, expected) for target, status, expected in results if target == path]
            self.assertCountEqual([status for status, _ in attempts], [200, 409])
            winner = next(expected for status, expected in attempts if status == 200)
            record = self.get(path)
            self.assertEqual((record["reviewer_name"], record["status"], record["answer"]), winner)
            self.assertEqual(self.call("Bob", "POST", path + "/decision", {"decision": "denied"})[0], 409)
            self.assertEqual(self.get(path), record)

    def test_slow_chat_delivery_cannot_hold_up_or_reopen_the_decision(self):
        self.store.add_route("slow chat", "slack", "https://unused.example/slow")
        self.store.add_route("fast chat", "discord", "https://unused.example/fast")
        original = self.submit()
        expected_link = self.server.origin + "/r/" + original.rsplit("/", 1)[1]
        both_sending = Barrier(2, timeout=3)
        fast_delivered, release_slow = Event(), Event()
        completed = Queue()

        def post(provider, url, kind, link):
            if link == expected_link:
                both_sending.wait()  # Prove two destinations have an active send at the same time.
                if provider == "slack":
                    if not release_slow.wait(5):
                        raise RuntimeError("Slow test delivery timed out")
                else:
                    fast_delivered.set()
            completed.put((provider, link))

        with patch("reviewrelay.delivery.send", side_effect=post):
            with dispatchers(self.store, self.server.origin):
                try:
                    self.assertTrue(fast_delivered.wait(4), "fast chat was blocked by slow chat")
                    self.assertEqual(self.call("Alice", "POST", original + "/decision",
                                               {"decision": "approved"})[0], 200)
                    fresh = self.submit()
                finally:
                    release_slow.set()
            observed = set()
            while not completed.empty():  # The dispatchers have stopped.
                observed.add(completed.get_nowait())
        self.assertIn(("slack", expected_link), observed)
        self.assertEqual(self.call("Bob", "POST", original + "/decision", {"decision": "denied"})[0], 409)
        self.assertEqual(self.get(original)["status"], "approved")
        self.assertEqual(self.get(fresh)["status"], "pending")

    def test_late_clicks_after_expiry_cancel_and_restart_leave_fresh_request_untouched(self):
        with patch("reviewrelay.store.time") as clock:
            clock.time.return_value = 1000
            expired = self.submit(ttl=10)
            cancelled = self.submit()
            self.assertEqual(self.call("caller", "POST", cancelled + "/cancel")[0], 200)
            clock.time.return_value = 1009
            fresh = self.submit()
            self.assertEqual(len({expired, cancelled, fresh}), 3)
            self.stop_broker()
            self.start_broker()
            clock.time.return_value = 1010  # Exactly at the old request's deadline.
            for path, state in ((expired, "expired"), (cancelled, "cancelled")):
                self.assertEqual(self.call("Alice", "POST", path + "/decision", {"decision": "approved"})[0], 409)
                record = self.get(path)
                self.assertEqual((record["status"], record["reviewer_id"], record["answer"]), (state, None, ""))
            self.assertEqual(self.get(fresh)["status"], "pending")
            self.assertEqual(self.call("Bob", "POST", fresh + "/decision", {"decision": "approved"})[0], 200)
            self.assertEqual(self.call("Bob", "POST", expired + "/decision", {"decision": "denied"})[0], 409)
            self.assertEqual(self.get(fresh)["status"], "approved")

    def test_click_waiting_for_database_writer_expires_before_commit(self):
        with patch("reviewrelay.store.time") as clock:
            clock.time.return_value = 4000
            path = self.submit(ttl=10)
            fresh = self.submit(ttl=60)
            entered = Event()
            original_decide = self.store.decide

            def observe_decision(*args, **kwargs):
                entered.set()
                return original_decide(*args, **kwargs)

            clock.time.return_value = 4009
            with patch.object(self.store, "decide", side_effect=observe_decision):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    db = sqlite3.connect(self.database)
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        click = pool.submit(self.call, "Alice", "POST", path + "/decision",
                                            {"decision": "approved"})
                        self.assertTrue(entered.wait(3), "request did not reach the decision handler")
                        clock.time.return_value = 4010
                    finally:
                        db.close()  # Release the writer after the deadline.
                    self.assertEqual(click.result(timeout=3)[0], 409)
            self.assertEqual(self.get(path)["status"], "expired")
            self.assertEqual(self.get(fresh)["status"], "pending")

    def test_cancel_racing_approval_can_only_finish_once(self):
        path = self.submit()
        barrier = Barrier(2, timeout=5)
        def update(actor, operation, body):
            barrier.wait()
            return self.call(actor, "POST", path + "/" + operation, body)[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            cancel = pool.submit(update, "caller", "cancel", {})
            approve = pool.submit(update, "Alice", "decision", {"decision": "approved"})
            codes = cancel.result(), approve.result()
        self.assertCountEqual(codes, [200, 409])
        winner = ("cancelled", None) if codes[0] == 200 else ("approved", "Alice")
        record = self.get(path)
        self.assertEqual((record["status"], record["reviewer_name"]), winner)
