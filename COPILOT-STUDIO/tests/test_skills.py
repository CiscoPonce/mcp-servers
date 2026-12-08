"""Skill package schema, provenance, and asset-retention tests."""

from __future__ import annotations

import unittest

from skilllib import (
    ALLOWED_KEYS,
    MAX_INSTRUCTIONS_CHARS,
    NAME_RE,
    PRODUCT_COUNTS,
    SKILLS_ROOT,
    iter_skills,
    load_skill,
)


class SkillPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skills = iter_skills()
        cls.by_name = {s.name: s for s in cls.skills}

    def test_expected_skill_count_and_products(self):
        self.assertEqual(len(self.skills), 17)
        counts = {}
        for skill in self.skills:
            counts[skill.product] = counts.get(skill.product, 0) + 1
        self.assertEqual(counts, PRODUCT_COUNTS)

    def test_names_are_unique_and_match_directories(self):
        self.assertEqual(len(self.by_name), len(self.skills))
        for skill in self.skills:
            self.assertRegex(skill.name, NAME_RE)
            self.assertEqual(skill.directory.name, skill.name)
            self.assertEqual(skill.meta["name"], skill.name)

    def test_front_matter_is_well_formed(self):
        for skill in self.skills:
            self.assertTrue(skill.meta["description"].strip())
            self.assertGreaterEqual(len(skill.meta["description"]), 40)
            self.assertLessEqual(set(skill.meta), ALLOWED_KEYS)
            self.assertTrue(skill.body.strip(), f"{skill.name}: empty instructions body")

    def test_instructions_are_body_not_front_matter(self):
        for skill in self.skills:
            self.assertNotIn("instructions", skill.meta)

    def test_datrmm_front_matter_has_metadata_and_compatibility(self):
        for skill in self.skills:
            if skill.product == "drmm":
                self.assertIn("metadata", skill.meta)
                self.assertIn("compatibility", skill.meta)

    def test_references_and_assets_are_retained(self):
        for skill in self.skills:
            for rel in skill.references:
                self.assertTrue((skill.directory / "references" / rel).is_file())
            for rel in skill.assets:
                self.assertTrue((skill.directory / "assets" / rel).is_file())

        for skill in self.skills:
            if skill.product == "drmm":
                self.assertTrue(skill.assets, f"{skill.name}: DRMM asset dropped")
                self.assertIn("report-template.html", skill.assets)

        self.assertEqual(len(self.by_name["autotask-briefing"].references), 4)
        self.assertEqual(len(self.by_name["autotask-guarded-changes"].references), 3)

    def test_no_claude_plugin_metadata(self):
        leftovers = [
            str(path.relative_to(SKILLS_ROOT))
            for path in SKILLS_ROOT.rglob("*")
            if path.name == ".claude-plugin" or path.name == "plugin.json"
        ]
        self.assertEqual(leftovers, [])

    def test_oversize_flag_matches_body_length(self):
        for skill in self.skills:
            self.assertEqual(skill.oversize, skill.body_chars > MAX_INSTRUCTIONS_CHARS)
            if skill.oversize:
                self.assertIn(
                    skill.name,
                    {
                        "drmm-morning-pulse",
                        "drmm-device-quick-look",
                        "drmm-stale-and-ghost-devices",
                        "drmm-software-finder",
                        "drmm-security-coverage-gaps",
                    },
                )

    def test_loading_is_deterministic(self):
        sample = self.by_name["autotask-briefing"]
        again = load_skill(sample.directory, sample.product)
        self.assertEqual(sample.sha256, again.sha256)
        self.assertEqual(sample.body, again.body)


if __name__ == "__main__":
    unittest.main()
