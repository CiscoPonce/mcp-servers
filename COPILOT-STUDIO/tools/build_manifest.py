#!/usr/bin/env python3
"""Regenerate skills/manifest.json from the skill directories."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from skilllib import MANIFEST_PATH, build_manifest, dumps_manifest  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if manifest.json is stale")
    args = parser.parse_args()

    rendered = dumps_manifest(build_manifest())
    if args.check:
        current = MANIFEST_PATH.read_text(encoding="utf-8") if MANIFEST_PATH.exists() else ""
        if current != rendered:
            print("manifest.json is stale; run tools/build_manifest.py", file=sys.stderr)
            return 1
        print("manifest.json is up to date")
        return 0

    MANIFEST_PATH.write_text(rendered, encoding="utf-8")
    print(f"wrote {MANIFEST_PATH.relative_to(MANIFEST_PATH.parents[2])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
