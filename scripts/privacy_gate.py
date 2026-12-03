#!/usr/bin/env python3
"""Pre-commit & repository-wide privacy, credential, and redline scanner for living-pet.

Blocks accidental commits of:
1. Forbidden runtime/database/backup/model files (.db, .bak*, .glb, cookies, non-template .jsonl, .local-*).
2. Hardcoded local drive paths (user profile folders and local disk roots).
3. API keys, tokens, cookies, and private keys.
4. Maintainer-local private fingerprints loaded from gitignored `.local-redlines.json` (by exact or SHA-256 token).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_REDLINES_FILE = REPO_ROOT / ".local-redlines.json"

FORBIDDEN_PATH_PATTERNS = (
    re.compile(r"(^|/)\.local-", re.IGNORECASE),
    re.compile(r"\.local\.(json|ya?ml|md|txt)$", re.IGNORECASE),
    re.compile(r"^(runtime|home|data|logs|temp|tmp)/", re.IGNORECASE),
    re.compile(r"(^|/)cmd_config\.json$", re.IGNORECASE),
    re.compile(r"^config/(settings|framework)\.json$", re.IGNORECASE),
    re.compile(r"^config/persona\.md$", re.IGNORECASE),
    re.compile(r"\.(db|db-wal|db-shm|sqlite|sqlite3|bak|backup|pid|log|glb|key|pem|secret)$", re.IGNORECASE),
    re.compile(r"\.bak[-_.]", re.IGNORECASE),
    re.compile(r"(^|/)(_?backup[-_]|profile/|runtime-verified/)", re.IGNORECASE),
    re.compile(r"(cookie|cookies|qrcode)", re.IGNORECASE),
)

SECRET_CONTENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI/DeepSeek/SiliconFlow API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("ModelScope token", re.compile(r"\bms-[0-9a-fA-F-]{24,}\b")),
    ("Bilibili session cookie", re.compile(r"(?i)\b(?:SESSDATA|bili_jct)\s*[=:]\s*[\"']?[A-Za-z0-9%._-]{10,}")),
    ("PEM private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Hardcoded Windows user path", re.compile(r"(?i)\bc:[\\/]+users[\\/]+[a-z0-9_.-]+")),
    ("Hardcoded local drive path", re.compile(r"(?i)\b[defg]:[\\/]+[^\s\"'`<>|]{2,}")),
    ("Hardcoded C:\\Tools path", re.compile(r"(?i)\bc:[\\/]+tools[\\/]+")),
)

BINARY_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".webm", ".wav", ".mp3",
    ".mp4", ".woff", ".woff2", ".ttf", ".otf", ".zip", ".gz", ".pyc",
})

WORD_SPLIT_RE = re.compile(r"[A-Za-z0-9_@\u4e00-\u9fff]{2,}")


def load_local_redlines() -> tuple[list[tuple[str, str]], dict[str, str]]:
    """Load gitignored local maintainer fingerprints (never committed to git)."""
    if not LOCAL_REDLINES_FILE.is_file():
        return [], {}
    data = json.loads(LOCAL_REDLINES_FILE.read_text(encoding="utf-8"))
    literals: list[tuple[str, str]] = []
    for entry in data.get("exact_literals", []):
        val = str(entry.get("value", ""))
        label = str(entry.get("label", "local_redline"))
        if len(val) >= 2:
            literals.append((label, val))
    sha_map: dict[str, str] = {}
    for entry in data.get("sha256_tokens", []):
        digest = str(entry.get("sha256", "")).lower()
        label = str(entry.get("label", "local_token_hash"))
        if len(digest) == 64:
            sha_map[digest] = label
    return literals, sha_map


def iter_staged_files(repo: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotepath=false", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out: list[Path] = []
    for line in proc.stdout.splitlines():
        rel = line.strip()
        if rel:
            out.append(repo / rel)
    return out


def iter_all_repo_files(repo: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotepath=false", "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out: list[Path] = []
    for line in proc.stdout.splitlines():
        rel = line.strip()
        if rel and (repo / rel).is_file():
            out.append(repo / rel)
    return out


def scan_files(files: Iterable[Path], repo: Path) -> list[str]:
    violations: list[str] = []
    literals, sha_tokens = load_local_redlines()

    for path in files:
        resolved = path.resolve()
        try:
            rel_posix = resolved.relative_to(repo.resolve()).as_posix()
        except ValueError:
            rel_posix = resolved.name

        for pat in FORBIDDEN_PATH_PATTERNS:
            if pat.search(rel_posix):
                violations.append(f"[FORBIDDEN_PATH] {rel_posix} matched rule {pat.pattern!r}")
                break

        if rel_posix.lower().endswith(".jsonl"):
            size = resolved.stat().st_size if resolved.exists() else 0
            if not rel_posix.startswith("home_template/") or size > 256:
                violations.append(f"[FORBIDDEN_JSONL] {rel_posix} (size={size}B; only empty home_template/*.jsonl allowed)")
                continue

        if not resolved.is_file() or resolved.suffix.lower() in BINARY_SUFFIXES:
            continue

        raw = resolved.read_bytes()
        if b"\x00" in raw[:4096]:
            continue
        text = raw.decode("utf-8", errors="replace")

        for line_no, line in enumerate(text.splitlines(), 1):
            for label, cregex in SECRET_CONTENT_PATTERNS:
                if cregex.search(line):
                    violations.append(f"[SECRET_OR_PATH] {rel_posix}:L{line_no} -> {label}")
            for label, needle in literals:
                if needle in line:
                    violations.append(f"[LOCAL_REDLINE] {rel_posix}:L{line_no} -> matched protected {label}")
            if sha_tokens:
                for tok in WORD_SPLIT_RE.findall(line):
                    digest = hashlib.sha256(tok.encode("utf-8")).hexdigest()
                    if digest in sha_tokens:
                        violations.append(
                            f"[LOCAL_TOKEN_HASH] {rel_posix}:L{line_no} -> matched protected {sha_tokens[digest]}"
                        )

    return violations


def install_pre_commit_hook(repo: Path) -> None:
    hooks_dir = repo / ".git" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"
    hook_script = (
        "#!/bin/sh\n"
        "# Auto-installed by scripts/privacy_gate.py\n"
        "if command -v python >/dev/null 2>&1; then\n"
        "  PY=python\n"
        "elif command -v python3 >/dev/null 2>&1; then\n"
        "  PY=python3\n"
        "else\n"
        "  echo '[privacy_gate] ERROR: python interpreter not found in PATH.' >&2\n"
        "  exit 1\n"
        "fi\n"
        "exec \"$PY\" scripts/privacy_gate.py --staged\n"
    )
    hook_path.write_bytes(hook_script.encode("utf-8"))
    print(f"Installed Git pre-commit hook at {hook_path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run living-pet privacy and credential redline gate.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="Scan staged files in git index.")
    group.add_argument("--all", action="store_true", help="Scan all tracked and unignored files in repository.")
    group.add_argument("--files", nargs="+", type=Path, help="Scan explicit file paths (for isolated self-tests).")
    parser.add_argument("--install-hook", action="store_true", help="Install .git/hooks/pre-commit.")
    args = parser.parse_args(argv)

    if args.install_hook:
        install_pre_commit_hook(REPO_ROOT)
        if not (args.staged or args.all or args.files):
            return 0

    if args.files:
        targets = args.files
    elif args.staged:
        targets = iter_staged_files(REPO_ROOT)
    else:
        targets = iter_all_repo_files(REPO_ROOT)

    violations = scan_files(targets, REPO_ROOT)
    if violations:
        print(f"[PRIVACY GATE BLOCKED] Found {len(violations)} violation(s):", file=sys.stderr)
        for item in violations[:50]:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print(f"[PRIVACY GATE PASS] Scanned {len(targets)} file(s) with 0 violations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
