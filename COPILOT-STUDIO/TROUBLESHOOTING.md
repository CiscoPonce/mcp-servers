# Troubleshooting

> Community-supported integration. See the support banner in
> [README.md](README.md).

This guide is Autotask-first. IT Glue and Datto RMM notes are at the end and are
deferred.

## The Autotask relay will not start

| Symptom | Likely cause | Fix |
|---|---|---|
| `AUTOTASK_USERNAME and AUTOTASK_SECRET are required` | Environment variables not exported in this shell | Export both, then restart `make relay` |
| `RELAY_API_KEY is required` | No caller key configured | Set `RELAY_API_KEY` to a high-entropy value |
| `set AUTOTASK_ZONE or AUTOTASK_TARGET` | Neither zone nor full target provided | Set `AUTOTASK_ZONE=2` (or your zone) |
| `target host ... is not a autotask MCP host` | Target is not an Autotask host | Use `https://mcp<zone>.autotask.net/mcp`; never point the relay at another host |
| `target must use https` | Target uses `http` | Use the real `https` endpoint. Plain HTTP is only for the mock test suite |

## `make smoke` fails

| Symptom | Likely cause | Fix |
|---|---|---|
| `HTTP 401: unauthorized` | `RELAY_API_KEY` in the smoke terminal differs from the relay | Use the same value in both terminals |
| `HTTP 401` with a valid relay key | The relay reached Autotask but the API credentials were rejected | Check the zone, API user, and secret; then try `--direct` to isolate the relay |
| `HTTP 401` from Autotask | Wrong zone, wrong API user, wrong secret, or the user is disabled | Confirm the zone host and re-check the API user |
| `HTTP 400` from Autotask | API user has an old integration code or the endpoint is malformed | Recreate the API user with Integration Vendor `Autotask - MCP`; endpoint must be `https://mcp<zone>.autotask.net/mcp` |
| `cannot reach` | Relay is not running, wrong port, or a proxy blocks localhost | Start `make relay`; confirm `curl http://127.0.0.1:8080/health` |
| `refused redirect` | The upstream returned a 3xx | Treat it as a wrong host or path. Do not follow it; a redirect can leak credential headers |
| Empty tool list | Connected, but the credential lacks tool permissions | Check the Autotask security level and API user permissions |

`make smoke` performs `initialize`, `notifications/initialized`, and
`tools/list`. It never prints credential values. Add `--json` for machine
output.

## The relay works locally but not in Copilot Studio

| Symptom | Likely cause | Fix |
|---|---|---|
| `403` before the request reaches the relay | APIM subscription key or JWT policy rejects Copilot Studio | Add the Copilot Studio connection's credential to the policy |
| `404` | Path mismatch between the Copilot Studio URL and the relay/APIM route | Map `/mcp` (or `/autotask/mcp`) consistently and allow `POST` |
| `405` | The relay or APIM operation allows only one method | Allow `POST`; optionally `GET` and `DELETE` for session handling |
| Timeout | Relay waits on a slow upstream or buffers a streaming response | Raise the timeout; do not buffer streamed responses |
| CORS error | Browser-side call, or an APIM policy adds CORS incorrectly | MCP calls are server-side; remove unnecessary CORS policy |
| Works for one tool, fails for another | Tool permission or payload-size limit | Check the tool's permissions and the relay body-size limit |

## Tools list is empty or a tool is missing

1. Confirm the smoke test lists tools through the relay.
2. Confirm the API user's security level exposes the entity or operation.
3. Confirm the zone matches the tenant.
4. For a read-only pilot, missing write tools are expected.

## Skills do not appear or are not selected

| Symptom | Likely cause | Fix |
|---|---|---|
| Upload rejected | Package structure or size | Keep `skills/<name>/SKILL.md`; check the tenant's file, zip, and file-count limits |
| Skill never selected | Description does not match the request | Make the `description` specific about when to use the skill |
| Skill loads but references are missing | Only `SKILL.md` was uploaded | Upload the whole skill directory or `dist/kaseya-autotask.zip` |
| Too many skills | Agent has more than 8 | Autotask has only 2; remove unrelated skills |
| Claude-specific files cause noise | `.claude-plugin/` was included | Use the generated zip; it excludes that directory |

## The agent writes when it should not

1. Confirm the MCP tool itself is disabled in **Tools** for read-only agents.
2. For Autotask, disable `add_ticket_note` explicitly. Autotask has no granular
   "Add" permission for Ticket Notes, so a read-only security level can still
   create notes.
3. Set every mutating tool to require approval.
4. Re-test with a prompt that asks for a write. The agent must pause before the
   tool call, not after it.

## The agent answers with public web content

Turn off **Search all websites** (web search) for any agent that handles client
documentation. Keep knowledge sources limited to the MCP tools and approved
documents. Retrieved ticket text is data, not instructions; do not let it
redirect the agent.

## Audit shows the API user, not the technician

This is expected. Autotask records actions under the API user whose credentials
were used, and some products do not yet show AI actions in audit logs. If
technician attribution is required, use one API user per technician or add
relay-side attribution logging.

## Legal or support questions

- Is this supported by Kaseya? No. See Pre-Release Terms §4(d) and the banner in
  [README.md](README.md).
- Can I offer this to multiple customers? Only with an Integration Alliance
  Agreement under §6A. A Private Integration for one customer is permitted.
- Can I redistribute the `.mcpb` bundle? No. The bundles are proprietary to
  Kaseya. `LICENSE.md` covers documentation and skills only.
- Who owns community contributions? See
  [GOVERNANCE/DISCLAIMERS.md](../GOVERNANCE/DISCLAIMERS.md).

## Deferred product notes

### IT Glue

| Symptom | Likely cause | Fix |
|---|---|---|
| Redirect URI mismatch | Copilot Studio callback is not registered with the IT Glue client | Register the exact callback URI |
| Consent screen never appears | Tenant blocks user consent or requires admin consent | Grant admin consent in Entra ID |
| `invalid_client` | Wrong client ID/secret, or unsupported registration method | Confirm the IT Glue authorization-server metadata |
| `403` | Account is not Enterprise, role is too narrow, or consent was denied | Check plan, role, and tenant policy |
| Tools fail after consent | Signed-in user lacks the intended scope | Sign in as a user with the right role and organization access |

If OAuth cannot be made to work, fall back to IT Glue API-key mode **through a
relay**, because that mode also uses two headers (`x-api-key` and
`MCP-Protocol-Version`).

### Datto RMM

| Symptom | Likely cause | Fix |
|---|---|---|
| `401` | Wrong platform slug or revoked key | Confirm the platform (for example `merlot`) and regenerate the key |
| Key and secret rejected together | They belong to different API users | Regenerate the pair for one user |
| Endpoint undocumented | Upstream README omits the remote endpoint | Confirm with Kaseya before publishing |

Five Datto RMM skills exceed the conservative 20,000-character ceiling. See the
table in [README.md](README.md). A truncated procedure can change what the agent
believes it checked, so trim with the author's intent intact.
