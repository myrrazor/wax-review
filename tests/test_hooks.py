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
        self.server.request_body = dict(id="request-test", **body)
        self.reply({**self.server.request_body, "status": "pending"}, 201)

    def do_GET(self):
        if self.path == "/api/me":
            return self.reply({"role": self.server.role})
        self.server.calls.append(self.path)
        self.reply({**self.server.request_body, "status": self.server.status, "answer": "TypeScript"})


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
            self.assertEqual(self.send(self.installed(harness), data)["behavior"], expected)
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

    def test_client_rejects_remote_http_or_malformed_origins(self):
        for value in ("http://example.com", "http://localhost@evil.com", "https://example.com/path",
                      "https://x.invalid/?key=example", "https://example.com/#token"):
            with self.assertRaises(client.RelayError):
                client.Relay(value, "agent-test")


if __name__ == "__main__":
    unittest.main()
