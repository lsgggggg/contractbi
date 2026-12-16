#!/usr/bin/env python3
"""Reject internal identifiers and private filesystem references in release sources."""
from pathlib import Path
import os
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BLOCKED = re.compile(
    r"\b(?:OB" r"-E0[0-6]?|E0[0-6]" r"-C\d+|D" r"12|P1" r"Receipt|ADR" r"-00\d)\b"
    r"|(?i:\bE0[0-6](?=[./_-]))"
    r"|\bC" r"0(?=\b|_)"
    r"|/" r"Volumes/|/" r"Users/"
    r"|internal " r"placeholder name",
)
IGNORED = {
    ".git", ".venv", "node_modules", "__pycache__", ".pytest_cache",
    "dist", "test-results", "playwright-report", "coverage", "undefined",
}
BINARY_SUFFIXES = {".png", ".gif", ".jpg", ".jpeg", ".webp", ".ico", ".woff", ".woff2"}


def files():
    # A checkout can sit inside a separate working tree before its first commit.
    repo = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ROOT,
                          text=True, capture_output=True)
    if repo.returncode == 0 and Path(repo.stdout.strip()).resolve() == ROOT:
        paths = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
        )
        return sorted({ROOT / name.decode() for name in paths.split(b"\0") if name})
    paths = []
    for directory, subdirs, names in os.walk(ROOT):
        subdirs[:] = [name for name in subdirs if name not in IGNORED]
        paths.extend(Path(directory) / name for name in names)
        paths.extend(Path(directory) / name for name in subdirs if (Path(directory) / name).is_symlink())
    return sorted(paths)


def main():
    scanned = hits = 0
    for path in files():
        scanned += 1
        relative = path.relative_to(ROOT).as_posix()
        if BLOCKED.search(relative) or path.is_symlink():
            print(f"{relative}: blocked release path")
            hits += 1
        if not path.is_file() or path.is_symlink() or path.suffix.lower() in BINARY_SUFFIXES:
            continue
        for number, line in enumerate(path.read_bytes().decode("utf-8", errors="replace").splitlines(), 1):
            count = len(BLOCKED.findall(line))
            if count:
                print(f"{relative}:{number}: {count} match(es)")
                hits += count
    print(f"Scanned {scanned} files. Blocked matches: {hits}")
    return int(hits != 0)


if __name__ == "__main__":
    raise SystemExit(main())
