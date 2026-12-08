"""Shared helpers for reading Kaseya skill packages.

A skill is a directory:

    <skill-name>/
        SKILL.md
        references/   (optional)
        assets/       (optional)

``SKILL.md`` starts with YAML front matter. ``name`` and ``description`` are
required. Kaseya's Datto RMM skills also use ``metadata`` and ``compatibility``.
The instructions are the Markdown body after the front matter, not a field.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = ROOT / "skills"
MANIFEST_PATH = SKILLS_ROOT / "manifest.json"

# Documented ceiling for Microsoft 365 declarative-agent skill packages. Copilot
# Studio's own harness may differ, so treat this as a warning line, not a hard
# build failure.
MAX_SKILLS_PER_AGENT = 8
MAX_INSTRUCTIONS_CHARS = 20_000
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_PACKAGE_BYTES = 50 * 1024 * 1024
MAX_PACKAGE_FILES = 350
MAX_PACKAGE_DEPTH = 3

PRODUCTS = ("autotask", "itglue", "drmm")
PRODUCT_COUNTS = {"autotask": 2, "itglue": 6, "drmm": 9}

FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)\Z", re.S)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ALLOWED_KEYS = {
    "name",
    "description",
    "metadata",
    "compatibility",
    "license",
    "allowed-tools",
}


@dataclass
class Skill:
    name: str
    product: str
    directory: Path
    meta: dict
    body: str
    sha256: str
    references: list[str] = field(default_factory=list)
    assets: list[str] = field(default_factory=list)

    @property
    def body_chars(self) -> int:
        return len(self.body)

    @property
    def oversize(self) -> bool:
        return self.body_chars > MAX_INSTRUCTIONS_CHARS

    @property
    def rel_path(self) -> str:
        return str(self.directory.relative_to(SKILLS_ROOT)).replace(os.sep, "/")


class SkillError(ValueError):
    """A skill package is malformed."""


def split_front_matter(text: str) -> tuple[dict, str]:
    match = FRONT_MATTER_RE.match(text)
    if not match:
        raise SkillError("missing or malformed YAML front matter")
    raw_meta, body = match.groups()
    try:
        meta = yaml.safe_load(raw_meta) or {}
    except yaml.YAMLError as exc:  # pragma: no cover - message path
        raise SkillError(f"invalid YAML front matter: {exc}") from exc
    if not isinstance(meta, dict):
        raise SkillError("front matter must be a mapping")
    return meta, body


def load_skill(directory: Path, product: str) -> Skill:
    path = directory / "SKILL.md"
    if not path.is_file():
        raise SkillError(f"{directory}: missing SKILL.md")
    raw = path.read_text(encoding="utf-8")
    meta, body = split_front_matter(raw)

    name = meta.get("name")
    description = meta.get("description")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise SkillError(f"{path}: 'name' must be a lowercase hyphenated string")
    if name != directory.name:
        raise SkillError(f"{path}: name {name!r} does not match directory {directory.name!r}")
    if not isinstance(description, str) or len(description.strip()) < 40:
        raise SkillError(f"{path}: 'description' must be a non-trivial string")

    unknown = set(meta) - ALLOWED_KEYS
    if unknown:
        raise SkillError(f"{path}: unsupported front matter keys: {sorted(unknown)}")

    refs = _files_under(directory / "references")
    assets = _files_under(directory / "assets")

    return Skill(
        name=name,
        product=product,
        directory=directory,
        meta=meta,
        body=body,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        references=refs,
        assets=assets,
    )


def _files_under(path: Path) -> list[str]:
    if not path.is_dir():
        return []
    return sorted(
        str(p.relative_to(path)).replace(os.sep, "/")
        for p in path.rglob("*")
        if p.is_file()
    )


def iter_skills(root: Path = SKILLS_ROOT) -> list[Skill]:
    skills: list[Skill] = []
    for product in PRODUCTS:
        product_dir = root / product
        if not product_dir.is_dir():
            continue
        for directory in sorted(p for p in product_dir.iterdir() if p.is_dir()):
            if (directory / "SKILL.md").is_file():
                skills.append(load_skill(directory, product))
    return skills


def skill_map(root: Path = SKILLS_ROOT) -> dict[str, Skill]:
    return {skill.name: skill for skill in iter_skills(root)}


def build_manifest(root: Path = SKILLS_ROOT) -> dict:
    """Build the deterministic manifest committed at skills/manifest.json."""
    skills = iter_skills(root)
    by_name = {s.name: s for s in skills}
    agents = {
        "kaseya-autotask": {
            "display_name": "Kaseya Autotask",
            "readiness": "ready",
            "skills": ["autotask-briefing", "autotask-guarded-changes"],
        },
        "kaseya-itglue": {
            "display_name": "Kaseya IT Glue",
            "readiness": "ready",
            "skills": [
                "itglue-organization-overview",
                "itglue-hygiene-check",
                "itglue-environment-review",
                "itglue-ticket-documentation-finder",
                "itglue-update-docs-from-ticket",
                "itglue-create-docs-from-ticket",
            ],
        },
        # 4 compliant Datto RMM skills. This is the only DRMM configuration that
        # fits a strictly enforced 20,000-character instruction ceiling.
        "kaseya-drmm-core": {
            "display_name": "Kaseya Datto RMM (core)",
            "readiness": "ready",
            "skills": [
                "drmm-patch-posture",
                "drmm-os-lifecycle",
                "drmm-device-timeline",
                "drmm-alert-noise-review",
            ],
        },
        # The remaining 5 DRMM skills. All five exceed 20,000 characters, so this
        # agent must be trimmed or verified against the tenant's real limit before
        # upload. Split across two agents to stay under 8 skills per agent.
        "kaseya-drmm-triage": {
            "display_name": "Kaseya Datto RMM (triage, trim required)",
            "readiness": "requires-trim",
            "skills": ["drmm-morning-pulse", "drmm-device-quick-look"],
        },
        "kaseya-drmm-hygiene": {
            "display_name": "Kaseya Datto RMM (hygiene, trim required)",
            "readiness": "requires-trim",
            "skills": [
                "drmm-security-coverage-gaps",
                "drmm-software-finder",
                "drmm-stale-and-ghost-devices",
            ],
        },
    }

    for agent in agents.values():
        for name in agent["skills"]:
            if name not in by_name:
                raise SkillError(f"manifest references unknown skill {name!r}")

    return {
        "schema": "kaseya-copilot-studio-skills/v1",
        "generated": "2026-12-08",
        "source": {
            "repository": "https://github.com/kaseya/mcp-servers",
            "packages": [
                "AUTOTASK/autotask-plugin-0.1.0.zip",
                "ITGLUE/itglue-plugin-0.2.0.zip",
                "RMM/Datto-RMM-plugin-0.1.0.zip",
            ],
        },
        "limits": {
            "max_skills_per_agent": MAX_SKILLS_PER_AGENT,
            "max_instructions_chars": MAX_INSTRUCTIONS_CHARS,
            "max_file_bytes": MAX_FILE_BYTES,
            "max_package_bytes": MAX_PACKAGE_BYTES,
            "max_package_files": MAX_PACKAGE_FILES,
            "max_package_depth": MAX_PACKAGE_DEPTH,
            "note": (
                "Microsoft 365 declarative-agent limits, used as a conservative "
                "ceiling. Confirm the limit that applies to your Copilot Studio "
                "harness before upload."
            ),
        },
        "agents": agents,
        "skills": {
            skill.name: {
                "product": skill.product,
                "path": skill.rel_path,
                "sha256": skill.sha256,
                "front_matter_keys": sorted(skill.meta),
                "description_chars": len(skill.meta["description"]),
                "instructions_chars": skill.body_chars,
                "oversize": skill.oversize,
                "references": skill.references,
                "assets": skill.assets,
            }
            for skill in skills
        },
    }


def dumps_manifest(manifest: dict) -> str:
    return json.dumps(manifest, indent=2, sort_keys=False) + "\n"
