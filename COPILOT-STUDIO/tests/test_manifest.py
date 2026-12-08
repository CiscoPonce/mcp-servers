"""Manifest integrity and agent-curation tests."""

from __future__ import annotations

import unittest

from skilllib import (
    MANIFEST_PATH,
    MAX_INSTRUCTIONS_CHARS,
    MAX_SKILLS_PER_AGENT,
    build_manifest,
    dumps_manifest,
    iter_skills,
)


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expected = build_manifest()
        cls.committed = MANIFEST_PATH.read_text(encoding="utf-8") if MANIFEST_PATH.exists() else ""
        cls.skills = {s.name: s for s in iter_skills()}

    def test_manifest_is_current(self):
        self.assertTrue(MANIFEST_PATH.exists(), "skills/manifest.json is missing")
        self.assertEqual(self.committed, dumps_manifest(self.expected))

    def test_manifest_lists_every_skill_once(self):
        listed = set(self.expected["skills"])
        self.assertEqual(listed, set(self.skills))
        self.assertEqual(len(self.expected["skills"]), 17)

    def test_manifest_metadata_matches_directories(self):
        for name, entry in self.expected["skills"].items():
            skill = self.skills[name]
            self.assertEqual(entry["product"], skill.product)
            self.assertEqual(entry["sha256"], skill.sha256)
            self.assertEqual(entry["instructions_chars"], skill.body_chars)
            self.assertEqual(entry["references"], skill.references)
            self.assertEqual(entry["assets"], skill.assets)
            self.assertEqual(entry["path"], skill.rel_path)

    def test_agent_limits(self):
        self.assertTrue(self.expected["agents"])
        for name, agent in self.expected["agents"].items():
            self.assertLessEqual(len(agent["skills"]), MAX_SKILLS_PER_AGENT, name)
            self.assertGreater(len(agent["skills"]), 0, name)
            self.assertEqual(len(set(agent["skills"])), len(agent["skills"]), name)
            self.assertIn(agent["readiness"], {"ready", "requires-trim"})

    def test_ready_agents_fit_instruction_ceiling(self):
        for name, agent in self.expected["agents"].items():
            if agent["readiness"] != "ready":
                continue
            for skill_name in agent["skills"]:
                self.assertLessEqual(
                    self.skills[skill_name].body_chars,
                    MAX_INSTRUCTIONS_CHARS,
                    f"{name}: {skill_name} is oversized",
                )

    def test_requires_trim_agents_contain_oversize_skill(self):
        for name, agent in self.expected["agents"].items():
            if agent["readiness"] != "requires-trim":
                continue
            self.assertTrue(
                any(self.skills[s].oversize for s in agent["skills"]),
                f"{name}: marked requires-trim but every skill fits",
            )

    def test_every_skill_is_reachable_from_an_agent(self):
        referenced = {
            skill for agent in self.expected["agents"].values() for skill in agent["skills"]
        }
        self.assertEqual(referenced, set(self.skills))

    def test_drmm_agents_partition_the_product(self):
        drmm_agents = [
            agent
            for name, agent in self.expected["agents"].items()
            if name.startswith("kaseya-drmm")
        ]
        referenced = [skill for agent in drmm_agents for skill in agent["skills"]]
        self.assertEqual(len(referenced), len(set(referenced)))
        self.assertEqual(
            set(referenced),
            {name for name, skill in self.skills.items() if skill.product == "drmm"},
        )


if __name__ == "__main__":
    unittest.main()
