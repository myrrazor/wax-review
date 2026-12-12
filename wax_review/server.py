"""Authenticated HTTP interface and outbound notification worker."""
import hashlib
import ipaddress
import json
import logging
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from http import HTTPStatus
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from . import delivery, receipts
from .client import decode_json
from .store import Conflict, DuplicateRequest

LOG = logging.getLogger("wax_review")
STATIC = Path(__file__).with_name("static")
ASSETS = {"/": ("index.html", "text/html"), "/static/style.css": ("style.css", "text/css"),
          "/static/dm-sans.woff2": ("dm-sans.woff2", "font/woff2"),
          "/static/dm-sans-OFL.txt": ("dm-sans-OFL.txt", "text/plain"),
          "/static/review.js": ("review.js", "text/javascript"),
          "/static/app.js": ("app.js", "text/javascript")}
MAX_BODY = 100_000
DELIVERY_WORKERS = 4


def loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def canonical_origin(url):
    if not re.fullmatch(r"[!-~]+", url) or "?" in url or "#" in url:
        raise ValueError("Invalid public origin.")
    parts = urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or parts.path not in ("", "/") or parts.query or parts.fragment
            or parts.scheme not in ("https", "http")
            or (parts.scheme == "http" and not loopback(parts.hostname))
            or parts.netloc.endswith(":") or parts.port == 0
            or not re.fullmatch(r"[a-zA-Z0-9.\-:\[\]]+", parts.netloc)):
        raise ValueError("Public URL must be an HTTPS origin (HTTP is allowed on loopback).")
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    port = "" if parts.port in (None, 443 if parts.scheme == "https" else 80) else f":{parts.port}"
    return f"{parts.scheme}://{host}{port}"


class HTTPError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def create_session(self, identity):
        session = secrets.token_urlsafe(32)
        digest = hashlib.sha256(session.encode()).digest()
        now = time.monotonic()
        with self.session_lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            if len(self.sessions) >= 4096:
                raise HTTPError(429, "Browser session capacity reached.")
            self.sessions[digest] = (identity["id"], now + 8 * 3600)
        return session


class Handler(BaseHTTPRequestHandler):
    server_version = "wax-review"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, fmt, *args):
        # Request paths, bodies and credentials do not belong in logs.
        pass

    def reply(self, status, data, mime="application/json", cookie=None, *, download=None, size=None):
        if download is None:
            payload = data if isinstance(data, bytes) else json.dumps(data).encode()
            size = len(payload)
        self.send_response(status)
        self.send_header("Content-Type", mime if mime.startswith("font/") else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(size))
        self.send_header("X-Wax-Time", str(int(time.time() * 1000)))
        if getattr(self, "cursor", None) and status == 200:
            self.send_header("X-Wax-Cursor", self.cursor)
        if download is not None:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if download is None:
            self.wfile.write(payload)
        else:
            shutil.copyfileobj(data, self.wfile)

    def body(self, allowed):
        if self.headers.get_content_type() != "application/json":
            raise HTTPError(415, "Send a JSON object.")
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
            raise HTTPError(400, "A single Content-Length is required.")
        raw = self.headers["Content-Length"]
        if not re.fullmatch(r"\d{1,8}", raw) or int(raw) > MAX_BODY:
            raise HTTPError(413, "Request too large.")
        payload = self.rfile.read(int(raw))
        if len(payload) != int(raw):
            raise HTTPError(400, "Incomplete request body.")

        try:
            obj = decode_json(payload.decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            raise HTTPError(400, "Invalid JSON.") from None
        if not isinstance(obj, dict) or not set(obj).issubset(allowed):
            raise HTTPError(400, "Unexpected request fields.")
        return obj

    def cookie_name(self):
        return "__Host-wax-review" if self.server.origin.startswith("https://") else "wax-review_local"

    def cookie_digest(self):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        item = jar.get(self.cookie_name())
        if item and re.fullmatch(r"[A-Za-z0-9_-]{43}", item.value):
            return hashlib.sha256(item.value.encode()).digest()
        return None

    def session_cookie(self, value, ttl):
        secure = "; Secure" if self.server.origin.startswith("https://") else ""
        return f"{self.cookie_name()}={value}; HttpOnly; Path=/; SameSite=Lax; Max-Age={ttl}{secure}"

    def principal(self, bearer_only=False):
        headers = self.headers.get_all("Authorization", [])
        if headers or bearer_only:
            token = headers[0][7:] if len(headers) == 1 and headers[0].startswith("Bearer ") else ""
            p = self.server.store.authenticate(token) if 0 < len(token) <= 256 else None
        else:
            if self.command != "GET" and self.headers.get("Origin") != self.server.origin:
                raise HTTPError(403, "Expected a same-origin browser request.")
            with self.server.session_lock:
                session = self.server.sessions.get(self.cookie_digest())
            p = None
            if session and session[1] > time.monotonic():
                p = self.server.store.active_identity(session[0])
        if not p:
            raise HTTPError(401, "Enter a valid access key.")
        expected = self.headers.get_all("X-Wax-Identity", [])
        if expected and expected != [p["id"]]:
            raise HTTPError(401, "Your signed-in identity changed. Sign in again.")
        return p

    def wait_for_change(self, actor, tail):
        """Long polls are optional. Reserve capacity for ordinary reads and decisions."""
        store = self.server.store
        if actor["role"] == "agent":
            wait = re.fullmatch(r"wait=([1-3])", self.headers.get("Prefer", ""))
            if wait and tail and self.server.wait_slots.acquire(blocking=False):
                try:
                    store.wait_for_decision(tail[0], actor["id"], int(wait[1]))
                finally:
                    self.server.wait_slots.release()
            return
        cursor, event = store.changes
        if self.headers.get("X-Wax-Cursor") == cursor:
            if not self.server.wait_slots.acquire(blocking=False):
                return  # Omit the cursor to ask the browser to fall back to polling.
            try:
                event.wait(10)
            finally:
                self.server.wait_slots.release()
            if self.principal()["id"] != actor["id"]:
                raise HTTPError(401, "Your session changed.")
        self.cursor = store.changes[0]

    def dispatch(self):
        if len(self.headers.get_all("Host", [])) != 1 or self.headers["Host"].lower() != self.server.authority:
            raise HTTPError(400, "Unexpected host.")
        origins = self.headers.get_all("Origin", [])
        if origins and origins != [self.server.origin]:
            raise HTTPError(403, "Unexpected origin.")
        path = self.path.split("?", 1)[0]
        if self.command == "GET":
            asset = ASSETS.get(path)
            if re.fullmatch(r"/r/[\w-]{1,128}", path):
                asset = ASSETS["/"]
            if asset:
                self.reply(200, (STATIC / asset[0]).read_bytes(), asset[1])
                return
        if not re.fullmatch(r"/api/[a-z]+(?:/[\w-]{1,128})?(?:/[a-z]+)?", path):
            raise HTTPError(404, "Not found.")
        if path == "/api/session":
            if self.command == "POST":
                p = self.principal(bearer_only=True)
                if p["role"] not in ("admin", "reviewer"):
                    raise HTTPError(403, "Use a reviewer or administrator key for the browser.")
                session = self.server.create_session(p)
                return self.reply(200, p, cookie=self.session_cookie(session, 8 * 3600))
            if self.command == "DELETE":
                if self.headers.get("Origin") != self.server.origin:
                    raise HTTPError(403, "Expected a same-origin browser request.")
                with self.server.session_lock:
                    self.server.sessions.pop(self.cookie_digest(), None)
                return self.reply(200, {"signed_out": True}, cookie=self.session_cookie("", 0))
        p = self.principal()
        store = self.server.store
        verb = self.command
        parts = path.split("/")[2:]
        resource = parts[0]
        tail = parts[1:]

        def role(*roles):
            if p["role"] not in roles:
                raise PermissionError

        if resource == "me" and not tail and verb == "GET":
            return self.reply(200, p)
        if resource == "receipts" and tail in ([], ["export"]) and verb == "GET":
            role("admin")
            query = self.path.partition("?")[2]
            try:
                options = parse_qsl(query or "format=json", keep_blank_values=True,
                                    strict_parsing=True, max_num_fields=1)
            except ValueError:
                raise HTTPError(400, "Use format=json or format=csv.") from None
            name, fmt = options[0]
            if name != "format" or fmt not in ("json", "csv"):
                raise HTTPError(400, "Use format=json or format=csv.")
            mime = "application/json" if fmt == "json" else "text/csv"
            with receipts.snapshot(store, fmt, admin_id=p["id"]) as (stream, size):
                return self.reply(200, stream, mime, download=f"receipts.{fmt}", size=size)
        if resource == "routes":
            role("admin")
            if not tail and verb == "GET":
                return self.reply(200, store.routes(admin_id=p["id"]))
            if not tail and verb == "POST":
                b = self.body({"name", "provider", "url"})
                url = delivery.validate_url(b.get("provider"), b.get("url"))
                id_ = store.add_route(b.get("name"), b.get("provider"), url, admin_id=p["id"])
                return self.reply(201, {"id": id_})
            if len(tail) == 1 and verb == "DELETE":
                store.remove_route(tail[0], admin_id=p["id"])
                return self.reply(200, {"removed": True})
        if resource == "identities":
            role("admin")
            if not tail and verb == "GET":
                return self.reply(200, store.identities(admin_id=p["id"]))
            if not tail and verb == "POST":
                b = self.body({"name", "role", "chat_label"})
                if b.get("role") not in ("agent", "reviewer"):
                    raise ValueError("Choose an agent or reviewer key.")
                return self.reply(201, {"token": store.issue(b["role"], b.get("name"), admin_id=p["id"],
                                                            chat_label=b.get("chat_label", ""))})
            if len(tail) == 1 and verb == "DELETE":
                store.revoke(tail[0], admin_id=p["id"])
                return self.reply(200, {"revoked": True})
        if resource == "requests":
            if not tail and verb == "POST":
                role("agent")
                b = self.body({"kind", "title", "detail", "ttl", "tool_command", "client_nonce"})
                if "tool_command" in b and not isinstance(b["tool_command"], str):
                    raise HTTPError(400, "tool_command must be text.")
                keys = self.headers.get_all("Idempotency-Key", [])
                if "client_nonce" in b:
                    nonce = b["client_nonce"]
                    if not isinstance(nonce, str) or not re.fullmatch("[0-9a-f]{32}", nonce):
                        raise HTTPError(400, "Invalid client_nonce.")
                    keys.append(nonce)
                if len(keys) > 1:
                    raise HTTPError(400, "Supply only one Idempotency-Key or client_nonce.")
                req = store.create(p["id"], b.get("kind"), b.get("title"), b.get("detail", ""),
                                   b.get("ttl", 300), idempotency_key=keys[0] if keys else None,
                                   tool_command=b.get("tool_command"))
                if "client_nonce" in b:
                    req["client_nonce"] = b["client_nonce"]
                return self.reply(201, req)
            if not tail and verb == "GET":
                role("admin", "reviewer")
                self.wait_for_change(p, tail)
                return self.reply(200, store.inbox(actor=p))
            if len(tail) == 1 and verb == "GET":
                self.wait_for_change(p, tail)
                req = store.get(tail[0], actor=p)
                if not req:
                    raise KeyError
                return self.reply(200, req)
            if len(tail) == 2 and verb == "POST":
                key, action = tail
                if action == "decision":
                    role("reviewer")
                    b = self.body({"decision", "answer"})
                    channel = "api" if "Authorization" in self.headers else "browser"
                    return self.reply(200, store.decide(key, p["id"], b.get("decision"),
                                                        b.get("answer", ""), channel=channel))
                if action == "cancel":
                    role("agent")
                    return self.reply(200, store.cancel(key, p["id"]))
        raise HTTPError(404, "Not found.")

    def handle_api(self):
        try:
            self.dispatch()
        except HTTPError as e:
            self.reply(e.code, {"error": e.message})
        except PermissionError:
            self.reply(403, {"error": "This key does not have permission."})
        except KeyError:
            self.reply(404, {"error": "Not found."})
        except DuplicateRequest as e:
            self.reply(409, {"error": "This submission key was already used.", "request_id": e.request_id})
        except Conflict as e:
            self.reply(409, {"error": str(e)})
        except receipts.ReceiptError:
            LOG.error("Receipt integrity check failed")
            self.reply(500, {"error": "Receipt integrity check failed. Contact your administrator."})
        except ValueError as e:
            self.reply(400, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception as e:
            LOG.error("Request failed (%s)", type(e).__name__)
            self.reply(500, {"error": HTTPStatus.INTERNAL_SERVER_ERROR.phrase})

    do_GET = do_DELETE = do_POST = handle_api


def make_server(host, port, store, public_url=None):
    server = Server((host, port), Handler)
    try:
        origin = canonical_origin(public_url or f"http://{host}:{server.server_port}")
    except Exception:
        server.server_close()
        raise
    server.sessions = {}
    server.session_lock = threading.Lock()
    server.wait_slots = threading.BoundedSemaphore(96)
    server.store = store
    server.origin = origin
    server.authority = urlsplit(origin).netloc
    return server


def work(store, origin, stop):
    while not stop.is_set():
        try:
            ready = store.work_ready
            job = store.claim_delivery() or store.claim_update()
            if job is None:
                ready.wait(0.4)
                continue
            ok = False
            retry_after = None
            message_id = None
            target = delivery.Destination(
                job["url"], job["chat_label"] or "Agent " + job["agent_id"][:6].upper(),
                job.get("expires_at"), job.get("message_id"),
            )
            try:
                message_id = delivery.send(job["provider"], target, job["kind"], f"{origin}/r/{job['request_id']}")
                ok = True
            except delivery.DeliveryError as exc:
                retry_after = exc.retry_after
                LOG.warning("Notification failed for delivery %s", job["id"])
            except (ValueError, OSError, RuntimeError):
                LOG.warning("Notification failed for delivery %s", job["id"])
            if target.message_id:
                store.finish_update(job["id"], job["attempt"], ok, retry_after)
            else:
                store.finish_delivery(job["id"], job["attempt"], ok, retry_after, message_id=message_id)
        except sqlite3.Error:
            LOG.error("Notification queue unavailable")
            stop.wait(1)


@contextmanager
def dispatchers(store, origin):
    stop = threading.Event()
    threads = [
        threading.Thread(target=work, args=(store, origin, stop), daemon=True,
                         name=f"wax-review-delivery-{number}")
        for number in range(DELIVERY_WORKERS)
    ]
    for worker in threads:
        worker.start()
    try:
        yield
    finally:
        stop.set()
        deadline = time.monotonic() + 10
        for worker in threads:
            worker.join(timeout=max(0, deadline - time.monotonic()))


def serve(store, host, port, public_url):
    with make_server(host, port, store, public_url) as server, dispatchers(store, server.origin):
        print(f"wax-review is listening at {server.origin}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
