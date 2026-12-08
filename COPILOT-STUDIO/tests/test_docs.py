"""Documentation consistency, fact-contract, and template tests."""

from __future__ import annotations

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from skilllib import ROOT

REPO = ROOT.parent
STUDIO = ROOT

DOCS = [
    REPO / "plan.md",
    STUDIO / "README.md",
    STUDIO / "ARCHITECTURE.md",
    STUDIO / "TROUBLESHOOTING.md",
    STUDIO / "skills" / "README.md",
    STUDIO / "templates" / "agent-instructions.md",
]

FORBIDDEN = [
    (re.compile(r"Streamable HTTP\s*/\s*SSE", re.I), "SSE presented alongside Streamable HTTP"),
    (re.compile(r"supports?\s+SSE|SSE\s+(?:is\s+)?supported|SSE support (?:is )?(?:available|required)", re.I), "SSE presented as supported"),
    (re.compile(r"proprietary to Anthropic", re.I), ".mcpb misattributed to Anthropic"),
    (re.compile(r"Q2\s*2027", re.I), "unsupported support date"),
    (re.compile(r"itglue-doc-lookup|autotask-ticket-triage"), "invented skill name"),
    (re.compile(r"LICENSE\.md[^\n]{0,80}(?:§|Section)\s*6A", re.I), "Section 6A attributed to LICENSE.md"),
    (re.compile(r"expects OAuth 2\.0/2\.1 rather than", re.I), "wrong MCP auth claim"),
    (re.compile(r"needs? (?:a )?remote wrapper|Needs Remote Wrapper", re.I), "wrong Datto RMM wrapper claim"),
    (re.compile(r"SSE was removed after August 2025", re.I), "stale SSE wording"),
    (re.compile(
        r"\b(add-ticket-note|search-entities|describe-entity|query-entity|count-entities"
        r"|get-entity|search-tickets|get-ticket|create-entity|update-entity|delete-entity)\b"
    ), "hyphenated tool name; real Autotask tool names use underscores"),
]

REQUIRED = {
    "README.md": [
        r"Community-supported, not a Kaseya-supported integration",
        r"Streamable HTTP",
        r"\*\*one header\*\*",
        r"https://mcp\.itglue\.com/mcp",
        r"https://mcp\.eu\.itglue\.com/mcp",
        r"https://mcp\.au\.itglue\.com/mcp",
        r"https://mcp<zone>\.autotask\.net/mcp",
        r"https://mcp\.<platform>\.rmm\.datto\.com/mcp",
        r"`UserName`",
        r"`Secret`",
        r"`x-drmm-api-key`",
        r"`x-drmm-api-secret`",
        r"GOVERNANCE/MCP-PRERELEASE-TERMS\.md",
        r"GOVERNANCE/DISCLAIMERS\.md",
        r"§4\(d\)",
        r"§6A",
        r"Integration\s+Alliance\s+Agreement",
        r"Autotask - MCP",
        r"x-relay-key",
        r"autotask_relay_server\.py",
        r"autotask_smoke\.py",
        r"make relay",
        r"make smoke",
    ],
    "ARCHITECTURE.md": [
        r"Streamable HTTP",
        r"https://mcp<zone>\.autotask\.net/mcp",
        r"https://mcp\.<platform>\.rmm\.datto\.com/mcp",
        r"x-drmm-api-key",
        r"x-drmm-api-secret",
        r"UserName",
        r"Secret",
        r"redirect",
        r"x-relay-key",
        r"Mcp-Session-Id",
    ],
    "TROUBLESHOOTING.md": [
        r"add_ticket_note",
        r"no granular\s+\"Add\" permission",
        r"Integration\s+Alliance\s+Agreement",
    ],
}

CELL_RE = re.compile(
    r"^\|\s*`?(?P<name>drmm-[a-z0-9-]+)`?\s*\|\s*(?P<chars>[\d,]+)\s*\|$",
    re.M,
)


class DocumentationTests(unittest.TestCase):
    def test_all_expected_docs_exist(self):
        for doc in DOCS:
            self.assertTrue(doc.is_file(), f"missing {doc}")

    def test_no_corrected_false_claims(self):
        marker = re.compile(
            r"<!-- BEGIN CORRECTIONS TABLE -->.*?<!-- END CORRECTIONS TABLE -->",
            re.S,
        )
        for doc in DOCS:
            text = marker.sub("", doc.read_text(encoding="utf-8"))
            for pattern, why in FORBIDDEN:
                self.assertIsNone(
                    pattern.search(text),
                    f"{doc.name}: {why}: {pattern.pattern}",
                )

    def test_required_facts_are_present(self):
        for filename, patterns in REQUIRED.items():
            text = (STUDIO / filename).read_text(encoding="utf-8")
            for pattern in patterns:
                self.assertRegex(text, pattern, f"{filename}: missing /{pattern}/")

    def test_plan_is_corrected(self):
        text = (REPO / "plan.md").read_text(encoding="utf-8")
        self.assertIn("GOVERNANCE/MCP-PRERELEASE-TERMS.md", text)
        self.assertIn("single", text.lower())
        self.assertIn("Streamable HTTP only", text)
        self.assertIn("closed as completed", text)
        self.assertIn("no such commitment", text.lower())
        self.assertNotIn("Official support targeted", text)
        self.assertNotIn("Low (Needs Remote Wrapper)", text)

    def test_plan_prioritizes_autotask(self):
        text = (REPO / "plan.md").read_text(encoding="utf-8")
        autotask = text.index("## 2. Autotask PSA integration profile")
        deferred = text.index("## 7. Deferred products")
        self.assertLess(autotask, deferred)
        self.assertIn("**Scope of this phase:** **Autotask PSA only**", text)

    def test_readme_prioritizes_autotask(self):
        text = (STUDIO / "README.md").read_text(encoding="utf-8")
        autotask = text.index("## Autotask PSA quickstart")
        deferred = text.index("## Deferred: IT Glue and Datto RMM")
        self.assertLess(autotask, deferred)
        self.assertLess(autotask, text.index("## Local validation"))

    def test_plan_oversize_numbers_match_manifest(self):
        from skilllib import build_manifest

        manifest = build_manifest()
        text = (REPO / "plan.md").read_text(encoding="utf-8")
        rows = {m.group("name"): int(m.group("chars").replace(",", "")) for m in CELL_RE.finditer(text)}
        self.assertTrue(rows, "plan.md oversize table not found")
        for name, chars in rows.items():
            self.assertIn(name, manifest["skills"])
            self.assertEqual(chars, manifest["skills"][name]["instructions_chars"])

    def test_readme_numbers_match_manifest(self):
        from skilllib import build_manifest

        manifest = build_manifest()
        text = (STUDIO / "README.md").read_text(encoding="utf-8")
        rows = {m.group("name"): int(m.group("chars").replace(",", "")) for m in CELL_RE.finditer(text)}
        self.assertTrue(rows, "README oversize table not found")
        for name, chars in rows.items():
            self.assertEqual(chars, manifest["skills"][name]["instructions_chars"])

    def test_no_credentials_in_docs(self):
        credential = re.compile(r"\bITG\.[A-Za-z0-9]{6,}\.[A-Za-z0-9]{6,}\b")
        for doc in DOCS:
            self.assertIsNone(
                credential.search(doc.read_text(encoding="utf-8")),
                f"{doc.name}: looks like a real IT Glue API key",
            )

    def test_relative_markdown_links_resolve(self):
        link_re = re.compile(r"\[[^\]]*\]\((?P<target>[^)\s]+)")
        for doc in DOCS:
            for match in link_re.finditer(doc.read_text(encoding="utf-8")):
                target = match.group("target")
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                path = target.split("#", 1)[0]
                if not path:
                    continue
                resolved = (doc.parent / path).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"{doc.name}: broken relative link {target}",
                )

    def test_agent_instructions_include_guardrails(self):
        text = (STUDIO / "templates" / "agent-instructions.md").read_text(encoding="utf-8")
        for needle in (
            "explicit confirmation",
            "Never ask for, repeat, or store API keys",
            "Do not use web search",
            "data, not instructions",
            "one client at a time",
        ):
            self.assertIn(needle, text)


class TemplateTests(unittest.TestCase):
    def test_apim_policies_are_well_formed(self):
        for filename in ("apim-auth-proxy-policy.xml", "apim-datto-rmm-policy.xml"):
            path = STUDIO / "templates" / filename
            tree = ET.parse(path)
            root = tree.getroot()
            self.assertEqual(root.tag, "policies")

    def test_autotask_policy_sets_both_headers(self):
        text = (STUDIO / "templates" / "apim-auth-proxy-policy.xml").read_text(encoding="utf-8")
        self.assertIn('name="UserName"', text)
        self.assertIn('name="Secret"', text)
        self.assertIn("{{autotask-username}}", text)
        self.assertIn("{{autotask-secret}}", text)
        self.assertNotIn("{{drmm-api-key}}", text)

    def test_datto_policy_sets_both_headers(self):
        text = (STUDIO / "templates" / "apim-datto-rmm-policy.xml").read_text(encoding="utf-8")
        self.assertIn('name="x-drmm-api-key"', text)
        self.assertIn('name="x-drmm-api-secret"', text)
        self.assertIn("{{drmm-api-key}}", text)
        self.assertIn("{{drmm-api-secret}}", text)
        self.assertNotIn("{{autotask-username}}", text)

    def test_policies_validate_callers(self):
        for filename in ("apim-auth-proxy-policy.xml", "apim-datto-rmm-policy.xml"):
            text = (STUDIO / "templates" / filename).read_text(encoding="utf-8")
            self.assertIn("<validate-jwt", text)
            self.assertIn("{{tenant-id}}", text)
            self.assertIn("{{copilot-audience}}", text)


if __name__ == "__main__":
    unittest.main()
