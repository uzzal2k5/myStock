#!/usr/bin/env python3
"""Turns JUnit XML test reports into a readable GitHub Actions job summary.

    python3 scripts/ci-junit-summary.py <title> <report.xml> [...]

Writes to $GITHUB_STEP_SUMMARY (stdout when unset) and prints a GitHub "::error" annotation per
failed test, so a red job says which test failed and why without scrolling the raw log.
Always exits 0: the test step itself decides whether the job fails.
"""
from __future__ import annotations

import html
import os
import sys
import xml.etree.ElementTree as ET  # trusted input: reports this job just wrote
from pathlib import Path

MAX_DETAIL = 3000
MAX_LISTED = 15      # failures shown in full; the rest are listed by name
MAX_ANNOTATIONS = 10  # GitHub shows at most 10 error annotations per step


def _cases(path: Path):
    root = ET.parse(path).getroot()
    for case in root.iter("testcase"):
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        skipped = case.find("skipped") is not None
        yield case, problem, skipped


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 0
    title, reports = argv[0], [Path(p) for p in argv[1:]]
    passed = skipped = 0
    failures: list[tuple[str, str, str]] = []
    missing = []
    for report in reports:
        if not report.exists():
            missing.append(str(report))
            continue
        try:
            cases = list(_cases(report))
        except ET.ParseError as exc:
            missing.append(f"{report} (unreadable: {exc})")
            continue
        for case, problem, was_skipped in cases:
            name = ".".join(filter(None, [case.get("classname"), case.get("name")]))
            if problem is not None:
                # Node's reporter escapes entities twice; unescaping plain text is harmless.
                text = html.unescape((problem.get("message") or "") + "\n" + (problem.text or ""))
                failures.append((name, case.get("file") or case.get("classname") or "", text.strip()))
            elif was_skipped:
                skipped += 1
            else:
                passed += 1

    lines = [f"## {title}", "",
             f"**{passed} passed, {len(failures)} failed, {skipped} skipped**", ""]
    if missing:
        lines += ["No test report from: " + ", ".join(missing)
                  + ". The run stopped before the tests (install, import or collection error): "
                    "see the step log.", ""]
    # Many failures with the same first line (e.g. the database is unreachable) have one cause.
    causes: dict[str, int] = {}
    for _name, _file, text in failures:
        first = (text.splitlines() or [""])[0][:300]
        causes[first] = causes.get(first, 0) + 1
    if len(failures) > 1:
        lines += ["| Failures | First line of the error |", "| --- | --- |"]
        lines += [f"| {n} | `{c.replace('|', '/').replace('`', chr(39))}` |"
                  for c, n in sorted(causes.items(), key=lambda kv: -kv[1])]
        lines.append("")
    for i, (name, _file, text) in enumerate(failures):
        first = (text.splitlines() or [""])[0][:300]
        if i < MAX_ANNOTATIONS:
            print(f"::error title=Test failed: {name}::" + first.replace("%", "%25").replace("\r", ""))
        if i >= MAX_LISTED:
            lines.append(f"- ❌ {name}")
            continue
        detail = text if len(text) <= MAX_DETAIL else text[:MAX_DETAIL] + "\n... (truncated, see the step log)"
        lines += [f"<details><summary>❌ {name}</summary>", "", "```", detail, "```", "</details>", ""]

    out = os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    else:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
