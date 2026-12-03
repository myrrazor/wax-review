import http.client
import json
import socket
import threading
import unittest
from unittest.mock import Mock, patch

from reviewrelay import delivery

REVIEW = "https://review.example.org/r/abc"
ENDPOINTS = {
    "slack": "https://hooks.slack.com/services/T01/B02/secret",
    "teams": "https://defaultabc.12.environment.api.powerplatform.com:443/powerautomate/automations/direct/"
             "workflows/acdf1234/triggers/manual/paths/invoke?api-version=1&sv=1.0&sp=%2Ftriggers%2Fmanual%2Frun&sig=secret",
    "discord": "https://discord.com/api/webhooks/123456789012345678/secret",
    "googlechat": "https://chat.googleapis.com/v1/spaces/AAAB/messages?key=secret&token=abc%3D",
}


class DeliveryTests(unittest.TestCase):
    def test_destinations_receive_review_link_without_secret(self):
        for provider, url in ENDPOINTS.items():
            with self.subTest(provider=provider), patch.object(delivery, "_PinnedHTTPSConnection") as factory:
                conn = factory.return_value
                conn.getresponse.return_value.status = 202
                delivery.send(provider, url, "question", REVIEW)
                method, path, raw, headers = conn.request.call_args.args
                self.assertEqual(method, "POST")
                self.assertTrue(path.startswith("/"))
                self.assertIn("application/json", headers["Content-Type"])
                self.assertNotIn(b"secret", raw)
                self.assertIn(REVIEW, raw.decode())
                self.assertIn("question", raw.decode())
                data = json.loads(raw)
                if provider == "teams":
                    card = data["attachments"][0]["content"]
                    self.assertEqual(card["actions"][0]["type"], "Action.OpenUrl")
                elif provider == "discord":
                    self.assertEqual(data["allowed_mentions"], {"parse": []})
                    self.assertTrue(path.endswith("?wait=true"))
                else:
                    self.assertIn("text", data)
                conn.close.assert_called_once()

    def test_reject_wrong_destination_without_network_or_leaking_secret(self):
        cases = [
            ("slack", ENDPOINTS["slack"].replace("https:", "http:")),
            ("slack", ENDPOINTS["slack"].replace("slack.com", "slack.com.evil.test")),
            ("slack", ENDPOINTS["slack"].replace("hooks.slack.com", "name@hooks.slack.com")),
            ("slack", ENDPOINTS["slack"].replace("hooks.slack.com", "hooks.slack.com:8000")),
            ("slack", ENDPOINTS["slack"] + "#secret"),
            ("teams", ENDPOINTS["teams"].replace("/triggers/manual", "/triggers/other")),
            ("discord", ENDPOINTS["discord"].replace("/webhooks/", "/guilds/")),
            ("googlechat", ENDPOINTS["googlechat"] + "&token=secret"),
            ("googlechat", ENDPOINTS["googlechat"].replace("token=", "callback=")),
        ]
        with patch.object(delivery, "_PinnedHTTPSConnection") as factory:
            for provider, url in cases:
                with self.subTest(provider=provider, url=url), self.assertRaises(ValueError) as exc:
                    delivery.send(provider, url, "approval", REVIEW)
                self.assertNotIn("secret", str(exc.exception))
            factory.assert_not_called()

    def test_mixed_dns_results_rejected_before_connect(self):
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))
                   for address in ["1.1.1.1", "127.0.0.1"]]
        with patch.object(socket, "getaddrinfo", return_value=answers), patch.object(socket, "socket") as create:
            with self.assertRaises(delivery.DeliveryError):
                delivery.send("slack", ENDPOINTS["slack"], "approval", REVIEW)
            create.assert_not_called()

    def test_dns_pinned_for_tcp_original_host_used_for_tls(self):
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))]
        with patch.object(socket, "getaddrinfo", return_value=answers) as lookup, patch.object(socket, "socket") as create:
            conn = delivery._PinnedHTTPSConnection("hooks.slack.com", timeout=2)
            conn._context = Mock()
            conn.connect()
            lookup.assert_called_once()
            create.return_value.connect.assert_called_once_with(("1.1.1.1", 443))
            conn._context.wrap_socket.assert_called_once_with(create.return_value, server_hostname="hooks.slack.com")

    def test_dns_timeout_never_starts_a_late_delivery(self):
        proceed, done = threading.Event(), threading.Event()
        def delayed(*_, **__):
            try:
                proceed.wait(2)
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))]
            finally:
                done.set()

        with patch.object(socket, "getaddrinfo", delayed), patch.object(socket, "socket") as create:
            with patch.object(delivery, "TIMEOUT", .05):
                try:
                    with self.assertRaisesRegex(delivery.DeliveryError, "resolution timed out"):
                        delivery.send("slack", ENDPOINTS["slack"], "approval", REVIEW)
                finally:
                    proceed.set()
                self.assertTrue(done.wait(1))
                create.assert_not_called()

    def test_stalled_response_ends_at_deadline(self):
        with patch.object(delivery, "_PinnedHTTPSConnection") as factory, patch.object(delivery, "TIMEOUT", .05):
            released = threading.Event()
            conn = factory.return_value
            conn.sock.shutdown.side_effect = lambda _: released.set()
            def stalled():
                self.assertTrue(released.wait(1))
                raise http.client.RemoteDisconnected()
            conn.getresponse.side_effect = stalled
            with self.assertRaises(delivery.DeliveryError) as e:
                delivery.send("slack", ENDPOINTS["slack"], "approval", REVIEW)
            self.assertIsNone(e.exception.retry_after)
            conn.close.assert_called_once()

    def test_rate_limits_preserve_wait_but_never_response_secrets(self):
        cases = [(429, "30", 30), (429, "2.3", 3), (503, "Thu, 01 Jan 1970 00:01:00 GMT", 60),
                 (429, "999999", 3600), (429, "secret", None), (401, "30", None)]
        with patch.object(delivery, "_PinnedHTTPSConnection") as factory, patch.object(delivery.time, "time", return_value=0):
            conn = factory.return_value
            for status, value, expected in cases:
                with self.subTest(status=status, value=value):
                    response = conn.getresponse.return_value
                    response.status = status
                    response.getheader.return_value = value
                    with self.assertRaises(delivery.DeliveryError) as e:
                        delivery.send("slack", ENDPOINTS["slack"], "approval", REVIEW)
                    self.assertEqual(e.exception.retry_after, expected)
                    self.assertNotIn("secret", str(e.exception))

    def test_does_not_follow_redirect_or_return_response_secrets(self):
        with patch.object(delivery, "_PinnedHTTPSConnection") as factory:
            conn = factory.return_value
            conn.getresponse.return_value.status = 302
            with self.assertRaisesRegex(delivery.DeliveryError, "HTTP 302"):
                delivery.send("slack", ENDPOINTS["slack"], "approval", REVIEW)
            self.assertEqual(conn.request.call_count, 1)
            conn.getresponse.side_effect = http.client.BadStatusLine("secret")
            with self.assertRaises(delivery.DeliveryError) as exc:
                delivery.send("slack", ENDPOINTS["slack"], "approval", REVIEW)
            self.assertNotIn("secret", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
