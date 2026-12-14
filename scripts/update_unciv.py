#!/usr/bin/env python3
"""Move the port to another Unciv tag and rewrite unciv.lock.json.

    python scripts/update_unciv.py --latest
    python scripts/update_unciv.py --version 5.0.4

The dependency fingerprint is the gate that makes small releases automatic: if
gdx, Kotlin, the Gradle wrapper or another link-time dependency moved, the
checkout is rolled back and the lock is left untouched until someone re-runs
with --allow-dep-change. If only game code moved, the lock updates and CI does
the rest.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from unciv_lock import (DEFAULT_LOCK, ROOT, LockError, diff_deps,
                        ensure_lock_matches, ensure_repo, fingerprint, head,
                        latest_tag, load_lock, remote_tags, save_lock,
                        switch_version)


def _recent(tags: dict[str, str], n: int = 8) -> str:
    def key(t: str):
        parts = t.split(".")
        return tuple(int(x) if x.isdigit() else -1 for x in parts)
    return ", ".join(sorted(tags, key=key, reverse=True)[:n])


def _restore(repo: Path, lock, commit: str) -> None:
    switch_version(repo, lock.tag, commit, lock.patch)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", metavar="TAG",
                    help="upstream tag, e.g. 5.0.4")
    ap.add_argument("--latest", action="store_true",
                    help="use the highest x.y.z tag on origin")
    ap.add_argument("--commit",
                    help="assert the expected full commit for --version")
    ap.add_argument("--allow-dep-change", action="store_true",
                    help="accept a changed dependency fingerprint")
    ap.add_argument("--check", action="store_true",
                    help="verify the checkout against the lock, change nothing")
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--unciv-dir", type=Path, default=ROOT / "unciv")
    args = ap.parse_args(argv)

    repo = args.unciv_dir.resolve()
    try:
        lock = load_lock(args.lock)
        ensure_repo(repo)

        if args.check:
            ensure_lock_matches(repo, lock)
            print(f"  unciv {lock.version} at {lock.commit[:12]}, lock verified")
            return 0

        if not args.version and not args.latest:
            raise SystemExit("pass --version TAG, --latest, or --check")
        if args.version and args.latest:
            raise SystemExit("--version and --latest are mutually exclusive")

        if args.latest:
            tag = latest_tag(repo)
            print(f"  latest upstream tag   {tag}")
        else:
            tag = args.version.strip()
            tags = remote_tags(repo)
            if tag not in tags:
                raise LockError(f"no upstream tag {tag!r}; recent tags: {_recent(tags)}")
            commit = tags[tag]
            if args.commit and args.commit != commit:
                raise LockError(f"tag {tag} is {commit}, not --commit {args.commit}")

        tags = remote_tags(repo)
        commit = tags.get(tag)
        if commit is None:
            raise LockError(f"cannot resolve tag {tag!r} on origin")
        if args.commit and commit != args.commit:
            raise LockError(f"tag {tag} is {commit}, not --commit {args.commit}")

        if commit == lock.commit:
            new_deps = fingerprint(repo)
            changed = diff_deps(lock.deps, new_deps)
            if changed and not args.allow_dep_change:
                print("  dependency fingerprint differs from the lock:", file=sys.stderr)
                for key, old, new in changed:
                    print(f"    {key:<12} {old} -> {new}", file=sys.stderr)
                print("  re-run with --allow-dep-change after reviewing", file=sys.stderr)
                return 1
            if changed:
                lock = replace(lock, deps=new_deps)
                save_lock(lock)
                print("  lock deps             refreshed")
            ensure_lock_matches(repo, lock)
            print(f"  unciv                 already at {lock.version}")
            return 0

        previous = head(repo)
        print(f"  switching             {previous[:12]} -> {commit[:12]} ({tag})")
        switch_version(repo, tag, commit, lock.patch)

        new_deps = fingerprint(repo)
        changed = diff_deps(lock.deps, new_deps)
        if changed and not args.allow_dep_change:
            print("  dependency fingerprint changed; rolling back:", file=sys.stderr)
            for key, old, new in changed:
                print(f"    {key:<12} {old} -> {new}", file=sys.stderr)
            _restore(repo, lock, previous)
            print("  unciv                 restored", file=sys.stderr)
            print("  inspect the diff, then re-run with --allow-dep-change", file=sys.stderr)
            return 1

        updated = replace(lock, version=tag.lstrip("v"), tag=tag,
                          commit=commit, deps=new_deps)
        save_lock(updated)
        ensure_lock_matches(repo, updated)

        print(f"  lock                  {lock.version} -> {updated.version}")
        if changed:
            print("  dependency changes accepted:")
            for key, old, new in changed:
                print(f"    {key:<12} {old} -> {new}")
        print("\n  next: review, then commit unciv.lock.json and the unciv gitlink")
    except LockError as e:
        print(f" !! {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
