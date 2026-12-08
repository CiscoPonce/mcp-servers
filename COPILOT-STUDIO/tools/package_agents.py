#!/usr/bin/env python3
"""Build Copilot Studio skill packages from the curated agent manifest.

A package is a zip whose root is ``skills/<skill-name>/...``. It preserves each
skill's ``references/`` and ``assets/`` and excludes Claude-specific metadata.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from skilllib import (  # noqa: E402
    MAX_PACKAGE_BYTES,
    MAX_PACKAGE_DEPTH,
    MAX_PACKAGE_FILES,
    MAX_SKILLS_PER_AGENT,
    ROOT,
    SKILLS_ROOT,
    build_manifest,
)

DIST_DIR = ROOT / "dist"


def package_entries(agent_name: str, manifest: dict | None = None) -> list[tuple[Path, str]]:
    manifest = manifest or build_manifest()
    try:
        agent = manifest["agents"][agent_name]
    except KeyError as exc:
        raise SystemExit(f"unknown agent {agent_name!r}") from exc

    skills = agent["skills"]
    if len(skills) > MAX_SKILLS_PER_AGENT:
        raise SystemExit(
            f"{agent_name}: {len(skills)} skills exceeds the {MAX_SKILLS_PER_AGENT} ceiling"
        )

    entries: list[tuple[Path, str]] = []
    for skill_name in skills:
        directory = SKILLS_ROOT / manifest["skills"][skill_name]["path"]
        if not directory.is_dir():
            raise SystemExit(f"{agent_name}: missing skill directory {directory}")
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(directory)
            if ".claude-plugin" in rel.parts or rel.name == "plugin.json":
                continue
            arcname = "/".join(("skills", skill_name, *rel.parts))
            entries.append((path, arcname))

    names = {arcname for _, arcname in entries}
    if len(names) != len(entries):
        raise SystemExit(f"{agent_name}: duplicate archive entries")
    return entries


def build_agent_zip(
    agent_name: str,
    out_dir: Path = DIST_DIR,
    *,
    allow_oversize: bool = False,
    manifest: dict | None = None,
) -> Path:
    manifest = manifest or build_manifest()
    try:
        agent = manifest["agents"][agent_name]
    except KeyError as exc:
        raise SystemExit(f"unknown agent {agent_name!r}") from exc

    if agent["readiness"] == "requires-trim" and not allow_oversize:
        raise SystemExit(
            f"{agent_name}: marked requires-trim. Trim oversized SKILL.md files "
            "or pass --allow-oversize after verifying your harness limit."
        )

    entries = package_entries(agent_name, manifest)
    if len(entries) > MAX_PACKAGE_FILES:
        raise SystemExit(
            f"{agent_name}: {len(entries)} files exceeds {MAX_PACKAGE_FILES}"
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{agent_name}.zip"
    total = 0
    for path, arcname in entries:
        depth = arcname.count("/") + 1
        if depth > MAX_PACKAGE_DEPTH + 1:  # skills/<name>/references/file
            raise SystemExit(f"{agent_name}: {arcname} exceeds package depth")
        size = path.stat().st_size
        if size > 25 * 1024 * 1024:
            raise SystemExit(f"{agent_name}: {arcname} exceeds 25 MB")
        total += size

    if total > MAX_PACKAGE_BYTES:
        raise SystemExit(f"{agent_name}: uncompressed size exceeds 50 MB")

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, arcname in entries:
            archive.write(path, arcname)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agents", nargs="*", help="agent names (default: ready agents)")
    parser.add_argument("--all", action="store_true", help="include requires-trim agents")
    parser.add_argument(
        "--allow-oversize",
        action="store_true",
        help="package requires-trim agents without trimming",
    )
    parser.add_argument("--out", type=Path, default=DIST_DIR)
    args = parser.parse_args()

    manifest = build_manifest()
    names = args.agents or [
        name
        for name, agent in manifest["agents"].items()
        if agent["readiness"] == "ready" or args.all
    ]
    if not names:
        print("no agents selected", file=sys.stderr)
        return 1

    for name in names:
        try:
            target = build_agent_zip(
                name,
                args.out,
                allow_oversize=args.allow_oversize,
                manifest=manifest,
            )
        except SystemExit as exc:
            print(f"skipped: {exc}", file=sys.stderr)
            continue
        print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
