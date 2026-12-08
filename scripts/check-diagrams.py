#!/usr/bin/env python3
"""Check that every image a README embeds exists, and that every .drawio.svg is still editable."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
errors = []

for readme in ROOT.rglob("README.md"):
    for target in IMAGE.findall(readme.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://")):
            continue
        if not (readme.parent / target).is_file():
            errors.append(f"{readme.relative_to(ROOT)}: missing image {target}")

diagrams = list(ROOT.rglob("*.drawio.svg"))
for svg in diagrams:
    head = svg.read_text(encoding="utf-8")[:4096]
    if "content=" not in head or "mxfile" not in head:
        errors.append(f"{svg.relative_to(ROOT)}: no embedded draw.io diagram (re-export with 'Include a copy of my diagram')")

embedded = {(r.parent / t).resolve() for r in ROOT.rglob("README.md") for t in IMAGE.findall(r.read_text(encoding="utf-8"))}
for svg in diagrams:
    if svg.resolve() not in embedded:
        errors.append(f"{svg.relative_to(ROOT)}: not used by any README")

for e in errors:
    print(e)
print(f"checked {len(diagrams)} diagrams: {'FAIL' if errors else 'OK'}")
sys.exit(1 if errors else 0)
