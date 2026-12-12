"""Agent client for one wax-review request and its final decision."""
import argparse
import http.client
import ipaddress
import json
import os
import re
import secrets
import sys
import time
from urllib.parse import urlsplit


class RelayError(Exception):
    """A safe-to-display error with no credentials or untrusted response text."""


def decode_json(raw):
    def distinct(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key.")
            result[key] = value
        return result

    def invalid_number(_):
        raise ValueError("Invalid JSON number.")

    return json.loads(raw, object_pairs_hook=distinct, parse_constant=invalid_number)


class Relay:
    def __init__(self, url, token):
        if not isinstance(url, str) or not isinstance(token, str):
            raise RelayError("Set WAX_REVIEW_URL and WAX_REVIEW_AGENT_TOKEN first.")
        if not re.fullmatch(r"[!-~]{1,512}", token):
            raise RelayError("Invalid agent credential.")
        try:
            if not re.fullmatch(r"[!-~]+", url) or "?" in url or "#" in url:
                raise ValueError()
            parts = urlsplit(url)
            self.host = parts.hostname
            self.port = parts.port
            if (not self.host or parts.username is not None or parts.password is not None
                    or parts.path not in ("", "/") or parts.query or parts.fragment
                    or parts.netloc.endswith(":") or self.port == 0 or "\\" in url):
                raise ValueError()
        except ValueError:
            raise RelayError("Expected a broker origin such as https://relay.example.com.") from None
        try:
            loopback = ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            loopback = self.host == "localhost"
        if parts.scheme == "https":
            self.transport = http.client.HTTPSConnection
        elif parts.scheme == "http" and loopback:
            self.transport = http.client.HTTPConnection
        else:
            raise RelayError("Use HTTPS for a remote broker or HTTP on loopback.")
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.token = token

    @classmethod
    def from_env(cls):
        return cls(os.environ.get("WAX_REVIEW_URL"), os.environ.get("WAX_REVIEW_AGENT_TOKEN"))

    def call(self, method, path, body=None, timeout=5, *, wait_seconds=0):
        # Direct requests avoid redirects and environment-selected forwarding proxies.
        conn = self.transport(self.host, self.port, timeout=timeout)
        try:
            creating = (method, path) == ("POST", "/api/requests")
            if creating:
                # Bind even a pending response for an identical action to this invocation.
                nonce = secrets.token_hex(16)
                body = {**body, "client_nonce": nonce}
            data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
            headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
            if wait_seconds:
                headers["Prefer"] = f"wait={wait_seconds}"
            if data is not None:
                headers["Content-Type"] = "application/json"
            conn.request(method, path, data, headers)
            response = conn.getresponse()
            expected_status = 201 if creating else 200
            if response.status != expected_status:
                raise RelayError(f"Broker returned HTTP {response.status}.")
            raw = response.read(512 * 1024 + 1)
            if len(raw) > 512 * 1024:
                raise RelayError("Oversized broker response.")
            result = decode_json(raw)
            if not isinstance(result, dict):
                raise RelayError("Invalid broker response.")
            if creating and result.get("client_nonce") != nonce:
                raise RelayError("The creation receipt is not for this invocation.")
            return result
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise RelayError("Could not read a valid response from the broker.") from None
        finally:
            conn.close()

    def wait(self, kind, title, detail, ttl=300, *, show_link=False, tool_command=None):
        if not (1 <= len(title) <= 180 and len(detail) <= 12000 and 10 <= ttl <= 3600):
            raise RelayError("Title, detail, or expiry exceeds the broker limits.")
        deadline = time.monotonic() + ttl
        body = dict(kind=kind, title=title, detail=detail, ttl=ttl)
        if tool_command is not None:
            body["tool_command"] = tool_command
        receipt = self.call("POST", "/api/requests", body)
        request_id = receipt.get("id")
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", request_id):
            raise RelayError("Invalid request identifier.")
        created = receipt.get("created_at")
        expires = receipt.get("expires_at")
        if (receipt.get("status") != "pending" or receipt.get("decided_at") is not None
                or receipt.get("reviewer_id") is not None or not isinstance(receipt.get("agent_id"), str)
                or not receipt["agent_id"] or receipt.get("kind") != kind
                or receipt.get("title") != title or receipt.get("detail") != detail
                or receipt.get("tool_command", "") != (tool_command or "")
                or type(created) is not int or type(expires) is not int or expires - created != ttl):
            # Never act on, or cancel, a request we cannot identify as newly created.
            raise RelayError("Invalid creation receipt for this request.")

        path = "/api/requests/" + request_id
        immutable = ("id", "agent_id", "kind", "title", "detail", "created_at", "expires_at")
        finished = False
        try:
            if show_link:
                print(f"Review: {self.origin}/r/{request_id}", file=sys.stderr, flush=True)
            while True:
                started = time.monotonic()
                remaining = deadline - started
                if remaining <= 0:
                    break
                wait_seconds = max(0, min(3, int(remaining) - 1))
                request = self.call("GET", path, timeout=min(5, remaining), wait_seconds=wait_seconds)
                received = time.monotonic()
                if received >= deadline:
                    break
                if (any(request.get(field) != receipt[field] for field in immutable)
                        or request.get("tool_command", "") != (tool_command or "")):
                    raise RelayError("The returned request does not match the submitted action.")
                status = request.get("status")
                if status == "pending":
                    # Reconnect immediately after a long poll. Throttle only
                    # servers that answer immediately without holding the GET.
                    delay = min(started + 0.2, deadline) - received
                    if delay > 0:
                        time.sleep(delay)
                    continue
                if status in ("denied", "expired", "cancelled"):
                    finished = True
                    raise RelayError(f"Request ended with status {status}.")
                if status not in ("approved", "answered"):
                    raise RelayError("Unknown request status.")
                decided = request.get("decided_at")
                reviewer = request.get("reviewer_id")
                if (type(decided) is not int or not created <= decided < expires
                        or not isinstance(reviewer, str) or not reviewer):
                    raise RelayError("Invalid or late reviewer decision.")
                finished = True
                if kind == "approval" and status == "approved":
                    return "approved"
                if kind == "question" and status == "answered":
                    answer = request.get("answer")
                    if isinstance(answer, str) and answer.strip():
                        return answer
                raise RelayError("The decision does not answer the submitted request.")
            raise RelayError("Review deadline expired.")
        finally:
            if not finished:
                try:
                    self.call("POST", path + "/cancel", {}, timeout=2)
                except RelayError:
                    pass


def main(argv=None):
    parser = argparse.ArgumentParser(prog="wax-review")
    parser.add_argument("action", choices=["approve", "ask"])
    parser.add_argument("title")
    parser.add_argument("--detail", default="", help="Full command, context or question details")
    parser.add_argument("--tool-command", help="Exact command for an approval and its receipt")
    parser.add_argument("--ttl", type=int, default=300, help="Seconds to wait (10–3600)")
    args = parser.parse_args(argv)
    try:
        result = Relay.from_env().wait("question" if args.action == "ask" else "approval",
                                       args.title, args.detail, args.ttl, show_link=True,
                                       tool_command=args.tool_command)
    except (RelayError, KeyboardInterrupt) as exc:
        print(str(exc) or "Request interrupted.", file=sys.stderr)
        return 1
    print(result)
    return 0
