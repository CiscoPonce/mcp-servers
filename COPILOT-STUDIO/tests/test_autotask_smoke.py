"""Autotask smoke-client unit tests: response parsing and guardrails."""

from __future__ import annotations

import json
import unittest
from unittest import mock

import autotask_smoke
from autotask_smoke import SmokeError, _direct_endpoint, _endpoint_allowed, parse_mcp_body


class ResponseParsingTests(unittest.TestCase):
    def test_json_object(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}).encode()
        self.assertEqual(parse_mcp_body("application/json", body)[0]["id"], 1)

    def test_json_array(self):
        body = json.dumps([{"id": 1}, {"id": 2}]).encode()
        self.assertEqual(len(parse_mcp_body("application/json; charset=utf-8", body)), 2)

    def test_empty_body(self):
        self.assertEqual(parse_mcp_body("application/json", b""), [])

    def test_event_stream(self):
        body = (
            b'event: message\n'
            b'data: {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2026-07-28"}}\n'
            b"\n"
        )
        messages = parse_mcp_body("text/event-stream", body)
        self.assertEqual(messages[0]["result"]["protocolVersion"], "2026-07-28")

    def test_event_stream_multiple_and_malformed(self):
        body = (
            b"data: not-json\n\n"
            b'data: {"id":1}\n\n'
            b'data: {"id":2}\n\n'
        )
        self.assertEqual([m["id"] for m in parse_mcp_body("text/event-stream", body)], [1, 2])

    def test_invalid_non_stream_body_raises(self):
        with self.assertRaises(SmokeError):
            parse_mcp_body("text/html", b"<html>bad gateway</html>")


class EndpointGuardTests(unittest.TestCase):
    def test_https_allowed(self):
        _endpoint_allowed("https://relay.example.com/mcp", insecure_http=False)

    def test_local_http_allowed(self):
        _endpoint_allowed("http://127.0.0.1:8080/mcp", insecure_http=False)
        _endpoint_allowed("http://localhost:8080/mcp", insecure_http=False)

    def test_remote_http_refused_without_flag(self):
        with self.assertRaises(SmokeError):
            _endpoint_allowed("http://relay.example.com/mcp", insecure_http=False)

    def test_remote_http_allowed_with_flag(self):
        _endpoint_allowed("http://relay.example.com/mcp", insecure_http=True)

    def test_non_http_scheme_refused(self):
        with self.assertRaises(SmokeError):
            _endpoint_allowed("ftp://relay.example.com/mcp", insecure_http=True)


class DirectModeTests(unittest.TestCase):
    def test_direct_endpoint_from_target(self):
        endpoint = _direct_endpoint({"AUTOTASK_TARGET": "https://mcp9.autotask.net/mcp"})
        self.assertEqual(endpoint, "https://mcp9.autotask.net/mcp")

    def test_direct_endpoint_from_zone(self):
        endpoint = _direct_endpoint({"AUTOTASK_ZONE": "14"})
        self.assertEqual(endpoint, "https://mcp14.autotask.net/mcp")

    def test_direct_endpoint_from_prefixed_zone(self):
        endpoint = _direct_endpoint({"AUTOTASK_ZONE": "mcp2"})
        self.assertEqual(endpoint, "https://mcp2.autotask.net/mcp")

    def test_direct_endpoint_requires_configuration(self):
        with self.assertRaises(SmokeError):
            _direct_endpoint({})

    def test_direct_requires_credentials_before_network(self):
        with mock.patch.object(autotask_smoke, "_request") as request:
            with self.assertRaises(SmokeError):
                autotask_smoke.smoke(
                    "https://mcp2.autotask.net/mcp",
                    direct=True,
                    username="",
                    secret="",
                )
            request.assert_not_called()

    def test_direct_rejects_non_autotask_host(self):
        with mock.patch.object(autotask_smoke, "_request") as request:
            with self.assertRaises(Exception):
                autotask_smoke.smoke(
                    "https://evil.example.com/mcp",
                    direct=True,
                    username="u",
                    secret="s",
                )
            request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
