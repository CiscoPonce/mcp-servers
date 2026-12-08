"""Reference auth relay for Kaseya MCP servers in front of Copilot Studio.

Copilot Studio's MCP onboarding can send one API-key header (or one query
parameter). Autotask PSA needs two custom headers (``UserName`` and ``Secret``),
and Datto RMM needs two (``x-drmm-api-key`` and ``x-drmm-api-secret``). This
module is the small amount of code a relay needs: validate the upstream target,
strip client-supplied credential headers, inject the real ones from a secret
store, and refuse redirects.

It is deliberately dependency-free so it can be dropped into an Azure Function
or reviewed as the reference behaviour for an APIM policy. Do not ship it with
credentials in code or environment variables that the agent can read.
"""

from __future__ import annotations

import http.client
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MCP_PROTOCOL_VERSION = "2026-07-28"


class RelayError(RuntimeError):
    """The relay refused to forward a request."""


@dataclass(frozen=True)
class Product:
    name: str
    host_re: re.Pattern[str]
    credentials: tuple[str, str]
    credential_headers: tuple[str, str]


PRODUCTS: dict[str, Product] = {
    "autotask": Product(
        name="autotask",
        host_re=re.compile(r"^mcp[a-z0-9]*\.autotask\.net$"),
        credentials=("username", "secret"),
        credential_headers=("UserName", "Secret"),
    ),
    "itglue": Product(
        name="itglue",
        host_re=re.compile(r"^mcp(?:\.(?:eu|au))?\.itglue\.com$"),
        credentials=("api_key", "protocol_version"),
        credential_headers=("x-api-key", "MCP-Protocol-Version"),
    ),
    "drmm": Product(
        name="drmm",
        host_re=re.compile(r"^mcp\.[a-z0-9-]+\.rmm\.datto\.com$"),
        credentials=("api_key", "api_secret"),
        credential_headers=("x-drmm-api-key", "x-drmm-api-secret"),
    ),
}

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def product(name: str) -> Product:
    try:
        return PRODUCTS[name]
    except KeyError as exc:
        raise RelayError(f"unknown product {name!r}") from exc


def validate_target(
    url: str,
    product_name: str,
    *,
    require_https: bool = True,
    allow_any_port: bool = False,
) -> str:
    """Return a canonical target URL or raise.

    The relay must only send Kaseya credentials to a Kaseya MCP host. Anything
    else is a credential-exfiltration bug waiting to happen.
    """

    spec = product(product_name)
    parts = urlsplit(url)
    if require_https and parts.scheme != "https":
        raise RelayError("target must use https")
    if parts.scheme not in {"https", "http"}:
        raise RelayError("target must be an http(s) URL")
    if parts.username or parts.password or "@" in parts.netloc:
        raise RelayError("target must not contain user information")
    if parts.query or parts.fragment:
        raise RelayError("target must not contain a query or fragment")
    if parts.path != "/mcp":
        raise RelayError("target path must be /mcp")
    if not allow_any_port and parts.port not in (None, 443, 80):
        raise RelayError("target must use the default port")
    host = (parts.hostname or "").lower()
    if host.endswith(".") or not spec.host_re.match(host):
        raise RelayError(f"target host {host!r} is not a {spec.name} MCP host")
    return url


def credential_headers(
    product_name: str,
    *,
    username: str | None = None,
    secret: str | None = None,
    api_key: str | None = None,
    api_secret: str | None = None,
    protocol_version: str = MCP_PROTOCOL_VERSION,
) -> dict[str, str]:
    """Build the credential headers for one product from secret-store values."""

    spec = product(product_name)
    values = {
        "autotask": {"username": username, "secret": secret},
        "itglue": {
            "api_key": api_key,
            "protocol_version": protocol_version,
        },
        "drmm": {"api_key": api_key, "api_secret": api_secret},
    }[spec.name]

    headers: dict[str, str] = {}
    for key, header in zip(spec.credentials, spec.credential_headers):
        value = values.get(key)
        if not isinstance(value, str) or not value:
            raise RelayError(f"{spec.name}: missing {key} for header {header}")
        if any(ch in value for ch in "\r\n\0"):
            raise RelayError(f"{spec.name}: {key} contains a control character")
        headers[header] = value
    return headers


def relay_headers(
    product_name: str,
    credentials: dict[str, str],
    incoming: dict[str, str] | None = None,
    *,
    body: bytes = b"",
) -> dict[str, str]:
    """Return headers safe to forward upstream.

    Incoming credential, hop-by-hop, framing, and host headers are discarded so
    a caller cannot override the relay's credentials or smuggle a request to a
    different host.
    """

    spec = product(product_name)
    blocked = {h.lower() for h in spec.credential_headers}
    blocked |= HOP_BY_HOP | {
        "host",
        "content-length",
        "authorization",
        "cookie",
        "set-cookie",
    }

    headers: dict[str, str] = {}
    for key, value in (incoming or {}).items():
        if key.lower() in blocked:
            continue
        if any(ch in value for ch in "\r\n\0"):
            raise RelayError(f"incoming header {key!r} contains a control character")
        headers[key] = value

    headers.setdefault("Content-Type", "application/json")
    headers.setdefault("Accept", "application/json, text/event-stream")
    headers.update(credentials_for(product_name, credentials))
    if body:
        headers["Content-Length"] = str(len(body))
    return headers


def credentials_for(
    product_name: str, credentials: dict[str, str]
) -> dict[str, str]:
    spec = product(product_name)
    allowed = set(spec.credentials)
    unknown = set(credentials) - allowed
    if unknown:
        raise RelayError(
            f"{spec.name}: unexpected credential fields {sorted(unknown)}"
        )
    return credential_headers(product_name, **credentials)


def post_mcp(
    target: str,
    body: bytes,
    headers: dict[str, str],
    *,
    method: str = "POST",
    timeout: float = 30.0,
    require_https: bool = True,
) -> tuple[int, dict[str, str], bytes]:
    """Send one MCP message. Redirects are returned, never followed.

    A followed redirect would forward custom credential headers to the redirect
    target, because generic HTTP clients only strip ``Authorization``.

    ``method`` is normally ``POST``. Streamable HTTP also allows ``GET`` to open
    a server-to-client stream and ``DELETE`` to end a session, so the runnable
    relay forwards those too.
    """

    parts = urlsplit(target)
    if parts.scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            parts.hostname or "", parts.port, timeout=timeout
        )
    elif parts.scheme == "http" and not require_https:
        conn = http.client.HTTPConnection(
            parts.hostname or "", parts.port, timeout=timeout
        )
    else:
        raise RelayError("target must use https")

    path = parts.path
    if parts.query:
        path += "?" + parts.query

    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        payload = response.read()
        return response.status, dict(response.getheaders()), payload
    except OSError as exc:
        raise RelayError(f"upstream request failed: {exc}") from exc
    finally:
        conn.close()


def relay_post(
    target: str,
    product_name: str,
    body: bytes,
    credentials: dict[str, str],
    *,
    incoming_headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    require_https: bool = True,
    allow_any_port: bool = False,
) -> tuple[int, dict[str, str], bytes]:
    """Validate the target, inject credentials, and POST one MCP message."""

    validate_target(
        target,
        product_name,
        require_https=require_https,
        allow_any_port=allow_any_port,
    )
    headers = relay_headers(
        product_name, credentials, incoming_headers, body=body
    )
    return post_mcp(
        target,
        body,
        headers,
        timeout=timeout,
        require_https=require_https,
    )
