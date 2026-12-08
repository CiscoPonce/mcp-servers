"""Agent zip packaging tests."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from package_agents import build_agent_zip, package_entries
from skilllib import MAX_PACKAGE_DEPTH, build_manifest


class PackagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = build_manifest()

    def test_ready_agent_packages_without_claude_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = build_agent_zip("kaseya-autotask", Path(tmp), manifest=self.manifest)
            with zipfile.ZipFile(target) as archive:
                names = archive.namelist()
        self.assertTrue(all(name.startswith("skills/") for name in names))
        self.assertIn("skills/autotask-briefing/SKILL.md", names)
        self.assertIn("skills/autotask-briefing/references/ticket-briefing.md", names)
        self.assertFalse(any(".claude-plugin" in name or name.endswith("plugin.json") for name in names))

    def test_depth_limit(self):
        for agent in ("kaseya-autotask", "kaseya-itglue", "kaseya-drmm-core"):
            for _, arcname in package_entries(agent, self.manifest):
                depth = arcname.count("/") + 1
                self.assertLessEqual(depth, MAX_PACKAGE_DEPTH + 1, arcname)

    def test_requires_trim_agent_is_refused_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                build_agent_zip("kaseya-drmm-triage", Path(tmp), manifest=self.manifest)
            target = build_agent_zip(
                "kaseya-drmm-triage",
                Path(tmp),
                allow_oversize=True,
                manifest=self.manifest,
            )
            self.assertTrue(target.exists())

    def test_unknown_agent_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                build_agent_zip("does-not-exist", Path(tmp), manifest=self.manifest)

    def test_package_contains_every_retained_file(self):
        entries = package_entries("kaseya-drmm-core", self.manifest)
        names = {arcname for _, arcname in entries}
        for skill_name in self.manifest["agents"]["kaseya-drmm-core"]["skills"]:
            entry = self.manifest["skills"][skill_name]
            expected = {f"skills/{skill_name}/SKILL.md"}
            expected |= {
                f"skills/{skill_name}/references/{rel}"
                for rel in entry["references"]
            }
            expected |= {f"skills/{skill_name}/assets/{rel}" for rel in entry["assets"]}
            self.assertTrue(expected <= names, f"{skill_name}: missing files")


if __name__ == "__main__":
    unittest.main()
