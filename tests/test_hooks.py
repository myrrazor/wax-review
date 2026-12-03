"""Exercise the real installed command using the documented native hook protocol."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from reviewrelay import client, hooks


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj, code=200):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        self.server.calls.append(self.path)
        if self.path != "/api/requests" or self.headers["Authorization"] != "Bearer agent-test":
            return self.reply({}, 403)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.request_body = dict(id="request-test", agent_id="agent", created_at=1000,
                                        expires_at=1000 + body["ttl"], **body)
        self.reply({**self.server.request_body, "status": "pending"}, 201)

    def do_GET(self):
        if self.path == "/api/me":
            return self.reply({"role": self.server.role})
        self.server.calls.append(self.path)
        self.reply({**self.server.request_body, "status": self.server.status, "answer": "TypeScript",
                    "reviewer_id": "reviewer", "decided_at": 1001})


class HookProtocolTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fixture = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        self.fixture.role = "agent"
        self.fixture.status = "approved"
        self.fixture.calls = []
        self.addCleanup(self.fixture.server_close)
        self.addCleanup(self.fixture.shutdown)
        threading.Thread(target=self.fixture.serve_forever, daemon=True).start()
        self.claude_dir = self.root / "Owner's settings"
        self.env = dict(CLAUDE_CONFIG_DIR=str(self.claude_dir),
                        CODEX_HOME=str(self.root / "codex"),
                        REVIEWRELAY_URL=f"http://127.0.0.1:{self.fixture.server_port}",
                        REVIEWRELAY_AGENT_TOKEN="agent-test")
        ctx = patch.dict(os.environ, self.env)
        ctx.start()
        self.addCleanup(ctx.stop)

    def installed(self, harness):
        hooks.configure(harness, True)
        config = hooks._config_path(harness)
        return shlex.split(json.loads(config.read_text())["hooks"]["PermissionRequest"][-1]["hooks"][0]["command"])

    def send(self, command, data):
        # Simulate a project that sets a different relay and supplies a shadow client module.
        (self.root / "client.py").write_text("raise AssertionError('imported from workspace')")
        env = {**os.environ, "REVIEWRELAY_URL": "http://127.0.0.1:1", "PYTHONPATH": str(self.root)}
        proc = subprocess.run(command, input=data, text=True, capture_output=True,
                              cwd=self.root, timeout=8, env=env, check=True)
        self.assertNotIn("agent-test", proc.stdout + proc.stderr)
        output = json.loads(proc.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PermissionRequest")
        return output["decision"]

    def event(self, tool="Bash", **inputs):
        return json.dumps(dict(hook_event_name="PermissionRequest", session_id="test-session", cwd="/test",
                               tool_name=tool, tool_input=inputs))

    def test_documented_allow_and_deny(self):
        data = self.event(command="printf 'a\\nb' | wc -l", description="Count lines")
        for harness, status, expected in (("codex", "approved", "allow"), ("claude", "denied", "deny")):
            self.fixture.status = status
            command = self.installed(harness)
            settings = json.loads(hooks._config_path(harness).read_text())
            hook = settings["hooks"]["PermissionRequest"][-1]["hooks"][0]
            self.assertEqual(hook.get("onFailure"), "block" if harness == "claude" else None)
            self.assertEqual(self.send(command, data)["behavior"], expected)
            self.assertEqual(json.loads(self.fixture.request_body["detail"]), json.loads(data))
            self.assertEqual(self.fixture.calls[-2:], ["/api/requests", "/api/requests/request-test"])

    def test_claude_question_reply(self):
        self.fixture.status = "answered"
        question = {"question": "Which language?", "options": [{"label": "TypeScript"}, {"label": "Go"}]}
        result = self.send(self.installed("claude"), self.event("AskUserQuestion", questions=[question]))
        self.assertEqual(result, {"behavior": "allow", "updatedInput":
            {"questions": [question], "answers": {"Which language?": "TypeScript"}}})

    def test_malformed_and_overlong_requests_never_create_a_review(self):
        command = self.installed("codex")
        for data in ["{}", self.event(command="x" * 13000), self.event(command="x" * 140000),
                     '{"hook_event_name":"PermissionRequest","tool_name":"A","tool_name":"B"}']:
            self.assertEqual(self.send(command, data)["behavior"], "deny")
        self.assertEqual(self.fixture.calls, [])

    def test_unavailable_service_denies_and_no_secrets_in_agent_settings(self):
        command = self.installed("codex")
        self.fixture.shutdown()
        self.fixture.server_close()
        self.assertEqual(self.send(command, self.event(command="echo ok"))["behavior"], "deny")
        self.assertNotIn("agent-test", hooks._config_path("codex").read_text())

    def test_installer_refuses_privileged_credentials(self):
        for role in ("admin", "reviewer"):
            self.fixture.role = role
            with self.assertRaises(ValueError):
                hooks.configure("codex", True)
        self.assertFalse((self.root / "codex").exists())

    def test_reinstall_and_remove_preserve_other_settings(self):
        self.claude_dir.mkdir(mode=0o700)
        path = self.claude_dir / "settings.json"
        existing = {"hooks": {"PermissionRequest": [{"hooks": [{"type": "command","command":"true"}]}]},
                    "model": "example"}
        path.write_text(json.dumps(existing))
        self.installed("claude")
        self.installed("claude")
        self.assertEqual(len(json.loads(path.read_text())["hooks"]["PermissionRequest"]), 2)
        profile = self.claude_dir / "reviewrelay-hook" / "agent.json"
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        hooks.configure("claude", False)
        self.assertEqual(json.loads(path.read_text()), existing)
        self.assertFalse(profile.exists())

    def test_reinstall_deduplicates_edited_runner_groups_and_preserves_neighbors(self):
        self.installed("claude")
        config = hooks._config_path("claude")
        settings = json.loads(config.read_text())
        installed = settings["hooks"]["PermissionRequest"][0]["hooks"][0]
        neighbor = {"type": "command", "command": "echo reviewed"}
        settings["hooks"]["PermissionRequest"] = [
            {"matcher": "Bash", "hooks": [{**installed, "timeout": 200}, neighbor]},
            {"matcher": "Write", "hooks": [installed]},
        ]
        config.write_text(json.dumps(settings))
        self.installed("claude")
        groups = json.loads(config.read_text())["hooks"]["PermissionRequest"]
        self.assertEqual(groups, [{"matcher": "Bash", "hooks": [neighbor]}, {"hooks": [installed]}])
        hooks.configure("claude", False)
        self.assertEqual(json.loads(config.read_text())["hooks"]["PermissionRequest"],
                         [{"matcher": "Bash", "hooks": [neighbor]}])

    def test_client_rejects_remote_http_or_malformed_origins(self):
        for value in ("http://example.com", "http://localhost@evil.com", "https://example.com/path",
                      "https://x.invalid/?key=example", "https://example.com/#token"):
            with self.assertRaises(client.RelayError):
                client.Relay(value, "agent-test")


class DecisionBindingTest(unittest.TestCase):
    def setUp(self):
        self.relay = client.Relay("http://127.0.0.1", "test-agent")
        self.receipt = {
            "id": "new", "kind": "approval", "agent_id": "agent",
            "title": "Run?", "detail": "cmd", "created_at": 100, "expires_at": 110,
            "status": "pending", "decided_at": None, "reviewer_id": None,
        }
        self.approved = {**self.receipt, "status":"approved", "decided_at":105, "reviewer_id":"reviewer"}

    def wait(self):
        return self.relay.wait("approval", "Run?", "cmd", ttl=10)

    def test_stale_create_receipt_cannot_approve_or_cancel_an_older_identical_request(self):
        with patch.object(self.relay, "call", return_value=self.approved) as call:
            with self.assertRaisesRegex(client.RelayError, "creation receipt"):
                self.wait()
            self.assertEqual(call.call_count, 1)

    def test_other_request_changed_contents_late_or_unattributed_decisions_cannot_approve(self):
        for changes in ({"id":"earlier"}, {"agent_id":"agent-two"}, {"detail":"different command"},
                        {"expires_at":111}, {"decided_at":110}, {"decided_at":99}, {"reviewer_id":None}):
            with self.subTest(changes=changes):
                response = {**self.approved, **changes}
                with patch.object(self.relay, "call", side_effect=[self.receipt, response, {}]) as call:
                    with self.assertRaises(client.RelayError):
                        self.wait()
                    self.assertEqual(call.call_args.args[:2], ("POST", "/api/requests/new/cancel"))

    def test_local_deadline_reached_during_final_poll_cannot_approve(self):
        with patch.object(self.relay, "call", side_effect=[self.receipt, self.approved, {}]), \
             patch.object(client.time, "monotonic", side_effect=[20, 21, 30]):
            with self.assertRaisesRegex(client.RelayError, "deadline"):
                self.wait()


if __name__ == "__main__":
    unittest.main()
