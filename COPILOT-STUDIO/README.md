# Kaseya MCP servers for Microsoft Copilot Studio

> **Community-supported, not a Kaseya-supported integration.**
>
> Kaseya certifies its MCP servers for Claude Desktop and Claude Code only. Under
> the [Kaseya MCP Servers Pre-Release Terms](../GOVERNANCE/MCP-PRERELEASE-TERMS.md)
> §4(d), other AI services may work but are used at your own risk and are not
> supported by Kaseya. This directory is a community contribution. Do not present
> it to a customer as an official Kaseya product.
>
> If you build or operate this integration for more than one Kaseya customer, or
> include it in a product or service you offer, §6A requires an Integration
> Alliance Agreement with Kaseya (for example the Kaseya Technology Alliance
> Program or the Autotask Integration Hub). A Private Integration for one
> customer that engages you is permitted.

This package connects the hosted Kaseya MCP servers to a Microsoft Copilot Studio
agent:

| Product | Path | Copilot Studio fit | What is required |
|---|---|---|---|
| **IT Glue** | Direct OAuth 2.0/2.1 | High | Enterprise plan; confirm client registration and redirect URIs in your tenant |
| **Autotask PSA** | Auth relay | Partial | Relay injects `UserName` and `Secret` |
| **Datto RMM** | Auth relay | Partial | Relay injects `x-drmm-api-key` and `x-drmm-api-secret` |

The relay exists because Copilot Studio's MCP API-key option can send
**one header** or **one query parameter**, while Autotask and Datto RMM each
require **two** credential headers. The upstream servers use Streamable HTTP,
which Copilot Studio supports; no transport conversion is needed.

## Directory map

```text
COPILOT-STUDIO/
├── README.md                       # this file
├── ARCHITECTURE.md                 # trust boundaries, auth flows, relay design
├── TROUBLESHOOTING.md              # symptom → cause → fix
├── Makefile                        # make test / validate / package
├── templates/
│   ├── agent-instructions.md       # paste into the Copilot Studio agent
│   ├── apim-auth-proxy-policy.xml  # Autotask APIM policy (reference)
│   └── apim-datto-rmm-policy.xml   # Datto RMM APIM policy (reference)
├── skills/
│   ├── README.md                   # packaging rules and curation
│   ├── manifest.json               # generated agent → skill mapping
│   ├── autotask/                   # 2 skill directories
│   ├── itglue/                     # 6 skill directories
│   └── drmm/                       # 9 skill directories
├── tools/
│   ├── skilllib.py                 # parser + manifest builder
│   ├── build_manifest.py           # regenerate skills/manifest.json
│   ├── validate_skills.py          # schema and size report
│   ├── relay_demo.py               # reference header-injection relay
│   └── package_agents.py           # build per-agent zip packages
└── tests/
    ├── run_tests.py                # unittest entry point
    ├── test_skills.py
    ├── test_manifest.py
    ├── test_docs.py
    ├── test_relay.py
    └── test_package.py
```

## Prerequisites

- A Microsoft Copilot Studio environment and an agent using the current agent
  experience (Skills tab available).
- An active Kaseya product subscription with API access enabled:
  - **IT Glue:** Enterprise plan for the hosted MCP server and OAuth.
  - **Autotask:** an API-only user created with Integration Vendor
    **`Autotask - MCP`** as its API tracking identifier.
  - **Datto RMM:** an API key and secret from **Portal → User Profile → API
    Settings**, and the platform number or slug (for example `2` or `merlot`).
- Python 3.9+ with PyYAML for local validation. No cloud resources are required
  for the tests.
- For production relays: Azure API Management, Azure Functions, or another
  HTTPS proxy with a secret store (Key Vault, environment secret, or managed
  identity).

## Local validation (no tenant required)

```bash
cd COPILOT-STUDIO
make test
```

The suite checks:

- every `SKILL.md` parses, has `name` and `description`, and matches its
  directory name;
- `references/` and `assets/` survive packaging;
- the manifest is current, every agent has at most 8 skills, and a `ready`
  agent contains no oversized skill;
- the documentation does not repeat the corrected false claims (transport,
  auth, `.mcpb` ownership, invented skill names, unsupported dates);
- endpoint and header facts match the artifacts in `AUTOTASK/`, `ITGLUE/`, and
  `RMM/`;
- the relay injects both headers, refuses a non-Kaseya host, strips
  client-supplied credential headers, and does not follow redirects.

Useful commands:

```bash
python3 tools/validate_skills.py        # human-readable skill report
python3 tools/build_manifest.py         # regenerate manifest.json
python3 tools/build_manifest.py --check # fail if manifest is stale
python3 tools/package_agents.py         # build ready-agent zips in dist/
```

## Configure IT Glue (direct OAuth)

1. In Copilot Studio, open the agent → **Tools** → **Add tool** → **MCP**.
2. Use the regional endpoint:
   - NA: `https://mcp.itglue.com/mcp`
   - EU: `https://mcp.eu.itglue.com/mcp`
   - AU: `https://mcp.au.itglue.com/mcp`
3. Choose **OAuth 2.0**. If the wizard asks for manual values, use the
   authorization-server metadata published by IT Glue for your region. Do not
   reuse the client registration or redirect URI from Claude Desktop.
4. Complete consent as an IT Glue user whose role and organization restrictions
   match what the agent should see.
5. Confirm the tool list appears before adding skills.

The upstream README prefers OAuth because it inherits the signed-in user's
permissions. An IT Glue API key also works, but it uses **two** headers
(`x-api-key` and `MCP-Protocol-Version`), so API-key mode needs the same relay
pattern as Autotask and Datto RMM.

If consent fails, the usual causes are an unregistered redirect URI, a tenant
that blocks user consent, or an IT Glue account that is not on the Enterprise
plan. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Configure Autotask PSA (auth relay)

### 1. Deploy the relay

Use `tools/relay_demo.py` as the behavioural reference, or the APIM policy in
`templates/apim-auth-proxy-policy.xml`. The relay must:

- accept the request from Copilot Studio;
- authenticate the caller (recommended: Entra ID JWT validation, or a
  high-entropy shared secret in the single API-key header);
- read the Autotask API user and secret from a secret store;
- **overwrite** `UserName` and `Secret` — never pass through client values;
- strip the caller's `Authorization` header before forwarding, so the Copilot
  Studio token cannot leak to Kaseya;
- forward only to `https://mcp<zone>.autotask.net/mcp`;
- refuse redirects.

### 2. Add the MCP server in Copilot Studio

1. **Tools** → **Add tool** → **MCP**.
2. URL: your relay URL, for example
   `https://kaseya-relay.example.com/autotask/mcp`.
3. Transport: **Streamable HTTP**.
4. Authentication: OAuth 2.0 to the relay, or API key with the single header the
   relay expects. The relay supplies the two Autotask headers upstream.
5. Confirm the tool list appears.

### 3. Create the API user

The integration vendor is an API tracking identifier on the Autotask API user.
The hosted server sends that code; the client sends only `UserName` and
`Secret`. Use the narrowest security level that supports the tools you enable.

## Configure Datto RMM (auth relay)

Datto RMM already publishes a remote Streamable HTTP MCP endpoint at:

```text
https://mcp.<platform>.rmm.datto.com/mcp
```

Production platform slugs are `concord`, `merlot`, `pinotage`, `syrah`, `vidal`,
`zinfandel`, and `moscato` (numbers 1–7 in the Claude Desktop extension). The
`.mcpb` bundle is a local relay to this endpoint, not the server itself.

1. Deploy the relay with `templates/apim-datto-rmm-policy.xml` or your own.
2. Inject `x-drmm-api-key` and `x-drmm-api-secret` from a secret store.
3. Restrict the upstream host to `mcp.<platform>.rmm.datto.com`; do not let a
   caller choose an arbitrary host.
4. Add the relay URL to Copilot Studio as a Streamable HTTP MCP server.
5. The endpoint is not documented in the upstream README. Confirm it with
   Kaseya before publishing a guide that depends on it.

## Add skills

Copilot Studio accepts a skill file or a skill package. The upstream packages
contain **17 skill directories**, each with `SKILL.md` plus optional
`references/` and `assets/`. Keep the directory shape; flattening drops files
that the instructions rely on.

Recommended configurations are in `skills/manifest.json`:

| Agent | Skills | Readiness |
|---|---|---|
| `kaseya-autotask` | 2 | Ready |
| `kaseya-itglue` | 6 | Ready |
| `kaseya-drmm-core` | 4 | Ready (every SKILL.md ≤ 20,000 chars) |
| `kaseya-drmm-triage` | 2 | Requires trim |
| `kaseya-drmm-hygiene` | 3 | Requires trim |

Build ready packages:

```bash
cd COPILOT-STUDIO
python3 tools/package_agents.py
```

Upload `dist/kaseya-autotask.zip`, `dist/kaseya-itglue.zip`, and
`dist/kaseya-drmm-core.zip` to the matching agents. Each zip contains
`skills/<skill-name>/...` and excludes `.claude-plugin/`.

Five Datto RMM skill bodies exceed the conservative 20,000-character
declarative-agent ceiling:

| Skill | Body characters |
|---|---|
| `drmm-morning-pulse` | 25,032 |
| `drmm-device-quick-look` | 23,940 |
| `drmm-stale-and-ghost-devices` | 22,201 |
| `drmm-software-finder` | 21,203 |
| `drmm-security-coverage-gaps` | 20,741 |

They are preserved intact. Either trim them with the author's intent intact,
verify the real limit in your Copilot Studio harness, or use
`kaseya-drmm-core`. Do not silently truncate them; a truncated procedure can
change what the agent believes it checked.

## Agent instructions and guardrails

Start from `templates/agent-instructions.md`. At minimum:

- **Human in the loop.** Require explicit confirmation before any create,
  update, delete, job, or alert action.
- **Least privilege.** Use dedicated API users and the narrowest security
  levels. Leave IT Glue Password Access off unless a documented use case needs
  it.
- **No secrets in prompts.** Never put API keys, secrets, or bearer tokens in
  agent instructions, topics, or knowledge.
- **Disable web search** for agents that handle client documentation, so public
  results cannot be blended into private MSP data.
- **Tool permissions.** Disable tools you do not need. In particular, Autotask
  has no granular "Add" permission for Ticket Notes; a read-only security level
  can still create notes. Disable `add-ticket-note` in the agent if the
  deployment is meant to be read-only.
- **Label drafts.** IT Glue write skills create drafts or unpublished documents;
  keep the approval step.

## Manual tenant checklist

Run this after local tests pass:

1. Add IT Glue with OAuth; complete consent; confirm tools list.
2. Add the Autotask relay; confirm both upstream headers arrive (relay logs
   should record header **names**, never values).
3. Add the Datto RMM relay; confirm the platform endpoint and both headers.
4. Upload one ready skill package per product; confirm the orchestrator selects
   it for a matching request.
5. Ask a read-only question per product and verify the answer cites real
   records.
6. Attempt a write that requires confirmation; confirm the agent pauses and the
   action is recorded under the API user, not the technician.
7. Confirm web search is off.
8. Review the tenant audit log and the relay log for credential leakage.

## Legal and support

- `LICENSE.md` is Apache 2.0 for documentation and skills.
- The `.mcpb` bundles, scripts, and hosted servers are proprietary to Kaseya and
  governed by the [Pre-Release Terms](../GOVERNANCE/MCP-PRERELEASE-TERMS.md).
- §4(d): only the AI services named in Kaseya documentation are supported.
  Copilot Studio is not named.
- §6A: multi-customer use needs an Integration Alliance Agreement.
- Community contributions are covered by
  [GOVERNANCE/DISCLAIMERS.md](../GOVERNANCE/DISCLAIMERS.md), including its
  "AS IS" warranty disclaimer.

See [../plan.md](../plan.md) for the full review, corrections, and evidence
appendix.
