"""Autotask relay server tests: caller auth, header injection, forwarding."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import autotask_smoke
from autotask_relay_server import RelayConfig, config_from_env, make_server
from autotask_smoke import SmokeError
from relay_demo import RelayError

API_USER = "api-user"
API_SECRET = "api-secret"
CALLER_KEY = "caller-key"


class _MockUpstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        self.server.requests.append(
            {
                "method": "POST",
                "path": self.path,
                "headers": dict(self.headers),
                "body": body,
            }
        )

        if self.server.redirect_to:
            self._send(302, b"", {"Location": self.server.redirect_to})
            return

        missing = [
            name for name, value in self.server.required.items() if self.headers.get(name) != value
        ]
        if missing:
            self._send(
                401,
                json.dumps({"error": "unauthorized", "missing": missing}).encode(),
                {"Content-Type": "application/json"},
            )
            return

        try:
            message = json.loads(body)
        except json.JSONDecodeError:
            message = {}

        method = message.get("method")
        if method == "notifications/initialized":
            self._send(202, b"", {})
            return
        if method == "initialize":
            result = {
                "protocolVersion": "2026-07-28",
                "capabilities": {},
                "serverInfo": {"name": "mock-autotask", "version": "1.0"},
            }
        elif method == "tools/list":
            result = {
                "tools": [{"name": "get_ticket"}, {"name": "add_ticket_note"}]
            }
        else:
            result = {}

        reply = {"jsonrpc": "2.0", "id": message.get("id"), "result": result}
        payload = json.dumps(reply).encode()
        headers = {"Mcp-Session-Id": "mock-session"}
        if self.server.sse:
            payload = b"event: message\ndata: " + payload + b"\n\n"
            headers["Content-Type"] = "text/event-stream"
        else:
            headers["Content-Type"] = "application/json"
        self._send(200, payload, headers)

    def _send(self, status, payload, headers):
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class _Sink(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
        self.server.hits.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):
        pass


def _start(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


@contextmanager
def upstream(*, required=None, sse=False, redirect_to=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockUpstream)
    server.requests = []
    server.required = required or {}
    server.sse = sse
    server.redirect_to = redirect_to
    thread = _start(server)
    try:
        host, port = server.server_address
        yield server, f"http://{host}:{port}/mcp"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@contextmanager
def relay(target, *, caller_key=CALLER_KEY, anonymous=False):
    config = RelayConfig(
        target=target,
        username=API_USER,
        secret=API_SECRET,
        caller_key=caller_key,
        allow_anonymous=anonymous,
        insecure_target=True,
        quiet=True,
    )
    # ``insecure_target`` skips host validation so the mock upstream on
    # 127.0.0.1 can stand in for an Autotask zone. Header injection and
    # forwarding still run for real.
    server = make_server(config, host="127.0.0.1", port=0)
    thread = _start(server)
    try:
        host, port = server.server_address
        yield server, f"http://{host}:{port}/mcp"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@contextmanager
def sink():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Sink)
    server.hits = []
    thread = _start(server)
    try:
        host, port = server.server_address
        yield server, f"http://{host}:{port}/mcp"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def post(url, payload, headers=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2026-07-28",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}


class RelayServerTests(unittest.TestCase):
    def test_health_reports_no_secrets(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (_up, target):
            with relay(target) as (_relay, url):
                with urllib.request.urlopen(url.replace("/mcp", "/health"), timeout=5) as r:
                    body = r.read().decode()
                self.assertEqual(r.status, 200)
                payload = json.loads(body)
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["product"], "autotask")
                for secret in (API_USER, API_SECRET, CALLER_KEY):
                    self.assertNotIn(secret, body)

    def test_missing_caller_key_is_rejected(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (up, target):
            with relay(target) as (_relay, url):
                status, _, _ = post(url, INIT)
                self.assertEqual(status, 401)
                self.assertEqual(up.requests, [])

    def test_wrong_caller_key_is_rejected(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (up, target):
            with relay(target) as (_relay, url):
                status, _, _ = post(url, INIT, {"x-relay-key": "wrong"})
                self.assertEqual(status, 401)
                self.assertEqual(up.requests, [])

    def test_relay_injects_both_headers_and_strips_caller_credentials(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (up, target):
            with relay(target) as (_relay, url):
                status, headers, body = post(
                    url,
                    INIT,
                    {
                        "x-relay-key": CALLER_KEY,
                        "UserName": "attacker",
                        "Secret": "attacker",
                        "Authorization": "Bearer caller-token",
                        "Cookie": "session=caller",
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["result"]["serverInfo"]["name"], "mock-autotask")

        received = up.requests[-1]["headers"]
        self.assertEqual(received["UserName"], API_USER)
        self.assertEqual(received["Secret"], API_SECRET)
        self.assertNotIn("Authorization", received)
        self.assertNotIn("Cookie", received)
        self.assertNotIn("x-relay-key", received)

    def test_session_header_round_trips(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (up, target):
            with relay(target) as (_relay, url):
                _, headers, _ = post(url, INIT, {"x-relay-key": CALLER_KEY})
                session = next(
                    value for key, value in headers.items() if key.lower() == "mcp-session-id"
                )
                self.assertEqual(session, "mock-session")

                post(
                    url,
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"x-relay-key": CALLER_KEY, "Mcp-Session-Id": session},
                )
        self.assertEqual(up.requests[-1]["headers"]["Mcp-Session-Id"], "mock-session")

    def test_unknown_path_is_rejected(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (up, target):
            with relay(target) as (_relay, url):
                status, _, _ = post(
                    url.replace("/mcp", "/admin"), INIT, {"x-relay-key": CALLER_KEY}
                )
                self.assertEqual(status, 404)
                self.assertEqual(up.requests, [])

    def test_redirect_is_not_followed(self):
        with sink() as (sink_server, sink_url):
            with upstream(redirect_to=sink_url) as (redirecting, redirect_target):
                with relay(redirect_target) as (_relay, url):
                    status, _, _ = post(url, INIT, {"x-relay-key": CALLER_KEY})
                self.assertEqual(status, 302)
                self.assertEqual(sink_server.hits, [])
                self.assertTrue(redirecting.requests)


class RelayConfigTests(unittest.TestCase):
    def test_zone_is_normalized(self):
        config = config_from_env(
            {
                "AUTOTASK_ZONE": "14",
                "AUTOTASK_USERNAME": API_USER,
                "AUTOTASK_SECRET": API_SECRET,
                "RELAY_API_KEY": CALLER_KEY,
            }
        )
        self.assertEqual(config.target, "https://mcp14.autotask.net/mcp")

    def test_zone_already_prefixed(self):
        config = config_from_env(
            {
                "AUTOTASK_ZONE": "mcp2",
                "AUTOTASK_USERNAME": API_USER,
                "AUTOTASK_SECRET": API_SECRET,
                "RELAY_API_KEY": CALLER_KEY,
            }
        )
        self.assertEqual(config.target, "https://mcp2.autotask.net/mcp")

    def test_missing_zone_is_refused(self):
        with self.assertRaises(RelayError):
            config_from_env({})

    def test_caller_key_is_required(self):
        config = RelayConfig(
            target="https://mcp2.autotask.net/mcp",
            username=API_USER,
            secret=API_SECRET,
            caller_key="",
        )
        with self.assertRaises(RelayError):
            config.validate()

    def test_anonymous_requires_explicit_flag(self):
        config = RelayConfig(
            target="https://mcp2.autotask.net/mcp",
            username=API_USER,
            secret=API_SECRET,
            caller_key="",
            allow_anonymous=True,
        )
        config.validate()
        self.assertTrue(config.caller_ok(None))

    def test_real_target_rejects_mock_host(self):
        config = RelayConfig(
            target="http://127.0.0.1:9911/mcp",
            username=API_USER,
            secret=API_SECRET,
            caller_key=CALLER_KEY,
        )
        with self.assertRaises(RelayError):
            config.validate()

    def test_insecure_target_is_explicitly_test_only(self):
        config = RelayConfig(
            target="http://127.0.0.1:9911/mcp",
            username=API_USER,
            secret=API_SECRET,
            caller_key=CALLER_KEY,
            insecure_target=True,
        )
        config.validate()


class SmokeIntegrationTests(unittest.TestCase):
    def _run(self, *, sse=False):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required, sse=sse) as (up, target):
            with relay(target) as (_relay, url):
                summary = autotask_smoke.smoke(url, relay_key=CALLER_KEY)
        self.assertEqual(summary["server"], "mock-autotask/1.0")
        self.assertEqual(summary["protocol"], "2026-07-28")
        self.assertTrue(summary["session"])
        self.assertEqual(summary["tools"], ["get_ticket", "add_ticket_note"])
        self.assertEqual(len(up.requests), 3)
        for request in up.requests:
            self.assertEqual(request["headers"]["UserName"], API_USER)
            self.assertEqual(request["headers"]["Secret"], API_SECRET)
        return summary

    def test_smoke_json_response(self):
        self._run(sse=False)

    def test_smoke_event_stream_response(self):
        self._run(sse=True)

    def test_smoke_without_key_fails(self):
        required = {"UserName": API_USER, "Secret": API_SECRET}
        with upstream(required=required) as (_up, target):
            with relay(target) as (_relay, url):
                with self.assertRaises(SmokeError):
                    autotask_smoke.smoke(url)


if __name__ == "__main__":
    unittest.main()
