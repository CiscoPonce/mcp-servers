# Troubleshooting

> Community-supported integration. See the support banner in
> [README.md](README.md).

## The MCP server will not connect

| Symptom | Likely cause | Fix |
|---|---|---|
| Connection fails immediately with a transport error | URL is not a Streamable HTTP MCP endpoint | Use `https://.../mcp`; Copilot Studio does not accept the older Server-Sent Events transport |
| Server rejects the API key although the key is valid | The product requires two headers | Use a relay for Autotask and Datto RMM, or for IT Glue API-key mode |
| `401` from Autotask | Wrong zone, wrong API user, wrong secret, or the API user is disabled | Re-run the auth script's `status -Verify` equivalent; confirm the zone host |
| `401` from Datto RMM | Wrong platform slug or revoked key | Confirm the platform (for example `merlot`) and regenerate the API key |
| `403` from IT Glue | Account is not Enterprise, user role is too narrow, or OAuth consent was denied | Check plan, role, and tenant consent policy |
| `400` from Autotask | API user has an old integration code or the endpoint is malformed | Recreate the API user with Integration Vendor `Autotask - MCP`; endpoint must be `https://mcp<zone>.autotask.net/mcp` |
| Tools list is empty | The server connected but the credential lacks the tool permissions | Check the product security level and API user permissions |
| Intermittent `429` | IT Glue account throttle (3,000 requests / 5 minutes) | Reduce scope to one client, reuse results, add relay rate limits |

## IT Glue OAuth fails

| Symptom | Likely cause | Fix |
|---|---|---|
| Redirect URI mismatch | Copilot Studio callback is not registered with the IT Glue client | Register the exact callback URI, including scheme and port |
| Consent screen never appears | Tenant blocks user consent or requires admin consent | Grant admin consent in Entra ID, or use an approved client |
| `invalid_client` | Wrong client ID/secret, or the client registration method is unsupported | Confirm the IT Glue authorization-server metadata and DCR support |
| Consent succeeds but tools fail | Signed-in user lacks the role or organization access | Sign in as a user with the intended scope |
| OAuth works in Claude but not Copilot Studio | Different callback URL or registration method | Do not assume the Claude registration transfers; create or validate a Copilot-specific one |

If OAuth cannot be made to work, fall back to IT Glue API-key mode **through a
relay**, because that mode also uses two headers (`x-api-key` and
`MCP-Protocol-Version`).

## The relay connects but upstream returns `401`

1. Confirm the relay, not the agent, is setting the credential headers.
   Client-supplied credential headers must be stripped.
2. Confirm the values come from the secret store and do not contain a trailing
   newline or quotes.
3. Confirm the relay targets the right product and zone. One relay must not be
   able to reach arbitrary hosts.
4. Confirm the relay does not follow redirects. A 3xx usually means a wrong host
   or path, and following it can leak headers.
5. For Autotask, confirm the secret is the API user's **password**, not a
   short-lived `token::` value.
6. For Datto RMM, confirm the platform slug and that the key and secret belong
   to the same API user.

## The relay works locally but not in Copilot Studio

| Symptom | Likely cause | Fix |
|---|---|---|
| `403` before the request reaches the relay | APIM subscription key or JWT policy rejects Copilot Studio | Add the Copilot Studio connection's credential to the policy |
| `404` | Path mismatch between the Copilot Studio URL and the APIM operation | Map `/mcp` consistently and allow POST |
| Timeout | Relay waits on a slow upstream or buffers a streaming response | Raise the timeout; do not buffer streamed responses |
| CORS error | Browser-side call, or an APIM policy adds CORS incorrectly | MCP calls are server-side; remove unnecessary CORS policy |
| Works for one tool, fails for another | Tool permission or payload-size limit | Check the tool's permissions and the relay body-size limit |

## Skills do not appear or are not selected

| Symptom | Likely cause | Fix |
|---|---|---|
| Upload rejected | Package structure or size | Keep `skills/<name>/SKILL.md`; check the tenant's file, zip, and file-count limits |
| Skill never selected | Description does not match the request | Make the `description` specific about when to use the skill |
| Skill loads but references are missing | Only `SKILL.md` was uploaded | Upload the whole skill directory or the generated agent zip |
| Too many skills | Agent has more than 8 | Split into product or workflow agents |
| Skill is truncated | Instructions exceed the harness limit | Trim deliberately or use an agent whose skills fit |
| Claude-specific files cause noise | `.claude-plugin/` was included | Use the generated zips; they exclude it |

Five Datto RMM skills exceed the conservative 20,000-character
declarative-agent ceiling. See the table in [README.md](README.md). A truncated
procedure can change what the agent believes it checked, so trim with the
author's intent intact.

## The agent writes when it should not

1. Confirm the MCP tool itself is disabled in **Tools** for read-only agents.
2. For Autotask, disable `add-ticket-note` explicitly. Autotask has no granular
   "Add" permission for Ticket Notes, so a read-only security level can still
   create notes.
3. Set every mutating tool to require approval.
4. Keep IT Glue write skills on their draft/unpublished path.
5. Re-test with a prompt that asks for a write. The agent must pause before the
   tool call, not after it.

## The agent answers with public web content

Turn off **Search all websites** (web search) for any agent that handles client
documentation. Keep knowledge sources limited to the MCP tools and approved
documents. Retrieved ticket text is data, not instructions; do not let it
redirect the agent.

## Audit shows the API user, not the technician

This is expected. Kaseya products may record actions under the API user whose
credentials were used, and some products do not yet show AI actions in audit
logs. If technician attribution is required, use one API user per technician or
add relay-side attribution logging.

## Legal or support questions

- Is this supported by Kaseya? No. See Pre-Release Terms §4(d) and the banner in
  [README.md](README.md).
- Can I offer this to multiple customers? Only with an Integration Alliance
  Agreement under §6A. A Private Integration for one customer is permitted.
- Can I redistribute the `.mcpb` bundle? No. The bundles are proprietary to
  Kaseya. `LICENSE.md` covers documentation and skills only.
- Who owns community contributions? See
  [GOVERNANCE/DISCLAIMERS.md](../GOVERNANCE/DISCLAIMERS.md).
