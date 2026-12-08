# Architecture

> Community-supported integration. See the support banner in
> [README.md](README.md) and the Pre-Release Terms §4(d).

## Components

```text
┌──────────────────────────┐
│ Microsoft Copilot Studio │
│  agent + skills + tools  │
└────────────┬─────────────┘
             │ Streamable HTTP (MCP)
             │ OAuth 2.0 or one API-key header
             ▼
┌─────────────────────────────────────────────────────────────┐
│ Credential boundary                                         │
│                                                             │
│  IT Glue ──────────────► direct OAuth 2.1                   │
│                                                             │
│  Autotask ─────────────► auth relay ──► mcpX.autotask.net   │
│  Datto RMM ────────────► auth relay ──► mcp.<platform>.rmm  │
│                                                             │
│  Relay holds Kaseya credentials in Key Vault / secret store │
└─────────────────────────────────────────────────────────────┘
             │
             ▼
┌──────────────────────────┐
│ Kaseya hosted MCP server │
│  product API + tenant    │
└──────────────────────────┘
```

The agent never receives a Kaseya API key or secret. For IT Glue, the OAuth
token is held by Copilot Studio's connection. For Autotask and Datto RMM, the
relay holds the two static credential headers and the agent holds only a token
or shared secret for the relay.

## Why the products differ

### IT Glue — direct OAuth

IT Glue's hosted server is the only one whose credential model matches Copilot
Studio's MCP onboarding directly:

- Copilot Studio supports **OAuth 2.0** with the authorization-code flow and
  dynamic client registration.
- IT Glue advertises an **OAuth 2.1** authorization server on regional HTTPS
  endpoints:

| Region | Endpoint |
|---|---|
| NA | `https://mcp.itglue.com/mcp` |
| EU | `https://mcp.eu.itglue.com/mcp` |
| AU | `https://mcp.au.itglue.com/mcp` |

The compatibility risk is not the transport. It is client registration: whether
IT Glue accepts Copilot Studio's callback URL and registration method. The
Claude Desktop handshake is not evidence that Copilot Studio's handshake will
work. Validate both before publishing a guide.

IT Glue API-key mode uses `x-api-key` plus `MCP-Protocol-Version`, so it also
needs a relay if the harness cannot set both headers.

### Autotask PSA — two custom headers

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

### Datto RMM — remote endpoint behind a local bundle

The published `.mcpb` describes itself as connecting Claude Desktop to a
**remote** Datto RMM MCP server. The bundle constructs:

```text
https://mcp.<platform>.rmm.datto.com/mcp
```

Production platforms are `concord`, `merlot`, `pinotage`, `syrah`, `vidal`,
`zinfandel`, and `moscato`; the extension numbers them 1–7. The local package is
a relay. The remote endpoint is the server.

The client sends:

```http
x-drmm-api-key: <api key>
x-drmm-api-secret: <api secret>
```

As with Autotask, Copilot Studio needs header injection, not transport
conversion. The endpoint is not documented in the upstream README; treat it as
an implementation detail until Kaseya confirms it.

## Relay contract

The relay is the only component that holds Kaseya credentials. Its contract is
small enough to review:

1. **Authenticate the caller.** Prefer Entra ID JWT validation with an audience
   and tenant allowlist. A shared secret in the single API-key header is
   acceptable for a pilot but rotates poorly.
2. **Overwrite credentials.** Remove `UserName`, `Secret`, `x-drmm-api-key`,
   `x-drmm-api-secret`, `x-api-key`, and the caller's `Authorization` header from
   the incoming request. Set the product credentials from the secret store. The
   caller's token authenticates the caller to the relay; it must not travel to
   Kaseya.
3. **Allowlist the target.** Accept only `https`, default port, path `/mcp`, no
   user information, no query, no fragment, and a host matching the product's
   pattern.
4. **Do not follow redirects.** Generic HTTP clients strip only `Authorization`
   on a cross-origin redirect; they can forward custom credential headers. Treat
   any 3xx as a failure.
5. **Do not log secrets.** Log header names and outcomes only. If you log
   request bodies, remember they contain client data.
6. **Bound the request.** Apply a timeout, a body-size limit, and rate limiting.
7. **Use one deployment per product and zone.** Do not let a request parameter
   choose the Autotask zone or Datto platform.

`tools/relay_demo.py` implements the target validation, header injection,
redirect refusal, and POST behaviour in dependency-free Python. The APIM policies
in `templates/` show the same contract in Azure API Management.

## Trust boundaries

| Data | Where it lives | Who can read it |
|---|---|---|
| Kaseya API user/secret | Key Vault or relay secret store | Relay managed identity; operators with vault access |
| IT Glue OAuth token | Copilot Studio connection | Copilot Studio runtime |
| Relay shared secret / Entra token | Copilot Studio connection | Copilot Studio runtime |
| Ticket and device content | Request/response bodies | Agent runtime, relay (transient), Kaseya product |
| Audit identity | Kaseya product API user | Product admins; not necessarily the technician |

The last row is a governance issue, not a bug. Kaseya products may record actions
under the API user rather than the person who directed the agent. If technician
attribution matters, issue one API user per technician or add relay-side
attribution logging.

## Threat model

| Threat | Mitigation |
|---|---|
| Prompt injection in a ticket note or device name | Human approval for every mutating tool; narrow tool permissions; disable web search; treat retrieved text as data |
| Credential exfiltration through a crafted URL | Relay target allowlist; no user-controlled host; no redirects |
| Credential leakage in prompts or knowledge | Never put secrets in instructions; keep them in the relay/vault |
| Over-broad access | Dedicated API users; least-privilege security levels; IT Glue Password Access off |
| Silent write from a "read-only" user | Autotask has no granular Add permission for Ticket Notes; disable `add-ticket-note` explicitly |
| Cross-client data blending | One client per request; do not run "all clients" queries; keep client names in scope |
| Runaway API usage | IT Glue throttles at 3,000 requests per 5 minutes; skills already limit calls; add relay rate limits |
| Stale or misleading output | Skills report what was and was not checked; retain that behaviour |

## Sequence: Autotask read

```text
Technician → Copilot Studio agent
agent → relay: POST /autotask/mcp  (Entra token)
relay → Entra: validate token
relay → Key Vault: read UserName + Secret
relay → https://mcp3.autotask.net/mcp: POST initialize
      headers UserName, Secret
server → relay: tools/list
relay → agent: tools/list
agent → relay: tools/call get-ticket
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
| APIM with named values / Key Vault | Production, multiple agents | Policy templates included; add JWT validation and rate limits |
| Azure Function using `relay_demo.py` | Pilot or small deployment | Keep secrets in app settings referencing Key Vault |
| Custom Connector | Microsoft Power Platform-centric shops | Still needs a backend that injects the second header |
| Direct connection | IT Glue only | Validate OAuth registration first |

Do not deploy the relay as an unauthenticated public endpoint. A relay without
caller authentication is an open proxy to a Kaseya tenant.
