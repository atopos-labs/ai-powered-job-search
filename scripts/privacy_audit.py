"""Inspect exact Git blobs without printing matched private values.

Examples: python scripts/privacy_audit.py --staged
          python scripts/privacy_audit.py --commit HEAD --reference /private/profile.json
Reference files are read locally and never copied to the repository or report.
This is a release aid, not proof that all possible sensitive data is absent.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


REVIEWED_BINARIES = {
"docs/demo.png": "19d5b6bb72c1016c4b50b822d76b3a024f3ec9d768499c45196e42b1c3d12b98",
    "docs/search-progress.png": "7d41c272d63252e9b9c674397d956272f1a4c3177ca1b8e87c203ecca502011b",
"extension/icons/compass-16.png": "43ded0709d167893fa638809396b4451c78a754631497372b6a8b635aac3b71a",
    "extension/icons/compass-32.png": "c4fb652fcf5e81596d728e0c4e369c7e0d8ce5ca672afaebe8c626882aa7e550",
    "extension/icons/compass-48.png": "e5c8da84ca715d261878751b0aa9eb95000d08d6b3686ca3ae16038a072edf70",
    "extension/icons/compass-128.png": "d98979cae56eb5fc43b684f5099aa64964a3ca4d334e1c816d03ea268e965e7a",
}


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def reference_values(paths: list[str]) -> set[str]:
    values = set()
    identity_keys = {"full_name", "first_name", "last_name", "email", "phone", "linkedin", "github", "portfolio", "achievement", "statement"}
    def walk(value, key=""):
        if isinstance(value, dict):
            for k, v in value.items(): walk(v, k)
        elif isinstance(value, list):
            for v in value: walk(v, key)
        elif isinstance(value, str) and len(value.strip()) >= 5 and (key in identity_keys or any(x in key.lower() for x in ("api_key", "token", "secret", "password"))):
            if value.lower().endswith(("example.com", "example.test")) or "candidate name" in value.lower():
                return
            values.add(value.strip().casefold())
    for path in paths:
        walk(json.loads(Path(path).read_text(encoding="utf-8-sig")))
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--staged", action="store_true")
    target.add_argument("--commit")
    target.add_argument("--working-tree", action="store_true", help="Review tracked and new source files without staging them")
    parser.add_argument("--reference", action="append", default=[])
    args = parser.parse_args()
    if args.working_tree:
        names = sorted(set(git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")))
        entries = "\0".join("100644\t" + name for name in names if name and Path(name).is_file()).encode()
    else:
        entries = git("ls-files", "--stage", "-z") if args.staged else git("ls-tree", "-r", "-z", args.commit)
    private_terms = reference_values(args.reference)
    findings = []
    count = 0
    for entry in entries.decode().split("\0"):
        if not entry: continue
        metadata, name = entry.split("\t", 1)
        mode = metadata.split()[0]
        count += 1
        path = Path(name)
        if mode not in {"100644", "100755"} or path.is_symlink() or path.is_junction():
            findings.append((name, "filesystem link or unsupported mode"))
        private_parts = {"workspace", "demo-workspace", ".workspace", ".demo-workspace", ".test-workspaces", ".codex", ".agents", ".git", "node_modules", ".venv", "__pycache__", "logs"}
        if private_parts.intersection(path.parts) or name.startswith(tuple(f"pipeline/{x}/" for x in ("config", "data", "state", "resume", "reports", "docs"))):
            findings.append((name, "private/runtime path"))
        blob = path.read_bytes() if args.working_tree else git("show", f":{name}" if args.staged else f"{args.commit}:{name}")
        if b"\0" in blob or name.lower().endswith((".png", ".jpg", ".pdf", ".docx", ".zip", ".db")):
            if REVIEWED_BINARIES.get(name) != hashlib.sha256(blob).hexdigest():
                findings.append((name, "unreviewed binary"))
            continue
        text = blob.decode("utf-8-sig", errors="replace")
        lower = text.casefold()
        if any(term in lower for term in private_terms): findings.append((name, "private reference match"))
        if re.search(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{24,}|AKIA[0-9A-Z]{16}", text):
            findings.append((name, "credential/private-key pattern"))
        for email in re.findall(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text):
            domain = email.rsplit("@", 1)[1].lower()
            if domain not in {"example.com", "example.test", "example.invalid", "example.org", "example.net", "users.noreply.github.com"} and not domain.endswith((".example.com", ".example.test", ".example.invalid")):
                findings.append((name, "non-example email"))
                break
        if re.search(r"[A-Z]:\\Career\\", text, re.I):
            findings.append((name, "personal workstation path"))
    print(json.dumps({"files_scanned": count, "reference_values_checked": len(private_terms), "findings": findings}, indent=2))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
