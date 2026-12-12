"""Regression coverage for the boundaries between agents, relay and provider."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from wax_review import client, delivery, hooks
from wax_review.server import canonical_origin, make_server
from wax_review.store import Conflict, Store


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.store = Store(self.path)
        self.agent = self.store.authenticate(self.store.issue("agent", "Agent"))["id"]
        self.reviewer = self.store.authenticate(self.store.issue("reviewer", "Reviewer"))["id"]

    def create(self):
        return self.store.create(self.agent, "approval", "Deploy?", "", 300)["id"]

    def test_clock_rollback_cannot_commit_an_approval_before_creation(self):
        with patch("wax_review.store.time.time", return_value=500):
            run = self.create()
        with patch("wax_review.store.time.time", return_value=499):
            with self.assertRaises(Conflict):
                self.store.decide(run, self.reviewer, "approved")
            self.assertEqual(self.store.get(run)["status"], "pending")

    def test_revocation_between_authentication_and_read_blocks_details(self):
        run = self.create()
        stale = self.store.active_identity(self.reviewer)
        self.store.revoke(self.reviewer)
        with self.assertRaises(PermissionError):
            self.store.get(run, actor=stale)
        with self.assertRaises(PermissionError):
            self.store.inbox(actor=stale)

    def test_rate_limit_follows_route_across_requests_and_restart(self):
        self.store.add_route("Busy", "slack", "https://unused.example/1")
        with patch("wax_review.store.time.time", return_value=500):
            first = self.create()
            job = self.store.claim_delivery()
            self.store.add_route("Free", "slack", "https://unused.example/2")
            second = self.create()
            self.store.cancel(first, self.agent)
            self.store.finish_delivery(job["id"], job["attempt"], False, retry_after=20)
            store = Store(self.path)
            other = store.claim_delivery()
            self.assertEqual(other["url"], "https://unused.example/2")
            store.finish_delivery(other["id"], other["attempt"], True)
        with patch("wax_review.store.time.time", return_value=519):
            self.assertIsNone(store.claim_delivery())
        with patch("wax_review.store.time.time", return_value=520):
            self.assertEqual(store.claim_delivery()["request_id"], second)

    def test_bad_webhook_targets_rejected_before_connecting(self):
        for provider, url in (
            ("discord", "https://discord.com/api/webhooks/123456789012345678/.."),
            ("slack", "https://hooks.slack.com:/services/T11/B22/secret"),
            ("slack", "https://hooks.slack.com/services/T11/B22/secret?"),
            ("googlechat", "https://chat.googleapis.com/v1/spaces/A/messages?key=bad%&token=secret"),
        ):
            with self.subTest(provider=provider), patch.object(delivery, "_PinnedHTTPSConnection") as conn:
                with self.assertRaises(ValueError) as exc:
                    delivery.send(provider, url, "approval", "https://relay.example/r/run")
                self.assertNotIn("secret", str(exc.exception))
                conn.assert_not_called()

    def test_invalid_commands_never_reach_a_reviewer(self):
        relay = Mock()
        relay.wait.return_value = "approved"
        for tool, command in (("Bash", " "), ("PowerShell", "\0"), ("apply_patch", "")):
            event = dict(hook_event_name="PermissionRequest", cwd="/test",
                         tool_name=tool, tool_input={"command": command})
            with self.subTest(tool=tool), self.assertRaises(ValueError):
                hooks._process("codex", event, relay)
        relay.wait.assert_not_called()

    def test_pending_creation_replay_does_not_authorize_or_cancel_an_older_run(self):
        relay = client.Relay("http://127.0.0.1", "test")
        response = Mock(status=201)
        response.read.return_value = json.dumps({
            "id": "previous", "kind": "approval", "agent_id": "agent", "status": "pending",
            "title": "Run?", "detail": "echo", "created_at": 10, "expires_at": 310,
            "client_nonce": "ab" * 16,
        }).encode()
        relay.transport = Mock()
        conn = relay.transport.return_value
        conn.getresponse.return_value = response
        with patch("wax_review.client.secrets.token_hex", return_value="cd" * 16):
            with self.assertRaisesRegex(client.RelayError, "invocation"):
                relay.wait("approval", "Run?", "echo")
        self.assertEqual(conn.request.call_count, 1)

    def test_default_port_origin_matches_browser_and_noncanonical_origins_are_rejected(self):
        self.assertEqual(canonical_origin("https://Relay.Example:443/"), "https://relay.example")
        for url in ("https://relay.example:", "https://relay.example:0", "https://relay.\nexample",
                    "https://relay.example?", "https://relay.example#"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    canonical_origin(url)
                with self.assertRaises(client.RelayError):
                    client.Relay(url, "test")

    def test_only_authenticated_reviewer_can_decide_from_a_link(self):
        server = make_server("127.0.0.1", 0, self.store)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        run = self.create()
        path = "/api/requests/" + run + "/decision"
        for method, url, status in (("GET", "/r/" + run + "?decision=approved", 200),
                                    ("POST", "/r/" + run, 404), ("POST", path, 401)):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                conn.request(method, url, b'{"decision":"approved"}', {
                    "Content-Type": "application/json", "X-Slack-Signature": "forged",
                    "Origin": server.origin})
                response = conn.getresponse()
                self.assertEqual(response.status, status)
                response.read()
            finally:
                conn.close()
        self.assertEqual(self.store.get(run)["status"], "pending")
