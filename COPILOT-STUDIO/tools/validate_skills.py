#!/usr/bin/env python3
"""Validate skill packages and print a Copilot Studio readiness report."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from skilllib import (  # noqa: E402
    MAX_INSTRUCTIONS_CHARS,
    PRODUCT_COUNTS,
    build_manifest,
    iter_skills,
    dumps_manifest,
    MANIFEST_PATH,
)


def main() -> int:
    skills = iter_skills()
    manifest = build_manifest()
    problems: list[str] = []
    warnings: list[str] = []

    counts: dict[str, int] = {}
    for skill in skills:
        counts[skill.product] = counts.get(skill.product, 0) + 1
        if skill.oversize:
            warnings.append(
                f"{skill.name}: {skill.body_chars:,} instructions chars "
                f"(> {MAX_INSTRUCTIONS_CHARS:,})"
            )

    for product, expected in PRODUCT_COUNTS.items():
        if counts.get(product, 0) != expected:
            problems.append(
                f"{product}: expected {expected} skills, found {counts.get(product, 0)}"
            )

    for agent_name, agent in manifest["agents"].items():
        if len(agent["skills"]) > 8:
            problems.append(f"{agent_name}: {len(agent['skills'])} skills exceeds 8")
        if agent["readiness"] == "ready":
            oversize = [
                name
                for name in agent["skills"]
                if manifest["skills"][name]["oversize"]
            ]
            if oversize:
                problems.append(
                    f"{agent_name}: marked ready but contains oversized skills: {oversize}"
                )

    if MANIFEST_PATH.exists():
        if MANIFEST_PATH.read_text(encoding="utf-8") != dumps_manifest(manifest):
            problems.append("skills/manifest.json is stale; run tools/build_manifest.py")
    else:
        problems.append("skills/manifest.json is missing")

    print(f"Skills: {len(skills)} total")
    for product in PRODUCT_COUNTS:
        print(f"  {product:9s} {counts.get(product, 0)}")
    print(f"Agents: {len(manifest['agents'])}")
    for name, agent in manifest["agents"].items():
        print(
            f"  {name:22s} {len(agent['skills'])} skills  "
            f"[{agent['readiness']}]"
        )

    if warnings:
        print("\nWarnings:")
        for warning in warnings:
            print(f"  - {warning}")
        print(
            "  Oversized skills are preserved intact. Trim them or verify the "
            "real limit in your tenant before upload."
        )

    if problems:
        print("\nProblems:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print("\nSkill packages are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
