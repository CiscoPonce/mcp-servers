# Technical Review & Integration Proposal: Microsoft Copilot Studio + Kaseya MCP Servers

**Target repository:** `kaseya/mcp-servers` (working fork: `CiscoPonce/mcp-servers`)
**Target platform:** Microsoft Copilot Studio — new agent experience / Microsoft Copilot harness
**Status:** Community architecture proposal and pre-release integration review
**Last verified:** 2026-12-08 against the fork (`main`, 142 commits) and Microsoft Learn

> **Support status.** Kaseya currently certifies its MCP servers for **Claude Desktop and Claude Code only**. Copilot Studio is not a Kaseya-supported AI Service under the [Kaseya MCP Servers Pre-Release Terms](GOVERNANCE/MCP-PRERELEASE-TERMS.md) §4(d). Everything in this proposal is therefore **community-supported and used at the reader's own risk**. Do not describe it as an official Kaseya integration.

---

## 1. Executive Summary

Kaseya's hosted MCP servers for IT Glue, Autotask PSA, and Datto RMM can be reached from Copilot Studio, but not uniformly. This proposal documents three real integration patterns:

1. **IT Glue — direct OAuth.** Copilot Studio's MCP onboarding supports OAuth 2.0, and IT Glue exposes an OAuth 2.1 authorization flow on regional HTTPS endpoints. This is the cleanest path, subject to redirect-URI and dynamic client registration (DCR) validation in the tenant.
2. **Autotask PSA — auth relay.** Autotask MCP requires two custom credential headers (`UserName` and `Secret`). Copilot Studio's API-key mode supports only **one** header or query parameter, so a lightweight relay (Azure API Management, Azure Functions, or a Custom Connector) must inject the second header.
3. **Datto RMM — auth relay to an existing remote endpoint.** Datto RMM already exposes a remote Streamable HTTP MCP endpoint. The published `.mcpb` is a local relay, not the server. Copilot Studio needs the same kind of auth relay as Autotask (`x-drmm-api-key` and `x-drmm-api-secret`), not a transport wrapper.

The companion `COPILOT-STUDIO/` directory contains the implementation: setup guide, architecture reference, Copilot-compatible skill packages, APIM policy template, troubleshooting guide, and local validation tests.

### Corrections from the first draft

The initial draft contained several claims that do not match the repository or Microsoft documentation. They are corrected here. The quoted first-draft wording is kept only inside this table for traceability; the automated documentation test excludes this marked block.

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
<!-- END CORRECTIONS TABLE -->

---

## 2. Platform Compatibility Matrix

| Kaseya product | Hosted MCP endpoint | Transport | Auth | Copilot Studio fit | Actual blocker |
|---|---|---|---|---|---|
| **IT Glue** (Enterprise) | `https://mcp.itglue.com/mcp` (NA)<br>`https://mcp.eu.itglue.com/mcp` (EU)<br>`https://mcp.au.itglue.com/mcp` (AU) | Remote Streamable HTTP | OAuth 2.1 preferred; API key (`x-api-key`) alternative | **High** | Validate OAuth 2.0 client registration / redirect URIs in the tenant. |
| **Autotask PSA** | `https://mcpX.autotask.net/mcp` where `X` is the zone (e.g. `mcp2`, `mcp14`; also `mcpprde`, `mcppres`, `mcpprca01`) | Remote Streamable HTTP | API user + two headers: `UserName`, `Secret` | **Partial** | Two custom headers; Copilot Studio API-key mode supports one. Needs relay. |
| **Datto RMM** | `https://mcp.<platform>.rmm.datto.com/mcp` (CONCORD, MERLOT, PINOTAGE, SYRAH, VIDAL, ZINFANDEL, MOSCATO) | Remote Streamable HTTP (fronted by local `.mcpb` relay upstream) | Two headers: `x-drmm-api-key`, `x-drmm-api-secret` | **Partial** | Two custom headers; endpoint is undocumented in the repo. Needs relay and confirmation. |

> The Datto RMM endpoint is recoverable from `RMM/datto-rmm-0.1.0.mcpb` (`dist/bundle.cjs`) but is not documented in the README. Treat it as an implementation detail and confirm with Kaseya before publishing a guide that depends on it.

---

## 3. Architecture and Authentication

### 3.1 IT Glue — direct OAuth 2.0/2.1

```text
[Copilot Studio agent]
        │  1. MCP handshake over Streamable HTTP + OAuth 2.0 token
        ▼
[IT Glue MCP server]  https://mcp.eu.itglue.com/mcp
        │  2. Scoped API execution in the signed-in user's context
        ▼
[IT Glue Enterprise tenant]
```

- IT Glue requires an **Enterprise** plan for the MCP server and OAuth sign-in.
- Upstream prefers OAuth (no admin API key) because it inherits the user's role and organization restrictions. An API key is still available but grants broader access.
- Copilot Studio documents **OAuth 2.0** (not 2.1) with authorization-code flow and DCR support. The integration must confirm that IT Glue's OAuth 2.1 authorization server accepts Copilot Studio's callback URL and client registration method. Do not assume the Claude handshake transfers unchanged.

### 3.2 Autotask PSA — auth relay

```text
[Copilot Studio agent]
        │  HTTPS + Entra ID (OAuth 2.0)
        ▼
[Auth relay: Azure APIM / Functions / Custom Connector]
        │  - validates Entra ID JWT (technician identity)
        │  - reads Autotask API user + secret from Key Vault
        │  - injects UserName + Secret headers
        ▼
[Autotask MCP server]  https://mcp<zone>.autotask.net/mcp
```

**Why a relay is required.** `AUTOTASK/autotask-auth-0.1.0.ps1` emits exactly two headers:

```json
{ "UserName": "<api user>", "Secret": "<api secret>" }
```

The Integration Vendor `Autotask - MCP` is an **API Tracking Identifier** configured on the API user; the hosted server sends the integration code, not the client. Copilot Studio's API-key option can set one header name/value pair, so it cannot supply both `UserName` and `Secret`.

**Least privilege.** Create a dedicated API-only user with the `Autotask - MCP` tracking identifier and the narrowest security level available. The upstream README links to Autotask's custom security-level guidance.

### 3.3 Datto RMM — relay to the existing remote endpoint

```text
[Copilot Studio agent]
        │  HTTPS + Entra ID (OAuth 2.0)
        ▼
[Auth relay: APIM / Functions / Custom Connector]
        │  - injects x-drmm-api-key + x-drmm-api-secret
        ▼
[Datto RMM remote MCP]  https://mcp.<platform>.rmm.datto.com/mcp
```

The `.mcpb` manifest describes itself as connecting "Claude Desktop to your **remote** Datto RMM MCP Server," and the bundle constructs `https://mcp.${platform}.rmm.datto.com/mcp`. The local package is a relay; it is not the MCP server. No transport wrapper is needed for Copilot Studio — only header injection.

---

## 4. Skills and Asset Migration

### 4.1 What upstream actually ships

The plugin `.zip` archives contain **skill directories**, not flat Markdown files:

```text
skills/
└── <skill-name>/
    ├── SKILL.md
    ├── references/        # optional supporting guidance
    └── assets/            # optional templates (e.g. report-template.html)
```

There are **17 skills**:

| Product | Count | Skills |
|---|---|---|
| Autotask | 2 | `autotask-briefing`, `autotask-guarded-changes` |
| IT Glue | 6 | `itglue-organization-overview`, `itglue-hygiene-check`, `itglue-environment-review`, `itglue-ticket-documentation-finder`, `itglue-update-docs-from-ticket`, `itglue-create-docs-from-ticket` |
| Datto RMM | 9 | `drmm-morning-pulse`, `drmm-device-quick-look`, `drmm-patch-posture`, `drmm-stale-and-ghost-devices`, `drmm-security-coverage-gaps`, `drmm-device-timeline`, `drmm-alert-noise-review`, `drmm-software-finder`, `drmm-os-lifecycle` |

`SKILL.md` front matter contains `name` and `description`; DRMM skills also add `metadata` and `compatibility`. The instructions are the Markdown body.

### 4.2 Copilot Studio skill format

Copilot Studio's new Microsoft Copilot harness accepts an existing **skill file or package** and invokes it when the user's request matches its purpose. The documented declarative-agent constraints are a useful ceiling (verify against your harness):

- **8 skills per agent**
- **20,000 characters** of instructions per skill
- **25 MB per file**, **50 MB per zip**, **350 files per package**, max directory depth 3

**Size warning.** Five Datto RMM skill bodies exceed 20,000 characters:

| Skill | Body chars |
|---|---|
| `drmm-morning-pulse` | 25,032 |
| `drmm-device-quick-look` | 23,940 |
| `drmm-stale-and-ghost-devices` | 22,201 |
| `drmm-software-finder` | 21,203 |
| `drmm-security-coverage-gaps` | 20,741 |

Do not silently flatten or truncate them. Either curate a smaller per-agent subset or trim the body while keeping the `references/` files, and record the change.

### 4.3 Packaging rules

1. Copy the whole skill directory; never drop `references/` or `assets/`.
2. Remove `.claude-plugin/plugin.json` from the Copilot package (Claude-specific metadata).
3. Keep directory depth ≤ 3.
4. Provide a per-agent manifest (≤ 8 skills) rather than converting all 17 into one agent.
5. Skills are currently **per-agent** in Copilot Studio; a repository is a source of packages, not a shared cross-agent catalog.

### 4.4 Asset handling

`.mcpb` bundles are for Claude Desktop and are not consumed by Copilot Studio. Do not simply ignore them: their manifests and bundles are the best source of endpoint and header details for building the relay.

---

## 5. Security, Governance, and Operational Guardrails

- **Human-in-the-loop.** Configure every mutating tool (ticket notes, deletes, configuration changes, RMM component jobs, alert resolution) to require explicit technician confirmation. Kaseya cannot verify that a person approved an action; approval behavior is a property of the AI Service.
- **Least privilege.** Use a dedicated API-only Autotask user with the `Autotask - MCP` tracking identifier and a custom security level. Use the narrowest RMM and IT Glue credentials available. Leave IT Glue Password Access off unless required.
- **Ticket-note nuance (Issue #30).** Autotask has no granular "Add" permission for Ticket Notes, so a read-only security level can still permit note creation. Read-only deployments must disable `add-ticket-note` at the Copilot Studio tool-permission layer. Note that [`kaseya/mcp-servers#30`](https://github.com/kaseya/mcp-servers/issues/30) was **closed as completed on 2026-11-03**; its headline visibility bug is fixed, but the no-Add-permission observation remains relevant.
- **Grounding.** Turn off web search ("Search all websites") for agents that handle client documentation, so public results cannot be blended into private MSP data.
- **Licensing.** `LICENSE.md` is Apache 2.0 for documentation and skills. The `.mcpb` bundles, scripts, and hosted servers are proprietary to Kaseya and governed by the Pre-Release Terms.
- **AI Service support.** Pre-Release Terms §4(d): Kaseya supports only the AI Services named in its documentation. Copilot Studio is not named; label this integration community-supported.
- **Multi-customer use.** Pre-Release Terms §6A: a **Private Integration** for one customer is permitted; making it available to more than one customer or including it in a product requires an **Integration Alliance Agreement** (Kaseya TAP or Autotask Integration Hub).
- **Community boilerplate.** Contributions are covered by `GOVERNANCE/DISCLAIMERS.md`. Use its "AS IS" language and do not present the integration as a Kaseya product.

---

## 6. Proposed Repository Structure

Existing top-level layout: `AUTOTASK/`, `GOVERNANCE/`, `ITGLUE/`, `RMM/`, plus `README.md`, `FREQUENTLY-ASKED-QUESTIONS.md`, `GENERATING-API-KEYS.md`, `LICENSE.md`. A client guide has no existing `docs/` convention; a top-level folder matches the product-folder style.

```text
kaseya/mcp-servers/
├── AUTOTASK/
├── GOVERNANCE/
├── ITGLUE/
├── RMM/
└── COPILOT-STUDIO/                 # proposed; implemented on this fork branch
    ├── README.md                   # setup + community/unsupported banner
    ├── ARCHITECTURE.md             # per-product auth and relay design
    ├── TROUBLESHOOTING.md
    ├── Makefile                    # test / validate / package
    ├── templates/
    │   ├── agent-instructions.md
    │   ├── apim-auth-proxy-policy.xml
    │   └── apim-datto-rmm-policy.xml
    ├── skills/
    │   ├── README.md               # packaging rules + curation
    │   ├── manifest.json           # generated ≤8 skills per agent
    │   ├── autotask/…
    │   ├── itglue/…
    │   └── drmm/…
    ├── tools/
    │   ├── skilllib.py
    │   ├── build_manifest.py
    │   ├── validate_skills.py
    │   ├── relay_demo.py
    │   └── package_agents.py
    └── tests/
        ├── run_tests.py
        ├── test_skills.py
        ├── test_manifest.py
        ├── test_docs.py
        ├── test_relay.py
        └── test_package.py
```

---

## 7. Test Strategy

### 7.1 Local (runs without a tenant)

- Skill schema: every `SKILL.md` parses, has `name` and `description`, and its directory retains `references/` and `assets/`.
- Size budget: report skills over 20,000 characters and confirm the curated manifest stays within 8 per agent.
- Doc consistency: no claim that the older event-stream transport is supported, that Copilot Studio lacks API-key auth, that `.mcpb` is Anthropic-proprietary, or that Kaseya committed to a Copilot Studio date.
- Fact contract: documented endpoints and header names match the actual `AUTOTASK/`, `ITGLUE/`, and `RMM/` artifacts.
- Relay behavior: a mock server that requires both headers rejects a single-header request and accepts the relayed two-header request.

Run:

```bash
python3 COPILOT-STUDIO/tests/run_tests.py
```

### 7.2 Tenant (manual checklist)

1. Add the IT Glue MCP server with OAuth; confirm the callback and consent flow.
2. Add the Autotask and Datto RMM relays; confirm both headers arrive and tools list.
3. Upload one skill package per product; confirm the orchestrator invokes it.
4. Attempt a write with confirmation required; confirm the agent pauses.
5. Confirm web search is off and audit logs show the API user, not the technician.

---

## 8. Answers to the Open Questions

1. **Directory placement.** There is no `docs/` tree or `CONTRIBUTING.md`. A top-level `COPILOT-STUDIO/` matches the existing product-folder convention. Open an issue or Discussion first; `GOVERNANCE.md` defines contributors but no guide-placement rule.
2. **Auth roadmap.** No public plan. The README states OAuth 2.1 is **IT Glue only** and "not available yet for Autotask or Datto RMM." There is no Copilot Studio or OAuth date to cite. Ask in Discord or a GitHub issue.
3. **Disclaimer boilerplate.** Use `GOVERNANCE/DISCLAIMERS.md` ("AS IS", no warranty, contributor IP/security disclaimers), plus Pre-Release Terms §4(d) (unsupported AI Service) and §6A (integration developer). Add a visible "community-supported, not Kaseya-supported" banner.

---

## 9. Evidence Appendix (verified 2026-12-08)

| Claim | Source |
|---|---|
| Copilot Studio supports Streamable transport only; SSE removed after Aug 2025 | [Microsoft Learn — connect to an existing MCP server](https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-add-existing-server-to-agent) |
| Copilot Studio MCP auth: None / API key (header or query) / OAuth 2.0 | Same Microsoft Learn page |
| Copilot Studio skills accept a file or package; `name`, `description`, Markdown instructions | [Skills overview](https://learn.microsoft.com/en-us/microsoft-copilot-studio/agents-experience/skills-overview), [Create a skill](https://learn.microsoft.com/en-us/microsoft-copilot-studio/agents-experience/skills-create) |
| 8 skills/agent, 20k instruction chars, 50 MB zip, 350 files, depth 3 | [Skills in declarative agents](https://learn.microsoft.com/en-us/plugins/declarative-agent-skills) |
| IT Glue endpoints and Enterprise requirement | `README.md`, `GENERATING-API-KEYS.md` |
| Autotask endpoint pattern and zones | `GENERATING-API-KEYS.md` |
| Autotask headers are `UserName` + `Secret`; server sends integration code | `AUTOTASK/autotask-auth-0.1.0.ps1` |
| Datto RMM remote endpoint and headers | `RMM/datto-rmm-0.1.0.mcpb` (`manifest.json`, `dist/bundle.cjs`) |
| IT Glue API-key headers `x-api-key` + `MCP-Protocol-Version` | `ITGLUE/itglue-auth-0.1.0.ps1` |
| 17 skill directories and front matter | `AUTOTASK/autotask-plugin-0.1.0.zip`, `ITGLUE/itglue-plugin-0.2.0.zip`, `RMM/Datto-RMM-plugin-0.1.0.zip` |
| Issue #30 closed as completed 2026-11-03 | <https://github.com/kaseya/mcp-servers/issues/30> |
| LICENSE is Apache 2.0; bundles/hosted services proprietary | `LICENSE.md` |
| §4(d) unsupported AI Services; §6A integration developers | `GOVERNANCE/MCP-PRERELEASE-TERMS.md` |
| Community contribution disclaimers | `GOVERNANCE/DISCLAIMERS.md` |
