#!/usr/bin/env python3
"""Zero-hardcoding gate (Blueprint: no environment, tenant or credential values in code).

Scans runtime source (services/*/src, packages/*/<pkg>, services/web-frontend/src) for
literal hosts, IPs, filesystem roots, email addresses and credential assignments.
A line can opt out with the marker ``hardcoding: allow`` plus a reason.
Exit code 1 when anything is found.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_GLOBS = [
    "services/*/src/**/*.py",
    "packages/*/*/**/*.py",
    "services/web-frontend/src/**/*.js",
    "services/web-frontend/public/js/**/*.js",
]
SKIP_PARTS = {"tests", "node_modules", "__pycache__"}
SKIP_NAMES = {"testing.py"}

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("literal URL", re.compile(r"""["'](?:https?|smtp|imap|ldaps?|postgres(?:ql)?|redis)(?:\+\w+)?://[^"'\s]+""")),
    ("localhost", re.compile(r"\blocalhost\b|\b127\.0\.0\.1\b")),
    ("IPv4 literal", re.compile(r"""["']\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?["']""")),
    ("filesystem root", re.compile(r"""["'](?:/var|/srv|/mnt|/opt|/home|/data|/etc|C:\\\\)[/\\]""")),
    ("email address", re.compile(r"""["'][\w.+-]+@[\w-]+\.[\w.]+["']""")),
    ("credential literal", re.compile(
        r"""\b[a-z_]*(?:password|passwd|secret|api_key|token|private_key)[a-z_]*\s*[:=]\s*["'][^"'\s]{6,}["']""")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]
ALLOW = "hardcoding: allow"


def scan() -> list[str]:
    findings: list[str] = []
    seen: set[Path] = set()
    for pattern in SCAN_GLOBS:
        for path in ROOT.glob(pattern):
            if path in seen or SKIP_PARTS & set(path.parts) or path.name in SKIP_NAMES:
                continue
            seen.add(path)
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if ALLOW in line:
                    continue
                for name, rx in RULES:
                    if rx.search(line):
                        findings.append(f"{path.relative_to(ROOT)}:{lineno}: {name}: {line.strip()[:120]}")
    return findings


def main() -> int:
    findings = scan()
    for f in findings:
        print(f)
    print(f"check-hardcoding: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
