#!/usr/bin/env python3
"""End-to-end MCP smoke test for an Autotask relay.

Runs the smallest real handshake:

    initialize -> notifications/initialized -> tools/list

against the relay (recommended) or a direct Autotask endpoint (troubleshooting
only). It proves DNS, TLS, the zone, the API user, the secret, header
injection, and MCP session handling before you configure Copilot Studio.

The relay URL and caller key are read from ``--relay`` / ``RELAY_URL`` and
``--relay-key`` / ``RELAY_API_KEY``. Credentials are never printed.

Examples:

    export RELAY_API_KEY='...'
    python3 tools/autotask_smoke.py --relay http://127.0.0.1:8080/mcp

    # Bypass the relay to isolate a credential problem. Uses the two Autotask
    # headers directly and should be run only from a trusted machine.
    export AUTOTASK_ZONE=2 AUTOTASK_USERNAME='...' AUTOTASK_SECRET='...'
    python3 tools/autotask_smoke.py --direct --insecure-http
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from relay_demo import RelayError, validate_target  # noqa: E402

PROTOCOL_VERSION = "2026-07-28"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_PAGES = 20


class SmokeError(RuntimeError):
    """The handshake could not be completed."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise SmokeError(f"refused redirect {code} to {newurl}")


def parse_mcp_body(content_type: str, body: bytes) -> list[dict]:
    """Return every JSON-RPC message in a JSON or event-stream response."""

    text = body.decode("utf-8", "replace")
    if not text.strip():
        return []

    if "text/event-stream" in content_type.lower():
        messages: list[dict] = []
        data: list[str] = []
        for line in text.splitlines():
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif line == "" and data:
                _append_event(messages, "\n".join(data))
                data = []
        if data:
            _append_event(messages, "\n".join(data))
        return messages

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SmokeError(f"response was neither JSON nor event-stream: {exc}") from exc
    return payload if isinstance(payload, list) else [payload]


def _append_event(messages: list[dict], chunk: str) -> None:
    try:
        payload = json.loads(chunk)
    except json.JSONDecodeError:
        return
    if isinstance(payload, list):
        messages.extend(payload)
    else:
        messages.append(payload)


def _endpoint_allowed(url: str, insecure_http: bool) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return
    if parts.scheme != "http":
        raise SmokeError("URL must use https, or http for a local relay")
    host = (parts.hostname or "").lower()
    if insecure_http or host in LOCAL_HOSTS:
        return
    raise SmokeError(
        "refusing plain http to a non-local host; pass --insecure-http only on a "
        "trusted network"
    )


def _request(
    endpoint: str,
    payload: dict,
    *,
    extra_headers: dict[str, str],
    timeout: float,
    opener: urllib.request.OpenerDirector,
) -> tuple[int, dict[str, str], list[dict]]:
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **extra_headers,
    }
    request = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read()
            return response.status, dict(response.headers.items()), parse_mcp_body(
                response.headers.get("Content-Type", ""), body
            )
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        detail = body[:300] if body else exc.reason
        raise SmokeError(f"HTTP {exc.code} from {endpoint}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise SmokeError(f"cannot reach {endpoint}: {exc.reason}") from exc


def _response_for(messages: list[dict], request_id: int) -> dict:
    for message in messages:
        if message.get("id") == request_id:
            if "error" in message:
                raise SmokeError(f"JSON-RPC error: {message['error']}")
            return message.get("result", {})
    raise SmokeError(f"no JSON-RPC response for id {request_id}")


def _header(headers: dict[str, str], name: str) -> str:
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return ""


def smoke(
    endpoint: str,
    *,
    relay_key: str = "",
    username: str = "",
    secret: str = "",
    timeout: float = 30.0,
    insecure_http: bool = False,
    direct: bool = False,
) -> dict:
    """Run initialize + tools/list and return a summary."""

    _endpoint_allowed(endpoint, insecure_http)
    if direct:
        validate_target(endpoint, "autotask", require_https=not insecure_http)

    opener = urllib.request.build_opener(_NoRedirect())
    base_headers: dict[str, str] = {}
    if direct:
        if not username or not secret:
            raise SmokeError("--direct needs AUTOTASK_USERNAME and AUTOTASK_SECRET")
        base_headers["UserName"] = username
        base_headers["Secret"] = secret
    elif relay_key:
        base_headers["x-relay-key"] = relay_key

    request_id = 1
    init_headers = dict(base_headers)
    _, headers, messages = _request(
        endpoint,
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "kaseya-autotask-smoke", "version": "0.1.0"},
            },
        },
        extra_headers=init_headers,
        timeout=timeout,
        opener=opener,
    )
    init = _response_for(messages, request_id)
    session_id = _header(headers, "Mcp-Session-Id")
    negotiated = init.get("protocolVersion") or PROTOCOL_VERSION

    session_headers = dict(base_headers)
    session_headers["MCP-Protocol-Version"] = negotiated
    if session_id:
        session_headers["Mcp-Session-Id"] = session_id

    request_id += 1
    _request(
        endpoint,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        extra_headers=session_headers,
        timeout=timeout,
        opener=opener,
    )

    tools: list[str] = []
    cursor = ""
    for _ in range(MAX_PAGES):
        request_id += 1
        params = {"cursor": cursor} if cursor else {}
        _, _, messages = _request(
            endpoint,
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/list",
                "params": params,
            },
            extra_headers=session_headers,
            timeout=timeout,
            opener=opener,
        )
        result = _response_for(messages, request_id)
        tools.extend(
            tool.get("name", "<unnamed>") for tool in result.get("tools", [])
        )
        cursor = result.get("nextCursor") or ""
        if not cursor:
            break

    server = init.get("serverInfo", {})
    return {
        "endpoint": endpoint,
        "server": f"{server.get('name', '?')}/{server.get('version', '?')}",
        "protocol": negotiated,
        "session": bool(session_id),
        "tool_count": len(tools),
        "tools": tools,
    }


def _direct_endpoint(env: dict[str, str]) -> str:
    target = env.get("AUTOTASK_TARGET", "").strip()
    if target:
        return target
    zone = env.get("AUTOTASK_ZONE", "").strip()
    if not zone:
        raise SmokeError("--direct needs AUTOTASK_TARGET or AUTOTASK_ZONE")
    token = zone.lower()
    if not token.startswith("mcp"):
        token = "mcp" + token
    return f"https://{token}.autotask.net/mcp"


def main(argv: list[str] | None = None) -> int:
    env = os.environ
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--relay",
        default=env.get("RELAY_URL", "http://127.0.0.1:8080/mcp"),
        help="Relay MCP URL (default: RELAY_URL or http://127.0.0.1:8080/mcp)",
    )
    parser.add_argument(
        "--relay-key",
        default=env.get("RELAY_API_KEY", ""),
        help="Caller key for x-relay-key (default: RELAY_API_KEY)",
    )
    parser.add_argument(
        "--direct",
        action="store_true",
        help="Bypass the relay and use UserName/Secret directly (troubleshooting)",
    )
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--insecure-http",
        action="store_true",
        help="Allow plain http to a non-local host (never for real credentials)",
    )
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args(argv)

    try:
        endpoint = _direct_endpoint(env) if args.direct else args.relay
        summary = smoke(
            endpoint,
            relay_key=args.relay_key,
            username=env.get("AUTOTASK_USERNAME", ""),
            secret=env.get("AUTOTASK_SECRET", ""),
            timeout=args.timeout,
            insecure_http=args.insecure_http,
            direct=args.direct,
        )
    except (SmokeError, RelayError) as exc:
        print(f"smoke: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    print(f"endpoint:   {summary['endpoint']}")
    print(f"server:     {summary['server']}")
    print(f"protocol:   {summary['protocol']}")
    print(f"session:    {'present' if summary['session'] else 'not issued'}")
    print(f"tools:      {summary['tool_count']}")
    for name in summary["tools"]:
        print(f"  - {name}")
    if not summary["tools"]:
        print("warning: the server returned an empty tool list", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
