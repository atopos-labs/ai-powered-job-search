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
"docs/demo.png": "d72ed5a58df6257c464d28a23bcc7bd49d62274fd31276fc3d8d5946f14c113f",
    "docs/search-progress.png": "28be39863774a6473e7592f934c483591e7ba48e5845314591b44d6459305528",
"extension/icons/compass-16.png": "2d042acc7b5a8ff0fc3af48b169d1bb4092c2e2b69cee806819bd67ca9339831",
    "extension/icons/compass-32.png": "0a959bf6a858013a6579d7cd10bdc844476e088d83354395a907f3734ac9b7a5",
    "extension/icons/compass-48.png": "773dcbe77e0b5b2acb834985901e94c0e0cbb6e6517b96aa2ed4bdb48abcb72f",
    "extension/icons/compass-128.png": "536b2122db0072f1c1517539b40c397e78eed91e0bb791899cf826d31c7d54db",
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
