#!/usr/bin/env python3
"""Pure-Python patch manager for AstrBot 4.29.1 compatibility patches.

Applies, verifies, checks status, and cleanly reverts unified diffs listed in
`core/patches/astrbot-4.29.1/manifest.json` without requiring external GNU `patch`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATCH_DIR = REPO_ROOT / "core" / "patches" / "astrbot-4.29.1"
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def sha256_lf(text: str) -> str:
    normalized = text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def detect_site_packages() -> Path:
    spec = importlib.util.find_spec("astrbot")
    if spec and spec.submodule_search_locations:
        astrbot_pkg = Path(list(spec.submodule_search_locations)[0]).resolve()
        return astrbot_pkg.parent
    raise RuntimeError("Could not locate installed 'astrbot' package; pass --site-packages explicitly.")


def parse_unified_hunks(patch_text: str) -> list[tuple[int, int, list[str]]]:
    lines = patch_text.replace("\r\n", "\n").splitlines(keepends=True)
    hunks: list[tuple[int, int, list[str]]] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if line.startswith(("#", "--- ", "+++ ")):
            idx += 1
            continue
        match = HUNK_HEADER_RE.match(line)
        if not match:
            if not line.strip():
                idx += 1
                continue
            raise ValueError(f"Unexpected line outside hunk at L{idx + 1}: {line!r}")
        orig_start = int(match.group(1))
        new_start = int(match.group(3))
        idx += 1
        body: list[str] = []
        while idx < len(lines) and not HUNK_HEADER_RE.match(lines[idx]):
            if lines[idx].startswith(("--- ", "+++ ")):
                break
            body.append(lines[idx])
            idx += 1
        hunks.append((orig_start, new_start, body))
    return hunks


def apply_unified_patch(source_text: str, patch_text: str, *, reverse: bool = False) -> str:
    src_lines = source_text.replace("\r\n", "\n").splitlines(keepends=True)
    hunks = parse_unified_hunks(patch_text)
    out: list[str] = []
    cursor = 0

    for orig_start, new_start, body in hunks:
        anchor = (new_start if reverse else orig_start) - 1
        if anchor < 0:
            anchor = 0
        if anchor < cursor or anchor > len(src_lines):
            raise ValueError(f"Hunk anchor {anchor + 1} out of bounds (cursor={cursor + 1}, len={len(src_lines)})")
        out.extend(src_lines[cursor:anchor])
        cursor = anchor

        for raw in body:
            if raw.startswith("\\"):
                if out and out[-1].endswith("\n"):
                    out[-1] = out[-1][:-1]
                continue
            prefix = raw[0]
            content = raw[1:]
            if reverse:
                if prefix == "+":
                    prefix = "-"
                elif prefix == "-":
                    prefix = "+"

            if prefix == " ":
                if cursor >= len(src_lines) or src_lines[cursor] != content:
                    actual = src_lines[cursor] if cursor < len(src_lines) else "<EOF>"
                    raise ValueError(f"Context mismatch at source L{cursor + 1}: expected {content!r}, got {actual!r}")
                out.append(content)
                cursor += 1
            elif prefix == "-":
                if cursor >= len(src_lines) or src_lines[cursor] != content:
                    actual = src_lines[cursor] if cursor < len(src_lines) else "<EOF>"
                    raise ValueError(f"Delete mismatch at source L{cursor + 1}: expected {content!r}, got {actual!r}")
                cursor += 1
            elif prefix == "+":
                out.append(content)
            else:
                raise ValueError(f"Unsupported diff prefix {prefix!r}")

    out.extend(src_lines[cursor:])
    return "".join(out)


def load_manifest(patch_dir: Path) -> dict[str, Any]:
    manifest_path = patch_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Patch manifest not found: {manifest_path}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def inspect_status(site_packages: Path, patch_dir: Path) -> list[dict[str, str]]:
    manifest = load_manifest(patch_dir)
    results: list[dict[str, str]] = []
    for item in manifest["patches"]:
        target_path = site_packages / item["target"]
        if not target_path.is_file():
            state = "MISSING"
            current_sha = ""
        else:
            text = target_path.read_bytes().decode("utf-8")
            current_sha = sha256_lf(text)
            if current_sha == item["patched_sha256_lf"]:
                state = "APPLIED"
            elif current_sha == item["original_sha256_lf"]:
                state = "CLEAN"
            else:
                state = "MODIFIED_UNKNOWN"
        results.append({
            "patch_file": item["patch_file"],
            "target": item["target"],
            "state": state,
            "sha256": current_sha,
        })
    return results


def apply_all(site_packages: Path, patch_dir: Path, *, dry_run: bool = False) -> int:
    manifest = load_manifest(patch_dir)
    backup_root = site_packages / ".living_pet_patch_backups"
    applied_count = 0
    skipped_count = 0

    for item in manifest["patches"]:
        target_rel = item["target"]
        target_path = site_packages / target_rel
        patch_path = patch_dir / item["patch_file"]
        if not target_path.is_file():
            raise FileNotFoundError(f"Target file missing: {target_path}")

        current_text = target_path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        current_sha = sha256_lf(current_text)

        if current_sha == item["patched_sha256_lf"]:
            print(f"[SKIP] {item['patch_file']} already applied ({target_rel})")
            skipped_count += 1
            continue
        if current_sha != item["original_sha256_lf"]:
            raise RuntimeError(
                f"Refusing to patch {target_rel}: unexpected SHA-256 {current_sha[:12]} "
                f"(expected clean {item['original_sha256_lf'][:12]})"
            )

        patch_text = patch_path.read_text(encoding="utf-8")
        patched_text = apply_unified_patch(current_text, patch_text, reverse=False)
        patched_sha = sha256_lf(patched_text)
        if patched_sha != item["patched_sha256_lf"]:
            raise RuntimeError(
                f"Patched hash mismatch for {target_rel}: got {patched_sha[:12]}, "
                f"expected {item['patched_sha256_lf'][:12]}"
            )
        compile(patched_text, str(target_path), "exec")

        if not dry_run:
            backup_file = backup_root / target_rel
            backup_file.parent.mkdir(parents=True, exist_ok=True)
            if not backup_file.exists():
                shutil.copy2(target_path, backup_file)
            tmp_path = target_path.with_suffix(target_path.suffix + ".patching")
            tmp_path.write_bytes(patched_text.encode("utf-8"))
            tmp_path.replace(target_path)
        print(f"[{'DRY-APPLY' if dry_run else 'APPLIED'}] {item['patch_file']} -> {target_rel}")
        applied_count += 1

    print(f"Summary: applied={applied_count}, already_applied={skipped_count}, total={len(manifest['patches'])}")
    return 0


def revert_all(site_packages: Path, patch_dir: Path) -> int:
    manifest = load_manifest(patch_dir)
    backup_root = site_packages / ".living_pet_patch_backups"
    reverted_count = 0
    clean_count = 0

    for item in reversed(manifest["patches"]):
        target_rel = item["target"]
        target_path = site_packages / target_rel
        patch_path = patch_dir / item["patch_file"]
        if not target_path.is_file():
            raise FileNotFoundError(f"Target file missing: {target_path}")

        current_text = target_path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        current_sha = sha256_lf(current_text)
        if current_sha == item["original_sha256_lf"]:
            print(f"[SKIP] {target_rel} is already clean")
            clean_count += 1
            continue
        if current_sha != item["patched_sha256_lf"]:
            raise RuntimeError(
                f"Refusing to revert {target_rel}: unknown SHA-256 {current_sha[:12]}"
            )

        backup_file = backup_root / target_rel
        if backup_file.is_file():
            restored_bytes = backup_file.read_bytes()
            restored_text = restored_bytes.decode("utf-8").replace("\r\n", "\n")
        else:
            patch_text = patch_path.read_text(encoding="utf-8")
            restored_text = apply_unified_patch(current_text, patch_text, reverse=True)
            restored_bytes = restored_text.encode("utf-8")

        if sha256_lf(restored_text) != item["original_sha256_lf"]:
            raise RuntimeError(f"Restored hash verification failed for {target_rel}")

        tmp_path = target_path.with_suffix(target_path.suffix + ".reverting")
        tmp_path.write_bytes(restored_bytes)
        tmp_path.replace(target_path)
        if backup_file.is_file():
            backup_file.unlink()
        print(f"[REVERTED] {target_rel}")
        reverted_count += 1

    if backup_root.exists() and not any(p.is_file() for p in backup_root.rglob("*")):
        shutil.rmtree(backup_root, ignore_errors=True)

    print(f"Summary: reverted={reverted_count}, already_clean={clean_count}, total={len(manifest['patches'])}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage AstrBot 4.29.1 patches for living-pet.")
    parser.add_argument("action", choices=("status", "apply", "revert"), help="Operation to run.")
    parser.add_argument("--site-packages", type=Path, default=None, help="Path to target site-packages.")
    parser.add_argument("--patch-dir", type=Path, default=DEFAULT_PATCH_DIR, help="Directory with manifest.json.")
    parser.add_argument("--dry-run", action="store_true", help="Validate apply without writing files.")
    args = parser.parse_args(argv)

    site_packages = args.site_packages.resolve() if args.site_packages else detect_site_packages()
    patch_dir = args.patch_dir.resolve()

    if args.action == "status":
        rows = inspect_status(site_packages, patch_dir)
        for row in rows:
            print(f"[{row['state']:16s}] {row['patch_file']} ({row['target']}) sha256={row['sha256'][:12]}")
        return 0
    if args.action == "apply":
        return apply_all(site_packages, patch_dir, dry_run=args.dry_run)
    if args.action == "revert":
        return revert_all(site_packages, patch_dir)
    return 1


if __name__ == "__main__":
    sys.exit(main())
