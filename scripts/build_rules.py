#!/usr/bin/env python3
"""Generate the per-agent rule files from AGENTS.md so they never drift.

    python3 scripts/build_rules.py          write the files
    python3 scripts/build_rules.py --check  exit 1 if any file differs from what AGENTS.md produces
"""
import json
import os
import sys
from typing import Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESCRIPTION = "Persistent mode: keep iterating on one big target until a script confirms the number moved."


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel)) as fh:
        return fh.read()


def outputs() -> Dict[str, str]:
    body = read("AGENTS.md")
    version = json.loads(read(".claude-plugin/plugin.json"))["version"]
    manifest = {
        "name": "persistent",
        "version": version,
        "description": "Replicates ChatGPT's Persistent mode (GPT-6.3 Astra) as an open-source skill for your own coding agent.",
        "contextFileName": "AGENTS.md",
    }
    return {
        ".cursor/rules/persistent.mdc": "---\ndescription: %s\nglobs:\nalwaysApply: false\n---\n\n%s" % (DESCRIPTION, body),
        ".windsurf/rules/persistent.md": body,
        ".clinerules/persistent.md": body,
        ".kiro/steering/persistent.md": "---\ntitle: Persistent mode\ninclusion: always\n---\n\n" + body,
        "gemini-extension.json": json.dumps(manifest, indent=2) + "\n",
    }


def drift() -> List[str]:
    stale = []
    for rel, want in outputs().items():
        path = os.path.join(ROOT, rel)
        have = None
        if os.path.exists(path):
            with open(path) as fh:
                have = fh.read()
        if have != want:
            stale.append(rel)
    return stale


def main(argv: List[str]) -> int:
    if "--check" in argv:
        stale = drift()
        for rel in stale:
            print("out of date: %s (run scripts/build_rules.py)" % rel)
        return 1 if stale else 0
    for rel, text in outputs().items():
        path = os.path.join(ROOT, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        print("wrote %s" % rel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
