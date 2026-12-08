# Architecture

> Community-supported integration. See the support banner in
> [README.md](README.md) and the Pre-Release Terms §4(d).

**Active scope: Autotask PSA.** IT Glue and Datto RMM are described at the end
as deferred reference material.

## Components

```text
┌──────────────────────────┐
│ Microsoft Copilot Studio │
│  agent + skills + tools  │
└────────────┬─────────────┘
             │ Streamable HTTP (MCP)
             │ Entra ID OAuth 2.0, or one x-relay-key
             ▼
┌──────────────────────────────────────────────┐
│ Autotask auth relay (credential boundary)     │
│                                              │
│  - authenticates the caller                  │
│  - reads UserName + Secret from secret store │
│  - overwrites both headers                   │
│  - pins one Autotask zone                    │
│  - refuses redirects                         │
└────────────┬─────────────────────────────────┘
             │ https://mcp<zone>.autotask.net/mcp
             ▼
┌──────────────────────────┐
│ Autotask hosted MCP      │
│  product API + tenant    │
└──────────────────────────┘
```

The agent never receives the Autotask API user or secret. The relay holds them
and the agent holds only a token or shared secret for the relay.

## Autotask relay contract

The relay is the only component that holds Kaseya credentials. Its contract is
small enough to review:

1. **Authenticate the caller.** Prefer Entra ID JWT validation with an audience
   and tenant allowlist. A high-entropy shared secret in the single API-key
   header is acceptable for a local pilot but rotates poorly.
2. **Overwrite credentials.** Remove `UserName`, `Secret`, and the caller's
   `Authorization` header from the incoming request. Set `UserName` and `Secret`
   from the secret store. The caller's token authenticates the caller to the
   relay; it must not travel to Kaseya.
3. **Allowlist the target.** Accept only `https`, default port, path `/mcp`, no
   user information, no query, no fragment, and a host matching
   `mcp<zone>.autotask.net`. Do not let a request parameter choose the zone.
4. **Do not follow redirects.** Generic HTTP clients strip only `Authorization`
   on a cross-origin redirect; they can forward custom credential headers. Treat
   any 3xx as a failure.
5. **Do not log secrets.** Log header names and outcomes only. If you log request
   bodies, remember they contain client data.
6. **Bound the request.** Apply a timeout, a body-size limit, and rate limiting.
7. **Forward the MCP session.** Pass `Mcp-Session-Id` in both directions and
   preserve `MCP-Protocol-Version`.
8. **Use one deployment per zone.** A relay pinned to `mcp2` must not reach
   `mcp14` or another tenant.

`tools/relay_demo.py` implements target validation, header injection, redirect
refusal, and forwarding in dependency-free Python.
`tools/autotask_relay_server.py` wraps it in a runnable HTTP server with a
caller key and a health endpoint. `templates/apim-auth-proxy-policy.xml` shows
the same contract in Azure API Management.

### Why Autotask needs a relay

The hosted Autotask MCP server is at:

```text
https://mcp<zone>.autotask.net/mcp
```

`<zone>` is the Autotask zone token, for example `mcp2`, `mcp14`, `mcpprde`,
`mcppres`, or `mcpprca01`. Derive it from the Autotask API host: replace
`webservices` with `mcp` and append `/mcp`. For `webservices3.autotask.net` the
endpoint is `https://mcp3.autotask.net/mcp`.

The client sends exactly two headers:

```http
UserName: <api user>
Secret: <api secret>
```

The Integration Vendor `Autotask - MCP` is an API tracking identifier on the API
user. The hosted server sends the vendor's integration code; the client does not.

Copilot Studio's API-key option sets one header or query parameter. A relay is
therefore required. It must overwrite both headers from a secret store, not
forward client-supplied values.

## Trust boundaries

| Data | Where it lives | Who can read it |
|---|---|---|
| Autotask API user/secret | Key Vault or relay secret store | Relay managed identity; operators with vault access |
| Relay shared secret / Entra token | Copilot Studio connection | Copilot Studio runtime |
| Ticket content | Request/response bodies | Agent runtime, relay (transient), Autotask |
| Audit identity | Autotask API user | Autotask admins; not necessarily the technician |

The last row is a governance issue, not a bug. Autotask records actions under
the API user rather than the person who directed the agent. If technician
attribution matters, issue one API user per technician or add relay-side
attribution logging.

## Threat model

| Threat | Mitigation |
|---|---|
| Prompt injection in a ticket note or company name | Human approval for `add-ticket-note`; narrow tool permissions; disable web search; treat retrieved text as data |
| Credential exfiltration through a crafted URL | Relay target allowlist; no user-controlled host; no redirects |
| Credential leakage in prompts or knowledge | Never put secrets in instructions; keep them in the relay/vault |
| Over-broad access | Dedicated API-only user; least-privilege security level |
| Silent write from a "read-only" user | Autotask has no granular Add permission for Ticket Notes; disable `add-ticket-note` explicitly |
| Cross-client data blending | One client per request; do not run "all clients" queries |
| Runaway API usage | Add relay rate limits; skills already limit calls |
| Stale or misleading output | Skills report what was and was not checked; retain that behaviour |

## Sequence: Autotask read

```text
Technician → Copilot Studio agent
agent → relay: POST /autotask/mcp  (Entra token or x-relay-key)
relay → Entra: validate token
relay → Key Vault: read UserName + Secret
relay → https://mcp3.autotask.net/mcp: POST initialize
      headers UserName, Secret
server → relay: Mcp-Session-Id + tools/list
relay → agent: tools/list
agent → relay: tools/call get_ticket
relay → server: tools/call
server → agent: ticket data
```

## Sequence: guarded write

```text
Technician → agent: "Add a note to ticket T2026.123"
agent → technician: proposed note text + confirmation prompt
technician → agent: approve
agent → relay → Autotask MCP: tools/call add-ticket-note
server → product: create note under API user
agent → technician: result + link
```

If the agent does not pause, the guardrail is in the wrong layer. Copilot
Studio's tool approval settings, not the MCP server, decide whether a person is
asked. Kaseya cannot verify that a person approved an action.

## Deployment shapes

| Shape | Best for | Notes |
|---|---|---|
| APIM with named values / Key Vault | Production, multiple agents | Policy template included; add JWT validation and rate limits |
| Azure Function using `relay_demo.py` | Pilot or small deployment | Keep secrets in app settings referencing Key Vault |
| Container using `autotask_relay_server.py` | Local validation or a small pilot | Put it behind HTTPS and Entra ID before exposing it |
| Custom Connector | Power Platform-centric shops | Still needs a backend that injects the second header |

Do not deploy the relay as an unauthenticated public endpoint. A relay without
caller authentication is an open proxy to an Autotask tenant.

## Deferred products

### IT Glue — direct OAuth

- Endpoints: `https://mcp.itglue.com/mcp`,
  `https://mcp.eu.itglue.com/mcp`, `https://mcp.au.itglue.com/mcp`.
- Enterprise plan required.
- Copilot Studio OAuth 2.0 must be validated against IT Glue's authorization
  server, including redirect URIs and dynamic client registration.
- API-key mode uses `x-api-key` plus `MCP-Protocol-Version`, so it also needs a
  relay if the harness cannot set both headers.

### Datto RMM — remote endpoint behind a local bundle

- Endpoint: `https://mcp.<platform>.rmm.datto.com/mcp`.
- Platforms: `concord`, `merlot`, `pinotage`, `syrah`, `vidal`, `zinfandel`,
  `moscato`.
- Headers: `x-drmm-api-key`, `x-drmm-api-secret`.
- The local `.mcpb` package is a relay; the remote endpoint is the server. As
  with Autotask, Copilot Studio needs header injection, not transport
  conversion.
- The endpoint is not documented in the upstream README; treat it as an
  implementation detail until Kaseya confirms it.
