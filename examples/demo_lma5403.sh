#!/bin/sh
# A disposable, loopback-only approval. No provider, cloud account or Terraform needed.
set -eu
cd "$(dirname "$0")/.."
exec python3 - <<'PY'
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def deadline(*_):
    raise SystemExit("The demo exceeded its 60-second deadline.")


def cli(*args, data=None):
    p = subprocess.run([*wax, *args], env=env, input=data, stdout=subprocess.PIPE, timeout=10)
    check(p.returncode == 0, f"{args[0]} failed")
    return p.stdout


def api(token, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request(method, "/api/" + path, json.dumps(body) if body else None,
                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = conn.getresponse()
        check(response.status in (200, 201), f"{method} {path} returned HTTP {response.status}")
        return response.read()
    finally:
        conn.close()


def identity(role):
    return json.loads(api(admin, "POST", "identities", {"role": role, "name": "Demo " + role}))["token"]


signal.signal(signal.SIGALRM, deadline)
signal.alarm(60)
print("LMA 5403 / ISO 42001 human approval evidence demo", flush=True)
with tempfile.TemporaryDirectory(prefix="wax-demo-") as directory:
    wax = [sys.executable, "-m", "wax_review", "--data", directory]
    env = os.environ.copy()
    env.pop("WAX_REVIEW_PUBLIC_URL", None)
    admin = cli("init").decode().splitlines()[-1]
    server = subprocess.Popen([*wax, "serve", "--port", "0"], env=env, stdout=subprocess.PIPE, text=True)
    try:
        origin = server.stdout.readline().strip().split(" at ")[-1]
        check(origin.startswith("http://127.0.0.1:"), "Local broker did not start")
        port = urlsplit(origin).port
        agent, reviewer = identity("agent"), identity("reviewer")
        print("1. Local broker ready. Agent and reviewer have separate credentials.", flush=True)
        command = "terraform destroy"
        plan = "- simulated production database\n- simulated production network\n"
        action = [sys.executable, "-m", "wax_review", "approve", "Destroy production?",
                  "--tool-command", command, "--detail", plan, "--ttl", "45"]
        waiter = subprocess.Popen(action, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env={**env, "WAX_REVIEW_URL": origin, "WAX_REVIEW_AGENT_TOKEN": agent})
        try:
            link = waiter.stderr.readline().strip()
            check(link.startswith("Review: " + origin + "/r/"), "No review link from the agent")
            run = link.rsplit("/", 1)[1]
            path = "requests/" + run
            pending = json.loads(api(reviewer, "GET", path))
            check(pending["status"] == "pending" and pending["tool_command"] == command
                  and pending["detail"] == plan, "Pending action does not match")
            print(f"2. {command} (simulation only) is {pending['status']}.", flush=True)
            decision = json.loads(api(reviewer, "POST", path + "/decision", {"decision": "approved"}))
            check(waiter.wait(timeout=10) == 0 and waiter.stdout.read().strip() == "approved",
                  "Agent did not receive approval")
            print("3. The agent received approval. No infrastructure command ran.", flush=True)
        finally:
            if waiter.poll() is None:
                waiter.kill()
            waiter.communicate()

        other = json.loads(api(agent, "POST", "requests", {
            "kind": "approval", "title": "Run a second migration?", "tool_command": "migrate --prod",
            "detail": "- simulated customer table", "ttl": 45}))
        api(reviewer, "POST", "requests/" + other["id"] + "/decision", {"decision": "denied"})
        print("4. Reviewer denied a separate production migration.")
        key = Path(directory, "demo.pub")
        key.write_bytes(cli("receipt-public-key"))
        exported = api(admin, "GET", "receipts?format=json")
        first, second = json.loads(exported)
        check(first["run_id"] == run and first["agent_id"] == pending["agent_id"]
              and first["tool_command"] == command and first["decision"] == "approved"
              and first["approver_identity"] == decision["reviewer_id"] and first["channel"] == "api"
              and first["diff_sha256"] == hashlib.sha256(plan.encode()).hexdigest()
              and first["receipt_sha256"] == second["prev_receipt_sha256"]
              and second["run_id"] == other["id"] and second["decision"] == "denied",
              "Export did not match the two decisions")
        print("5. Both receipts match the decisions. The second links to the first.")
        for step, fmt in (("6a", "json"), ("6b", "csv")):
            data = cli("export-receipts", "--format", fmt)
            check(data == api(admin, "GET", "receipts?format=" + fmt), "API and CLI differ")
            output = cli("verify-receipts", "--format", fmt, "--public-key", key,
                         "--expected-head", second["receipt_sha256"], data=data)
            check(output.startswith(b"Verified 2 "), "Verification count mismatch")
            print(f"{step}. {fmt.upper()} verified offline with the public key.")
        first["decision"] = "denied"
        bad = subprocess.run([*wax, "verify-receipts", "--public-key", key],
                             input=json.dumps([first, second]).encode(), capture_output=True, timeout=5)
        check(bad.returncode == 1 and b"Broken chain" in bad.stderr, "Tamper check did not fail safely")
        print("7. Verification rejected a modified approval. Demo passed.")
    finally:
        server.terminate()
        server.wait(timeout=5)
PY
