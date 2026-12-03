"""Send private, link-only messages to known chat webhook services."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import parse_qsl, urlsplit

PROVIDERS = ("slack", "teams", "discord", "googlechat")
TIMEOUT = 8
_TLS = ssl.create_default_context()


class DeliveryError(RuntimeError):
    """A safe error to record without exposing webhook credentials."""


def _query(query, keys):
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
                or parts.port not in (None, 443) or "#" in url or "\\" in url):
            raise ValueError
        if provider == "slack":
            valid = (host == "hooks.slack.com" and not parts.query and
                     re.fullmatch(r"/services/[A-Z0-9]+/[A-Z0-9]+/[a-zA-Z0-9_-]+", parts.path))
        elif provider == "discord":
            valid = (host == "discord.com" and not parts.query and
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


def _message(provider, kind, review_url):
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
    title = "An agent needs approval." if kind == "approval" else "An agent has a question."
    if provider == "slack":
        return {"text": f"{title} <{review_url}|Review request>", "unfurl_links": False, "unfurl_media": False}
    if provider == "discord":
        return {"content": f"{title}\n<{review_url}>", "allowed_mentions": {"parse": []}}
    if provider == "googlechat":
        return {"text": f"{title}\n<{review_url}|Review request>"}
    return {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard", "version": "1.2",
                "body": [{"type": "TextBlock", "text": title, "wrap": True}],
                "actions": [{"type": "Action.OpenUrl", "title": "Review request", "url": review_url}],
            },
        }],
    }


def _public_address(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        if ip not in ipaddress.IPv6Network("2000::/3") or ip.sixtofour or ip.teredo:
            return False
    return ip.is_global and not ip.is_multicast


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        # Resolve once. Use that exact address for TCP and the original hostname for TLS.
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not addresses or any(not _public_address(addr[4][0]) for addr in addresses):
            raise DeliveryError("The provider did not resolve to a public address.")
        deadline = time.monotonic() + self.timeout
        for family, socktype, proto, _, target in addresses:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock = socket.socket(family, socktype, proto)
            try:
                sock.settimeout(remaining)
                sock.connect(target)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError:
                sock.close()
        raise DeliveryError("Could not establish a secure provider connection.")


def send(provider, url, kind, review_url):
    """Post one notice. A 2xx means accepted by the provider, not read by a reviewer."""
    parts = urlsplit(validate_url(provider, url))
    target = parts.path + ("?" + parts.query if parts.query else "")
    body = json.dumps(_message(provider, kind, review_url)).encode("utf-8")
    connection = _PinnedHTTPSConnection(parts.hostname, 443, timeout=TIMEOUT, context=_TLS)
    try:
        connection.request("POST", target, body, {
            "Content-Type": "application/json; charset=utf-8", "User-Agent": "ReviewRelay/1",
        })
        status = connection.getresponse().status
        if not 200 <= status < 300:
            raise DeliveryError(f"Provider returned HTTP {status}.")
    except (OSError, http.client.HTTPException):
        raise DeliveryError("The provider could not be reached.") from None
    finally:
        connection.close()
