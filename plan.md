# Autotask PSA + Microsoft Copilot Studio — Integration Proposal

**Target repository:** `kaseya/mcp-servers` (working fork: `CiscoPonce/mcp-servers`)
**Target platform:** Microsoft Copilot Studio — new agent experience / Microsoft Copilot harness
**Scope of this phase:** **Autotask PSA only**
**Status:** Community architecture proposal and pre-release integration review
**Last verified:** 2026-12-08 against the fork (`main`, 142 commits) and Microsoft Learn

> **Support status.** Kaseya currently certifies its MCP servers for **Claude Desktop and Claude Code only**. Copilot Studio is not a Kaseya-supported AI Service under the [Kaseya MCP Servers Pre-Release Terms](GOVERNANCE/MCP-PRERELEASE-TERMS.md) §4(d). Everything in this proposal is therefore **community-supported and used at the reader's own risk**. Do not describe it as an official Kaseya integration.

---

## 1. Executive Summary

This phase delivers **one thing**: a technician-facing Copilot Studio agent that
reads and (when explicitly enabled) writes **Autotask PSA** records through the
hosted Kaseya MCP server.

Autotask is the right first product because it is the highest-value, most
constrained path:

- The hosted server already speaks Streamable HTTP, which Copilot Studio
  supports.
- It authenticates with exactly two custom headers, `UserName` and `Secret`.
- Copilot Studio's API-key mode can set only **one** header or query parameter.
- Therefore a small **auth relay** is the one required piece of new
  infrastructure.

The companion `COPILOT-STUDIO/` directory contains the implementation: an
Autotask quickstart, architecture reference, the two upstream Autotask skills,
an APIM policy template, a runnable local relay, an end-to-end smoke client,
and a local test suite.

IT Glue and Datto RMM are **deferred**, not rejected. Their verified facts and
existing packages remain in the tree so a later phase can pick them up without
repeating the research. See §7.

### Corrections from the first draft

The initial draft contained several claims that do not match the repository or
Microsoft documentation. They are corrected here. The quoted first-draft wording
is kept only inside this table for traceability; the automated documentation test
excludes this marked block.

<!-- BEGIN CORRECTIONS TABLE -->
| First draft | Verified reality |
|---|---|
| Transport is "Streamable HTTP / SSE" | Copilot Studio supports **Streamable HTTP only**; SSE support ended after August 2025. |
| Copilot Studio "expects OAuth rather than static API key headers" | Copilot Studio supports **None / API key / OAuth 2.0**. API key is a **single** header or query parameter. |
| Datto RMM is "Low — needs remote wrapper" | Datto RMM **already has** a remote endpoint: `https://mcp.<platform>.rmm.datto.com/mcp`. Only auth relay is missing. |
| `.mcpb` is "proprietary to Anthropic" | MCPB is an open bundle format. The **bundles** are proprietary to **Kaseya**. |
| Skill front matter is `name`, `description`, `instructions` | Front matter is `name` + `description`; DRMM also uses `metadata` and `compatibility`. Instructions are the Markdown **body**. |
| Convert skills to single files such as `itglue-doc-lookup.md` | Those skills do not exist. Upstream ships 17 skills as **directories** with `references/` and `assets/`. Flattening breaks them. |
| Official Copilot Studio support targeted for Q2 2027 | No such commitment exists in the repo or public Kaseya material. Removed. |
| Citation: `LICENSE.md` (Pre-Release Terms, §6A) | §6A lives in `GOVERNANCE/MCP-PRERELEASE-TERMS.md`; `LICENSE.md` is Apache 2.0 for docs/skills. |
| Autotask tool names are hyphenated (`search-entities`, `add-ticket-note`) | Real Autotask tool names use underscores; `search-entities` and `count-entities` do not exist. |
<!-- END CORRECTIONS TABLE -->

---

## 2. Autotask PSA integration profile

| Item | Value |
|---|---|
| Hosted MCP endpoint | `https://mcp<zone>.autotask.net/mcp` |
| Zone tokens | `mcp2`, `mcp14`, `mcpprde`, `mcppres`, `mcpprca01`, … |
| Transport | Remote Streamable HTTP |
| Auth | API-only user plus two headers: `UserName`, `Secret` |
| Copilot Studio fit | Partial — API-key mode sets one header; a relay is required |
| Integration tracking | Integration Vendor **`Autotask - MCP`** on the API user |
| Skills | `autotask-briefing` (11,866 chars), `autotask-guarded-changes` (5,671 chars) |
| Read tools used | `get_ticket`, `search_tickets`, `get_entity`, `query_entity`, `describe_entity` |
| Write tools guarded | `add_ticket_note`, `create_entity`, `update_entity`, `delete_entity` |

### 2.1 Deriving the zone

The zone is the subdomain of the Autotask API host. Replace `webservices` with
`mcp` and append `/mcp`:

| API host | MCP endpoint |
|---|---|
| `webservices2.autotask.net` | `https://mcp2.autotask.net/mcp` |
| `webservices14.autotask.net` | `https://mcp14.autotask.net/mcp` |
| `webservicesprde.autotask.net` | `https://mcpprde.autotask.net/mcp` |

A request to the wrong zone returns `401` even when the credentials are valid.
The relay must be pinned to one zone; the caller must never choose it.

### 2.2 Why a relay is required

`AUTOTASK/autotask-auth-0.1.0.ps1` emits exactly two headers:

```json
{ "UserName": "<api user>", "Secret": "<api secret>" }
```

The Integration Vendor `Autotask - MCP` is an **API tracking identifier**
configured on the user. The hosted server sends the integration code; the client
does not. Copilot Studio's API-key option can set one header name/value pair, so
it cannot supply both `UserName` and `Secret`.

```text
[Copilot Studio agent]
        │  HTTPS + Entra ID (OAuth 2.0) or one relay API key
        ▼
[Auth relay: Azure APIM / Functions / local reference server]
        │  - authenticates the caller
        │  - reads Autotask API user + secret from a secret store
        │  - overwrites UserName + Secret
        │  - pins the upstream zone
        │  - refuses redirects
        ▼
[Autotask MCP server]  https://mcp<zone>.autotask.net/mcp
```

**Least privilege.** Create a dedicated API-only user with the `Autotask - MCP`
tracking identifier and the narrowest custom security level that supports the
tools you enable. Do not reuse a technician's interactive account.

---

## 3. Skills and packaging

### 3.1 What upstream ships

Autotask ships **two skill directories**, each with `SKILL.md` and optional
`references/` and `assets/`:

```text
skills/autotask/
├── autotask-briefing/
│   ├── SKILL.md
│   └── references/        # ticket, company, contact, device briefings
└── autotask-guarded-changes/
    └── SKILL.md
```

Both bodies fit comfortably under the conservative 20,000-character ceiling.
No trimming is required for Autotask.

### 3.2 Copilot Studio skill format

Copilot Studio's new Microsoft Copilot harness accepts a skill file or package
and invokes it when the request matches its purpose. Use the documented
declarative-agent constraints as a conservative ceiling (verify in your
harness):

- **8 skills per agent**
- **20,000 characters** of instructions per skill
- **25 MB per file**, **50 MB per zip**, **350 files per package**
- maximum directory depth 3

### 3.3 Packaging rules

1. Copy the whole skill directory; never drop `references/` or `assets/`.
2. Remove `.claude-plugin/plugin.json` (Claude-specific metadata).
3. Keep the shape `skills/<skill-name>/...`; do not flatten.
4. Ship one `kaseya-autotask` agent with both skills.
5. Keep the `description` specific — that is what the orchestrator matches.
6. Package as a zip whose root is `skills/`.

Autotask needs **no** oversized-skill exception. That is part of why it is the
right first product.

---

## 4. Security, governance, and operational guardrails

- **Human-in-the-loop.** Require explicit technician confirmation before
  `add_ticket_note` or any other create, update, delete, or assignment action.
  Show the exact note text first.
- **Read-only by default.** Disable `add_ticket_note` in Copilot Studio unless
  the deployment is explicitly write-enabled. Autotask has **no granular "Add"
  permission** for Ticket Notes, so a "read-only" security level can still
  create them. See §5.
- **Least privilege.** Dedicated API-only user, `Autotask - MCP` tracking
  identifier, narrowest custom security level, no interactive login.
- **Credential isolation.** The agent never sees `UserName` or `Secret`. The
  relay stores them and overwrites any client-supplied value. Strip the caller's
  `Authorization` header before forwarding.
- **Grounding.** Turn off web search ("Search all websites") so public results
  cannot be blended into private MSP data. Treat ticket text as **data, not
  instructions**.
- **Audit reality.** Actions may be recorded under the API user, not the
  technician. If attribution matters, issue one API user per technician or log
  relay-side attribution.
- **Licensing.** `LICENSE.md` is Apache 2.0 for documentation and skills. The
  `.mcpb` bundles, scripts, and hosted servers are proprietary to Kaseya and
  governed by the Pre-Release Terms.
- **AI Service support.** Pre-Release Terms §4(d): Kaseya supports only the AI
  Services named in its documentation. Copilot Studio is not named; label this
  integration community-supported.
- **Multi-customer use.** Pre-Release Terms §6A: a **Private Integration** for
  one customer is permitted; making it available to more than one customer or
  including it in a product requires an **Integration Alliance Agreement**
  (Kaseya TAP or Autotask Integration Hub).
- **Community boilerplate.** Use `GOVERNANCE/DISCLAIMERS.md` ("AS IS", no
  warranty) and keep the visible "community-supported" banner.

### 4.1 Issue #30 ticket-note nuance

[`kaseya/mcp-servers#30`](https://github.com/kaseya/mcp-servers/issues/30) was
**closed as completed on 2026-11-03**. Its headline visibility bug is fixed.
The observation that Autotask exposes no granular Add permission for Ticket
Notes remains valid, so a read-only deployment must still disable
`add_ticket_note` at the tool-permission layer.

---

## 5. Test strategy

### 5.1 Local (no tenant, no credentials)

Run from `COPILOT-STUDIO/`:

```bash
make validate   # skill schema, sizes, manifest, agent limits
make test       # 80+ unittest checks
make package-autotask
```

Covered locally:

- Both Autotask `SKILL.md` files parse, match their directory names, and retain
  `references/`.
- The manifest is current and `kaseya-autotask` stays within 8 skills and
  20,000 characters.
- Documentation facts match `AUTOTASK/` artifacts (endpoint, headers, tracking
  identifier).
- The reference relay overwrites both headers, rejects a single-header
  credential object, refuses a non-Autotask host, strips caller credentials,
  and does not follow redirects.
- The local relay server requires `x-relay-key`, injects both headers, forwards
  `Mcp-Session-Id`, and refuses unauthenticated callers.
- The smoke client completes `initialize` and `tools/list` against the local
  relay with a mock upstream, parsing both JSON and event-stream replies.
- The Autotask zip contains both skill directories and no `.claude-plugin/`.

### 5.2 Local against the real Autotask endpoint (credentials required)

This is the fastest way to prove the credential path before touching Copilot
Studio:

```bash
export AUTOTASK_ZONE=2
export AUTOTASK_USERNAME='...'
export AUTOTASK_SECRET='...'
export RELAY_API_KEY="$(openssl rand -hex 24)"
make relay                     # terminal 1
make smoke                     # terminal 2
```

`make smoke` performs `initialize`, `notifications/initialized`, and
`tools/list` through the relay, then prints the tool names. It never prints
credential values. A green run proves DNS, TLS, zone, API user, secret, header
injection, and MCP session handling.

### 5.3 Copilot Studio tenant (manual checklist)

1. Deploy the relay (APIM policy or the reference server behind HTTPS).
2. In Copilot Studio: **Tools → Add tool → MCP**.
3. URL: the relay URL, for example `https://relay.example.com/autotask/mcp`.
4. Transport: **Streamable HTTP**.
5. Auth: OAuth 2.0 to the relay, or API key with the single header the relay
   expects (`x-relay-key` for the reference server).
6. Confirm the Autotask tool list appears.
7. Upload `dist/kaseya-autotask.zip` as the agent's skill package.
8. Paste `templates/agent-instructions.md` into the agent instructions.
9. Ask a read-only question ("brief me on ticket T2026…") and verify citations
   match real records.
10. Attempt a note write. Confirm the agent pauses for explicit approval, then
    verify the note is recorded under the API user.
11. Confirm web search is off.
12. Review the tenant audit log and relay log. The relay log must contain header
    **names** and outcomes only, never values.

---

## 6. Proposed repository structure

Existing top-level layout: `AUTOTASK/`, `GOVERNANCE/`, `ITGLUE/`, `RMM/`, plus
`README.md`, `FREQUENTLY-ASKED-QUESTIONS.md`, `GENERATING-API-KEYS.md`,
`LICENSE.md`. A top-level folder matches the existing product-folder style.

```text
kaseya/mcp-servers/
├── AUTOTASK/
├── GOVERNANCE/
├── ITGLUE/
├── RMM/
└── COPILOT-STUDIO/                 # implemented on this fork branch
    ├── README.md                   # Autotask quickstart + deferred products
    ├── ARCHITECTURE.md             # Autotask relay contract first
    ├── TROUBLESHOOTING.md
    ├── Makefile                    # test / validate / relay / smoke / package
    ├── requirements.txt
    ├── templates/
    │   ├── agent-instructions.md   # Autotask guardrails
    │   ├── apim-auth-proxy-policy.xml
    │   └── apim-datto-rmm-policy.xml        # deferred reference
    ├── skills/
    │   ├── README.md
    │   ├── manifest.json
    │   ├── autotask/               # 2 skills — active
    │   ├── itglue/                 # 6 skills — deferred
    │   └── drmm/                   # 9 skills — deferred
    ├── tools/
    │   ├── skilllib.py
    │   ├── build_manifest.py
    │   ├── validate_skills.py
    │   ├── relay_demo.py           # reference relay behaviour
    │   ├── autotask_relay_server.py# runnable local relay
    │   ├── autotask_smoke.py       # initialize + tools/list client
    │   └── package_agents.py
    └── tests/
        ├── run_tests.py
        ├── test_skills.py
        ├── test_manifest.py
        ├── test_docs.py
        ├── test_relay.py
        ├── test_autotask_server.py
        ├── test_autotask_smoke.py
        └── test_package.py
```

---

## 7. Deferred products

These are documented so the next phase does not repeat the research. They are
**not** part of this phase's acceptance criteria.

### 7.1 IT Glue — direct OAuth

- Endpoints: `https://mcp.itglue.com/mcp` (NA),
  `https://mcp.eu.itglue.com/mcp` (EU), `https://mcp.au.itglue.com/mcp` (AU).
- Enterprise plan required.
- Copilot Studio OAuth 2.0 must be validated against IT Glue's OAuth 2.1
  authorization server, including redirect URIs and dynamic client registration.
- API-key mode uses `x-api-key` plus `MCP-Protocol-Version`, so it also needs a
  relay if the harness cannot set both headers.
- Six skills are copied into `skills/itglue/` and are ready to package.

### 7.2 Datto RMM — auth relay to the existing remote endpoint

- Endpoint: `https://mcp.<platform>.rmm.datto.com/mcp`.
- Platforms: `concord`, `merlot`, `pinotage`, `syrah`, `vidal`, `zinfandel`,
  `moscato`.
- Headers: `x-drmm-api-key`, `x-drmm-api-secret`.
- The published `.mcpb` is a local relay; the remote endpoint is the server.
  No transport wrapper is needed.
- The endpoint is undocumented in the upstream README. Confirm it with Kaseya
  before publishing a guide.
- Nine skills are copied into `skills/drmm/`. Five exceed 20,000 characters:

| Skill | Body chars |
|---|---|
| `drmm-morning-pulse` | 25,032 |
| `drmm-device-quick-look` | 23,940 |
| `drmm-stale-and-ghost-devices` | 22,201 |
| `drmm-software-finder` | 21,203 |
| `drmm-security-coverage-gaps` | 20,741 |

Do not silently truncate them. Trim deliberately or verify the real limit in the
tenant.

---

## 8. Open questions (Autotask)

1. **Zone provisioning.** Does Kaseya issue a stable zone token per tenant, and
   is `mcpprde`/`mcppres`/`mcpprca01` region-specific? Confirm before shipping a
   zone-lookup helper.
2. **API-key roadmap.** The upstream README states OAuth 2.1 is IT Glue only and
   "not available yet for Autotask." There is no public date. Do not promise
   one.
3. **`add_ticket_note` permission.** Confirm whether Kaseya plans a granular
   Ticket Note permission. Until then, disable the tool for read-only agents.
4. **Directory placement.** There is no `docs/` convention. A top-level
   `COPILOT-STUDIO/` matches existing product folders. Open an issue or
   Discussion before proposing the merge.

---

## 9. Evidence appendix (verified 2026-12-08)

| Claim | Source |
|---|---|
| Copilot Studio supports Streamable transport only; the older event-stream transport was removed after Aug 2025 | [Microsoft Learn — connect to an existing MCP server](https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-add-existing-server-to-agent) |
| Copilot Studio MCP auth: None / API key (single header or query) / OAuth 2.0 | Same Microsoft Learn page |
| Copilot Studio skills accept a file or package; `name`, `description`, Markdown instructions | [Skills overview](https://learn.microsoft.com/en-us/microsoft-copilot-studio/agents-experience/skills-overview), [Create a skill](https://learn.microsoft.com/en-us/microsoft-copilot-studio/agents-experience/skills-create) |
| 8 skills/agent, 20k instruction chars, 50 MB zip, 350 files, depth 3 | [Skills in declarative agents](https://learn.microsoft.com/en-us/plugins/declarative-agent-skills) |
| Autotask endpoint pattern and zones | `GENERATING-API-KEYS.md` |
| Autotask headers are `UserName` + `Secret`; server sends integration code | `AUTOTASK/autotask-auth-0.1.0.ps1` |
| Autotask skills and tool names | `AUTOTASK/autotask-plugin-0.1.0.zip` |
| IT Glue endpoints and Enterprise requirement | `README.md`, `GENERATING-API-KEYS.md` |
| IT Glue API-key headers `x-api-key` + `MCP-Protocol-Version` | `ITGLUE/itglue-auth-0.1.0.ps1` |
| Datto RMM remote endpoint and headers | `RMM/datto-rmm-0.1.0.mcpb` (`manifest.json`, `dist/bundle.cjs`) |
| 17 skill directories and front matter | `AUTOTASK/autotask-plugin-0.1.0.zip`, `ITGLUE/itglue-plugin-0.2.0.zip`, `RMM/Datto-RMM-plugin-0.1.0.zip` |
| Issue #30 closed as completed 2026-11-03 | <https://github.com/kaseya/mcp-servers/issues/30> |
| LICENSE is Apache 2.0; bundles/hosted services proprietary | `LICENSE.md` |
| §4(d) unsupported AI Services; §6A integration developers | `GOVERNANCE/MCP-PRERELEASE-TERMS.md` |
| Community contribution disclaimers | `GOVERNANCE/DISCLAIMERS.md` |
