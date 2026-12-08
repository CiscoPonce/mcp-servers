"""Relay contract tests: header injection, target allowlist, redirect refusal."""

from __future__ import annotations

import json
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import relay_demo
from relay_demo import (
    RelayError,
    credential_headers,
    post_mcp,
    relay_headers,
    relay_post,
    validate_target,
)


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append((dict(self.headers), body, self.path))

        if self.server.redirect_to:
            self.send_response(302)
            self.send_header("Location", self.server.redirect_to)
            payload = b""
        else:
            missing = [
                name
                for name, value in self.server.required.items()
                if self.headers.get(name) != value
            ]
            if missing:
                self.send_response(401)
                payload = json.dumps({"error": "unauthorized", "missing": missing}).encode()
            else:
                self.send_response(200)
                payload = json.dumps({"ok": True}).encode()

        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):  # keep test output quiet
        pass


@contextmanager
def mock_upstream(required=None, redirect_to=None):
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []
    server.required = required or {}
    server.redirect_to = redirect_to
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield server, f"http://{host}:{port}/mcp"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class TargetValidationTests(unittest.TestCase):
    def test_accepts_real_endpoints(self):
        valid = [
            ("https://mcp2.autotask.net/mcp", "autotask"),
            ("https://mcp14.autotask.net/mcp", "autotask"),
            ("https://mcpprde.autotask.net/mcp", "autotask"),
            ("https://mcp.itglue.com/mcp", "itglue"),
            ("https://mcp.eu.itglue.com/mcp", "itglue"),
            ("https://mcp.au.itglue.com/mcp", "itglue"),
            ("https://mcp.concord.rmm.datto.com/mcp", "drmm"),
            ("https://mcp.moscato.rmm.datto.com/mcp", "drmm"),
        ]
        for url, product in valid:
            self.assertEqual(validate_target(url, product), url)

    def test_rejects_credential_exfiltration_targets(self):
        invalid = [
            ("http://mcp2.autotask.net/mcp", "autotask"),
            ("https://evil.example.com/mcp", "autotask"),
            ("https://mcp2.autotask.net.evil.com/mcp", "autotask"),
            ("https://user:pass@mcp2.autotask.net/mcp", "autotask"),
            ("https://mcp2.autotask.net/mcp?redirect=evil", "autotask"),
            ("https://mcp2.autotask.net/mcp#frag", "autotask"),
            ("https://mcp2.autotask.net/other", "autotask"),
            ("https://mcp2.autotask.net.:443/mcp", "autotask"),
            ("https://mcp2.autotask.net:8443/mcp", "autotask"),
            ("https://mcp.concord.rmm.datto.com.evil.com/mcp", "drmm"),
            ("https://mcp.itglue.com/mcp", "autotask"),
        ]
        for url, product in invalid:
            with self.assertRaises(RelayError, msg=url):
                validate_target(url, product)

    def test_unknown_product_rejected(self):
        with self.assertRaises(RelayError):
            validate_target("https://mcp2.autotask.net/mcp", "bogus")


class HeaderInjectionTests(unittest.TestCase):
    def test_autotask_sets_both_headers_and_strips_client_values(self):
        incoming = {
            "Content-Type": "application/json",
            "UserName": "attacker",
            "Secret": "attacker",
            "Authorization": "Bearer caller-token",
            "Cookie": "session=caller",
            "Host": "evil.example.com",
            "Connection": "keep-alive",
            "x-trace": "keep-me",
        }
        headers = relay_headers(
            "autotask",
            {"username": "api-user", "secret": "api-secret"},
            incoming,
            body=b"{}",
        )
        self.assertEqual(headers["UserName"], "api-user")
        self.assertEqual(headers["Secret"], "api-secret")
        self.assertNotIn("Host", headers)
        self.assertNotIn("Connection", headers)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("Cookie", headers)
        self.assertEqual(headers["x-trace"], "keep-me")

    def test_drmm_sets_both_headers(self):
        headers = credential_headers("drmm", api_key="key", api_secret="secret")
        self.assertEqual(headers["x-drmm-api-key"], "key")
        self.assertEqual(headers["x-drmm-api-secret"], "secret")

    def test_itglue_sets_protocol_version(self):
        headers = credential_headers("itglue", api_key="key")
        self.assertEqual(headers["x-api-key"], "key")
        self.assertEqual(headers["MCP-Protocol-Version"], "2026-07-28")

    def test_missing_credential_rejected(self):
        with self.assertRaises(RelayError):
            credential_headers("autotask", username="only-user")
        with self.assertRaises(RelayError):
            credential_headers("drmm", api_key="key")

    def test_control_characters_rejected(self):
        with self.assertRaises(RelayError):
            credential_headers("autotask", username="api\r\nInjected: 1", secret="s")
        with self.assertRaises(RelayError):
            relay_headers(
                "autotask",
                {"username": "u", "secret": "s"},
                {"x-test": "a\r\nInjected: 1"},
            )

    def test_unexpected_credential_field_rejected(self):
        with self.assertRaises(RelayError):
            relay_demo.credentials_for(
                "autotask", {"username": "u", "secret": "s", "extra": "x"}
            )


class UpstreamBehaviourTests(unittest.TestCase):
    def test_upstream_rejects_missing_and_partial_headers(self):
        with mock_upstream({"UserName": "api-user", "Secret": "api-secret"}) as (server, url):
            status, _, body = post_mcp(
                url, b"{}", {"Content-Type": "application/json"}, require_https=False
            )
            self.assertEqual(status, 401)
            self.assertIn("UserName", json.loads(body)["missing"])

            status, _, body = post_mcp(
                url,
                b"{}",
                {"Content-Type": "application/json", "UserName": "api-user"},
                require_https=False,
            )
            self.assertEqual(status, 401)
            self.assertEqual(json.loads(body)["missing"], ["Secret"])

    def test_relay_injects_both_headers_end_to_end(self):
        with mock_upstream({"UserName": "api-user", "Secret": "api-secret"}) as (server, url):
            with mock.patch.object(relay_demo, "validate_target", return_value=url):
                status, _, _ = relay_post(
                    url,
                    "autotask",
                    b"{}",
                    {"username": "api-user", "secret": "api-secret"},
                    incoming_headers={"UserName": "attacker", "Secret": "attacker"},
                    require_https=False,
                    allow_any_port=True,
                )
            self.assertEqual(status, 200)
            received = server.requests[-1][0]
            self.assertEqual(received["UserName"], "api-user")
            self.assertEqual(received["Secret"], "api-secret")

    def test_drmm_relay_end_to_end(self):
        required = {"x-drmm-api-key": "key", "x-drmm-api-secret": "secret"}
        with mock_upstream(required) as (server, url):
            with mock.patch.object(relay_demo, "validate_target", return_value=url):
                status, _, _ = relay_post(
                    url,
                    "drmm",
                    b"{}",
                    {"api_key": "key", "api_secret": "secret"},
                    require_https=False,
                    allow_any_port=True,
                )
            self.assertEqual(status, 200)
            received = server.requests[-1][0]
            self.assertEqual(received["x-drmm-api-key"], "key")
            self.assertEqual(received["x-drmm-api-secret"], "secret")

    def test_relay_does_not_follow_redirects(self):
        with mock_upstream({}) as (target, target_url):
            with mock_upstream({"UserName": "api-user", "Secret": "api-secret"}) as (
                _sink,
                sink_url,
            ):
                target.redirect_to = sink_url
                with mock.patch.object(relay_demo, "validate_target", return_value=target_url):
                    status, headers, _ = relay_post(
                        target_url,
                        "autotask",
                        b"{}",
                        {"username": "api-user", "secret": "api-secret"},
                        require_https=False,
                        allow_any_port=True,
                    )
                self.assertEqual(status, 302)
                self.assertEqual(headers.get("Location"), sink_url)
                self.assertEqual(_sink.requests, [])


if __name__ == "__main__":
    unittest.main()
