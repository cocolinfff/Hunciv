#!/usr/bin/env python3
"""Make unciv/ match unciv.lock.json: checkout, patch, verify.

Safe to run repeatedly and safe for CI: it never touches a worktree whose dirt
is not exactly the harmonyos patch. If the lock names a newer commit, the
submodule is switched; if it already names it, only the patch is (re)applied.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from unciv_lock import (DEFAULT_LOCK, ROOT, LockError, apply_patch,
                        ensure_lock_matches, ensure_repo, head, is_build_artifact,
                        load_lock, patch_applied, status_paths, switch_version)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--unciv-dir", type=Path, default=ROOT / "unciv")
    args = ap.parse_args(argv)

    repo = args.unciv_dir.resolve()
    try:
        lock = load_lock(args.lock)
        ensure_repo(repo)

        if head(repo) != lock.commit:
            previous = switch_version(repo, lock.tag, lock.commit, lock.patch)
            print(f"  unciv                 {previous[:12]} -> {lock.commit[:12]} ({lock.tag})")
        elif not patch_applied(repo, lock.patch):
            dirty = [p for p in status_paths(repo) if not is_build_artifact(p)]
            if dirty:
                raise LockError("unciv/ is dirty but the patch is not applied:\n  "
                                + "\n  ".join(dirty))
            apply_patch(repo, lock.patch)
            print("  patch                 applied")
        else:
            print(f"  unciv                 {lock.commit[:12]} ({lock.tag})")

        ensure_lock_matches(repo, lock)
        print("  lock                  verified")
    except LockError as e:
        print(f" !! {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
