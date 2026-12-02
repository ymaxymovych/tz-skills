#!/usr/bin/env python3
"""Check the public merge against both original sets of SKILL.md files."""

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
MINIMUMS = {"tz-go": 520, "tz-draft": 290, "tz-review": 425, "tz-verify": 740}
STUDENT_BASE = "6506d2118195"
HEADING = re.compile(r"^\s{0,3}(#{1,3}\s+\S.*?)\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def headings(lines):
    """Count headings in the guide and its Markdown templates, excluding code comments."""
    result = Counter()
    fences = []
    for line in lines:
        match = FENCE.match(line)
        if match:
            marker, info = match.groups()
            info = info.strip().lower()
            if not fences:
                fences.append((marker, info))
            else:
                outer_marker, outer_info = fences[-1]
                if not info and marker[0] == outer_marker[0] and len(marker) >= len(outer_marker):
                    fences.pop()
                elif info and outer_info in {"", "md", "markdown"}:
                    fences.append((marker, info))
            continue
        if not fences or fences[-1][1] in {"", "md", "markdown"}:
            match = HEADING.match(line)
            if match:
                result[match[1]] += 1
    return result


def check(personal_dir, student_ref):
    passed = True
    for skill, minimum in MINIMUMS.items():
        relative = f"skills/{skill}/SKILL.md"
        personal = (personal_dir / skill / "SKILL.md").read_text(encoding="utf-8-sig").splitlines()
        student = subprocess.check_output(
            ["git", "show", f"{student_ref}:{relative}"], cwd=ROOT, encoding="utf-8-sig"
        ).splitlines()
        merged = (ROOT / relative).read_text(encoding="utf-8-sig").splitlines()
        longest = max(len(personal), len(student))
        minimum = max(minimum, (9 * longest + 9) // 10)
        required = headings(personal) | headings(student)
        missing = required - headings(merged)
        ok = len(merged) >= minimum and not missing
        passed &= ok
        print(
            f"{skill}: personal={len(personal)} student={len(student)} merged={len(merged)} "
            f"(min={minimum}, {len(merged) / longest:.1%}); "
            f"headings={required.total() - missing.total()}/{required.total()} "
            f"{'PASS' if ok else 'FAIL'}"
        )
        for heading, count in missing.items():
            print(f"  Missing ({count}): {heading}")
    return 0 if passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("personal_dir", type=Path, help="Directory of the original personal skills")
    parser.add_argument("--student-ref", default=STUDENT_BASE, help="Commit with the student editions")
    args = parser.parse_args()
    raise SystemExit(check(args.personal_dir, args.student_ref))
