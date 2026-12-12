"""Send private review links with non-sensitive routing information."""

from concurrent.futures import Future, TimeoutError as FutureTimeout
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
import threading
import time
from urllib.parse import parse_qsl, urlsplit

PROVIDERS = ("slack", "teams", "discord", "googlechat")
TIMEOUT = 8
_TLS = ssl.create_default_context()
_DNS_SLOTS = threading.BoundedSemaphore(8)


@dataclass(frozen=True)
class Destination:
    url: str = field(repr=False)
    label: str = "An agent"
    expires_at: int | None = None
    message_id: str | None = None


class DeliveryError(RuntimeError):
    """A safe error to record without exposing webhook credentials."""

    def __init__(self, message, *, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after(header):
    if not isinstance(header, str) or len(header) > 96:
        return None
    header = header.strip()
    if re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,6})?", header):
        seconds = float(header)
    else:
        try:
            date = parsedate_to_datetime(header)
            if date.tzinfo is None:
                return None
            seconds = date.timestamp() - time.time()
        except (ValueError, OverflowError, OSError):
            return None
    return max(1, min(3600, math.ceil(seconds)))


def _query(query, keys):
    if re.search(r"%(?![0-9a-fA-F]{2})", query):
        return False
    pairs = parse_qsl(query, strict_parsing=True, keep_blank_values=True, max_num_fields=8)
    return len(pairs) == len(keys) and {name for name, _ in pairs} == keys and all(
        value and value.isascii() and value.isprintable() for _, value in pairs
    )


def validate_url(provider, url):
    """Validate the endpoint without contacting it. Never include the URL in errors."""
    if not isinstance(url, str) or len(url) > 4096 or not re.fullmatch(r"[!-~]+", url):
        raise ValueError("Enter a valid HTTPS webhook URL.")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (parts.scheme != "https" or parts.username is not None or parts.password is not None
                or parts.netloc.lower() not in (host, host + ":443") or "#" in url or "\\" in url):
            raise ValueError
        if provider == "slack":
            valid = (host == "hooks.slack.com" and "?" not in url and
                     re.fullmatch(r"/services/[A-Z0-9]+/[A-Z0-9]+/[a-zA-Z0-9_-]+", parts.path))
        elif provider == "discord":
            valid = (host == "discord.com" and "?" not in url and
                     parts.path.rsplit("/", 1)[-1] not in (".", "..") and
                     re.fullmatch(r"/api/(?:v10/)?webhooks/[0-9]{15,22}/[A-Za-z0-9._-]+", parts.path))
        elif provider == "googlechat":
            valid = (host == "chat.googleapis.com" and
                     re.fullmatch(r"/v1/spaces/[A-Za-z0-9_-]+/messages", parts.path) and
                     _query(parts.query, {"key", "token"}))
        elif provider == "teams":
            run_path = r"/workflows/[A-Za-z0-9-]+/triggers/manual/paths/invoke"
            modern = (re.fullmatch(r"(?:[a-z0-9-]+\.)+environment\.api\.powerplatform\.com", host)
                      and re.fullmatch(r"/powerautomate/automations/direct" + run_path, parts.path))
            legacy = (re.fullmatch(r"prod-[0-9]+\.[a-z0-9-]+\.logic\.azure\.com", host)
                      and re.fullmatch(run_path, parts.path))
            valid = (modern or legacy) and _query(parts.query, {"api-version", "sp", "sv", "sig"})
        else:
            raise ValueError
        if not valid:
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError("This URL does not match a supported webhook for that platform.") from None
    return url


def _message(provider, kind, review_url, destination=None):
    if kind not in ("approval", "question"):
        raise ValueError("Unknown request kind.")
    # This link comes from the configured relay origin. Keep chat markup out of it.
    if (not isinstance(review_url, str) or len(review_url) > 2048 or
            not re.fullmatch(r"[A-Za-z0-9/:._~%?#&=+@\[\]-]+", review_url)):
        raise ValueError("Invalid review link.")
    parts = urlsplit(review_url)
    if (not parts.hostname or parts.username is not None or parts.password is not None or
            parts.scheme not in ("https", "http")):
        raise ValueError("Invalid review link.")
    # Never interpolate a request title, command, private identity or decision.
    target = destination or Destination("")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]{0,31}", target.label):
        raise ValueError("Invalid public agent label.")
    reference = "#" + parts.path.rsplit("/", 1)[-1][:8].upper()
    approval = kind == "approval"
    title = target.label + (" needs approval" if approval else " has a question")
    action = "Review action" if approval else "Answer question"
    due = target.expires_at
    when = datetime.fromtimestamp(due, timezone.utc).strftime("%H:%M:%S UTC") if due else ""
    context = reference + ("  ·  Due " + when if when else "")
    if provider == "slack":
        deadline = f"  ·  Due <!date^{due}^{{time_secs}}|{when}>" if due else ""
        return {
            "text": f"{title}  ·  {context}  <{review_url}|{action}>",
            "blocks": [{"type": "section", "text": {"type": "mrkdwn",
                        "text": f"*{title}*   `{reference}`{deadline}\n<{review_url}|{action} →>"}}],
            "unfurl_links": False, "unfurl_media": False,
        }
    if provider == "discord":
        if target.message_id:
            title = "Review closed" if approval else "Question closed"
            action = "View outcome"
        deadline = f"  ·  Due <t:{due}:R>" if due and not target.message_id else ""
        return {"content": f"**{title}**   `{reference}`{deadline}\n[{action} →](<{review_url}>)",
                "allowed_mentions": {"parse": []}}
    if provider == "googlechat":
        return {"text": f"*{title}*\n{context}\n<{review_url}|{action} →>"}
    return {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard", "version": "1.2",
                "body": [
                    {"type": "TextBlock", "text": title, "weight": "Bolder", "wrap": True},
                    {"type": "TextBlock", "text": context, "isSubtle": True, "spacing": "Small", "wrap": True},
                ],
                "actions": [{"type": "Action.OpenUrl", "title": action, "url": review_url}],
            },
        }],
    }


def _public_address(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        if ip not in ipaddress.IPv6Network("2000::/3") or ip.sixtofour or ip.teredo:
            return False
    return ip.is_global and not ip.is_multicast


def _resolve(host, port, timeout):
    # getaddrinfo has no cancellation or deadline. A stalled OS resolver may
    # finish later; only this caller can open a socket, and only before timeout.
    if not _DNS_SLOTS.acquire(blocking=False):
        raise DeliveryError("Provider name resolution is busy.")
    result = Future()

    def lookup():
        try:
            result.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except Exception as error:
            result.set_exception(error)
        finally:
            _DNS_SLOTS.release()

    try:
        threading.Thread(target=lookup, name="webhook-dns", daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise DeliveryError("Could not start provider name resolution.") from None
    try:
        return result.result(timeout=timeout)
    except FutureTimeout:
        raise DeliveryError("Provider name resolution timed out.") from None


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Provider connection timed out.")
    return seconds


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        # Resolve once. Use that exact address for TCP and the original hostname for TLS.
        deadline = time.monotonic() + self.timeout
        addresses = _resolve(self.host, self.port, self.timeout)
        if not addresses or any(not _public_address(addr[4][0]) for addr in addresses):
            raise DeliveryError("The provider did not resolve to a public address.")
        for family, socktype, proto, _, target in addresses:
            remaining = _remaining(deadline)
            sock = socket.socket(family, socktype, proto)
            try:
                sock.settimeout(remaining)
                sock.connect(target)
                sock.settimeout(_remaining(deadline))
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError:
                sock.close()
        raise DeliveryError("Could not establish a secure provider connection.")


def send(provider, url, kind, review_url):
    """Return the Discord message ID if available. A 2xx only proves provider acceptance."""
    destination = url if isinstance(url, Destination) else Destination(url)
    parts = urlsplit(validate_url(provider, destination.url))
    target = parts.path + ("?" + parts.query if parts.query else "")
    method = "POST"
    if destination.message_id is not None:
        if provider != "discord" or not re.fullmatch("[0-9]{15,22}", destination.message_id):
            raise ValueError("Invalid message update.")
        target += "/messages/" + destination.message_id
        method = "PATCH"
    elif provider == "discord":
        # Discord's default fire-and-forget mode can acknowledge unsaved messages.
        target += "?wait=true"
    message = _message(provider, kind, review_url, destination)
    body = json.dumps(message).encode("utf-8")
    connection = _PinnedHTTPSConnection(parts.hostname, 443, timeout=TIMEOUT, context=_TLS)
    deadline = time.monotonic() + TIMEOUT
    timer = None
    try:
        connection.connect()
        sock = connection.sock

        def interrupt():
            # Socket inactivity timeouts alone don't bound a slow response that
            # trickles in headers. Wake a blocked read or write at the deadline.
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        timer = threading.Timer(_remaining(deadline), interrupt)
        timer.daemon = True
        timer.start()
        connection.request(method, target, body, {
            "Content-Type": "application/json; charset=utf-8", "User-Agent": "wax-review/1",
        })
        response = connection.getresponse()
        try:
            if not 200 <= response.status < 300:
                delay = None
                if response.status in (429, 503):
                    delay = _retry_after(response.getheader("Retry-After"))
                raise DeliveryError(f"Provider returned HTTP {response.status}.", retry_after=delay)
            if provider == "discord" and method == "POST" and response.status == 200:
                # A lost or malformed acknowledgment must never cause a duplicate post.
                with suppress(OSError, http.client.HTTPException, ValueError, RecursionError):
                    raw = response.read(65537)
                    if isinstance(raw, bytes) and len(raw) <= 65536:
                        reply = json.loads(raw)
                        if not isinstance(reply, dict):
                            return None
                        message_id = reply.get("id")
                        if (isinstance(message_id, str) and re.fullmatch("[0-9]{15,22}", message_id)
                                and reply.get("webhook_id") == parts.path.split("/")[-2]
                                and reply.get("content") == message["content"]):
                            return message_id
        finally:
            response.close()
    except (OSError, http.client.HTTPException):
        raise DeliveryError("The provider could not be reached.") from None
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()
