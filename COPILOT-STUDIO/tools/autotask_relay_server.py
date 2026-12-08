#!/usr/bin/env python3
"""Runnable Autotask auth relay for local validation and small pilots.

Copilot Studio's MCP API-key option can send one header. Autotask needs two
(``UserName`` and ``Secret``). This server accepts one caller credential
(``x-relay-key``), overwrites both Autotask headers from the environment, and
forwards only to one pinned Autotask zone.

It is deliberately dependency-free so it can run on a laptop, in an Azure
Function, or as the behavioural reference for the APIM policy. For production,
put it behind HTTPS and a real identity provider (Entra ID JWT validation) and
read the credentials from Key Vault rather than environment variables.

Environment:

    AUTOTASK_ZONE       Autotask zone token, e.g. ``2``, ``14`` or ``mcp2``
    AUTOTASK_TARGET     Full endpoint; overrides AUTOTASK_ZONE
    AUTOTASK_USERNAME   API-only user (required)
    AUTOTASK_SECRET     API user secret/password (required)
    RELAY_API_KEY       Caller key expected in ``x-relay-key`` (required)
    RELAY_PORT          Listen port (default 8080)
    RELAY_HOST          Listen address (default 127.0.0.1)
    RELAY_ALLOW_ANONYMOUS  Set to 1 only for an isolated lab

Run:

    export AUTOTASK_ZONE=2
    export AUTOTASK_USERNAME='...'
    export AUTOTASK_SECRET='...'
    export RELAY_API_KEY="$(openssl rand -hex 24)"
    python3 tools/autotask_relay_server.py

Then point the smoke client at ``http://127.0.0.1:8080/mcp``.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import sys
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from relay_demo import (  # noqa: E402
    RelayError,
    post_mcp,
    relay_headers,
    validate_target,
)

PRODUCT = "autotask"
CALLER_HEADER = "x-relay-key"
MAX_BODY_BYTES = 2 * 1024 * 1024
FORWARD_METHODS = {"POST", "GET", "DELETE"}
RELAY_PATHS = {"/mcp", "/autotask/mcp"}
# Response headers worth returning to an MCP client. Everything else is dropped
# so an upstream error page cannot inject cookies or redirects into the relay.
RESPONSE_HEADERS = {
    "content-type",
    "mcp-session-id",
    "cache-control",
    "etag",
    "retry-after",
}


@dataclass(frozen=True)
class RelayConfig:
    target: str
    username: str
    secret: str
    caller_key: str
    timeout: float = 30.0
    allow_anonymous: bool = False
    # Only for local tests and mock upstreams. Autotask itself is always https.
    insecure_target: bool = False
    quiet: bool = False

    @property
    def target_host(self) -> str:
        return urlsplit(self.target).hostname or ""

    def validate(self) -> None:
        # ``insecure_target`` exists only for the test suite and local mock
        # upstreams. It disables the Autotask host/port/https allowlist, so it
        # must never be set for a real deployment.
        if not self.insecure_target:
            validate_target(self.target, PRODUCT)
        if not self.username or not self.secret:
            raise RelayError("AUTOTASK_USERNAME and AUTOTASK_SECRET are required")
        if not self.caller_key and not self.allow_anonymous:
            raise RelayError(
                "RELAY_API_KEY is required; set RELAY_ALLOW_ANONYMOUS=1 only in an "
                "isolated lab"
            )

    def caller_ok(self, supplied: str | None) -> bool:
        if self.allow_anonymous:
            return True
        if not supplied:
            return False
        return hmac.compare_digest(supplied, self.caller_key)


def _zone_target(zone: str) -> str:
    token = zone.strip().lower()
    if not token:
        raise RelayError("AUTOTASK_ZONE is empty")
    if not token.startswith("mcp"):
        token = "mcp" + token
    return f"https://{token}.autotask.net/mcp"


def config_from_env(env: dict[str, str] | None = None) -> RelayConfig:
    env = dict(os.environ if env is None else env)
    target = env.get("AUTOTASK_TARGET", "").strip()
    if not target:
        zone = env.get("AUTOTASK_ZONE", "").strip()
        if not zone:
            raise RelayError("set AUTOTASK_ZONE or AUTOTASK_TARGET")
        target = _zone_target(zone)

    try:
        timeout = float(env.get("RELAY_TIMEOUT", "30"))
    except ValueError as exc:
        raise RelayError("RELAY_TIMEOUT must be a number") from exc

    return RelayConfig(
        target=target,
        username=env.get("AUTOTASK_USERNAME", ""),
        secret=env.get("AUTOTASK_SECRET", ""),
        caller_key=env.get("RELAY_API_KEY", ""),
        timeout=timeout,
        allow_anonymous=env.get("RELAY_ALLOW_ANONYMOUS", "") == "1",
        insecure_target=env.get("RELAY_ALLOW_INSECURE_TARGET", "") == "1",
        quiet=env.get("RELAY_QUIET", "") == "1",
    )


class RelayHandler(BaseHTTPRequestHandler):
    server: "RelayHTTPServer"

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._handle("POST")

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path.split("?", 1)[0] == "/health":
            self._health()
            return
        self._handle("GET")

    def do_DELETE(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._handle("DELETE")

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._send_json(405, {"error": "method_not_allowed"})

    def _health(self) -> None:
        config = self.server.config
        self._send_json(
            200,
            {
                "ok": True,
                "product": PRODUCT,
                "target_host": config.target_host,
                "anonymous": config.allow_anonymous,
            },
        )

    def _handle(self, method: str) -> None:
        if method not in FORWARD_METHODS:
            self._send_json(405, {"error": "method_not_allowed"})
            return
        if self.path.split("?", 1)[0] not in RELAY_PATHS:
            self._send_json(404, {"error": "not_found"})
            return

        config = self.server.config
        if not config.caller_ok(self.headers.get(CALLER_HEADER)):
            self._log("denied", 401)
            self._send_json(401, {"error": "unauthorized"})
            return

        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length else 0
        except ValueError:
            self._log("bad_length", 400)
            self._send_json(400, {"error": "bad_content_length"})
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._log("too_large", 413)
            self._send_json(413, {"error": "payload_too_large"})
            return
        body = self.rfile.read(length) if length else b""

        incoming = {
            key: value
            for key, value in self.headers.items()
            if key.lower() != CALLER_HEADER
        }
        try:
            headers = relay_headers(
                PRODUCT,
                {"username": config.username, "secret": config.secret},
                incoming,
                body=body,
            )
            status, upstream_headers, payload = post_mcp(
                config.target,
                body,
                headers,
                method=method,
                timeout=config.timeout,
                require_https=not config.insecure_target,
            )
        except RelayError as exc:
            self._log(f"upstream_error:{exc}", 502)
            self._send_json(502, {"error": "upstream_unavailable"})
            return

        self._log("forwarded", status)
        self.send_response(status)
        for key, value in upstream_headers.items():
            if key.lower() in RESPONSE_HEADERS:
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(payload)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _log(self, outcome: str, status: int) -> None:
        # Header names and outcomes only. Never header values or bodies.
        if self.server.config.quiet:
            return
        method = getattr(self, "command", "?")
        print(
            f"{self.client_address[0]} {method} {self.path} -> {outcome} {status}",
            file=sys.stderr,
            flush=True,
        )

    def log_message(self, *_args) -> None:
        # Suppress BaseHTTPRequestHandler's default line, which includes no
        # secret but would duplicate our structured line.
        pass


class RelayHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, config: RelayConfig):
        super().__init__(address, RelayHandler)
        self.config = config


def make_server(
    config: RelayConfig, host: str = "127.0.0.1", port: int = 8080
) -> RelayHTTPServer:
    config.validate()
    return RelayHTTPServer((host, port), config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("RELAY_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("RELAY_PORT", "8080"))
    )
    args = parser.parse_args(argv)

    try:
        config = config_from_env()
        server = make_server(config, args.host, args.port)
    except (RelayError, ValueError) as exc:
        print(f"relay: {exc}", file=sys.stderr)
        return 2

    host, port = server.server_address
    print(
        f"Autotask relay listening on http://{host}:{port}/mcp "
        f"-> {config.target}",
        file=sys.stderr,
        flush=True,
    )
    if config.allow_anonymous:
        print(
            "WARNING: RELAY_ALLOW_ANONYMOUS=1 - any caller can use the relay",
            file=sys.stderr,
            flush=True,
        )
    if config.insecure_target:
        print(
            "WARNING: RELAY_ALLOW_INSECURE_TARGET=1 - target allowlist disabled; "
            "use only with a local mock upstream",
            file=sys.stderr,
            flush=True,
        )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
