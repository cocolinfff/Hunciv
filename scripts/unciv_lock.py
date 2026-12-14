#!/usr/bin/env python3
"""Read unciv.lock.json and keep the submodule at exactly that commit.

The lock is the single source of truth for which Unciv version this port is
built from. The submodule gitlink is only a cache: CI and local builds both
call sync_worktree(), so a clone whose gitlink lags behind the lock still
builds the version the lock names.

The six dependency versions that decide whether a new Unciv release is a
"dependency-unchanged" drop are fingerprinted here. If one moves, update_unciv
refuses to write the lock until a human confirms it with --allow-dep-change.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOCK = ROOT / "unciv.lock.json"
DEFAULT_PATCH = "patches/unciv-harmonyos.patch"

# Everything the harmonyos module links against, plus the build toolchain that
# has to agree with it. Test-only and Android-only entries are deliberately not
# here: a junit bump should not stop an otherwise automatic rebuild.
CRITICAL_VERSIONS = (
    "agp", "kotlin", "coroutines", "gdx", "ktor", "jna",
    "logback", "clikt", "purity",
)

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
GRADLE_RE = re.compile(r"gradle-([0-9][0-9A-Za-z.\-]*?)-bin\.zip")


class LockError(RuntimeError):
    pass


@dataclass(frozen=True)
class Lock:
    path: Path
    version: str
    tag: str
    commit: str
    patch: Path
    deps: dict[str, str]

    @property
    def root(self) -> Path:
        return self.path.parent


def load_lock(path: Path = DEFAULT_LOCK) -> Lock:
    path = path.resolve()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise LockError(f"{path} is missing") from e
    except json.JSONDecodeError as e:
        raise LockError(f"{path} is not valid JSON: {e}") from e

    missing = [k for k in ("version", "tag", "commit", "deps") if k not in raw]
    if missing:
        raise LockError(f"{path}: missing {', '.join(missing)}")
    if not SHA_RE.match(str(raw["commit"])):
        raise LockError(f"{path}: commit must be a full 40-character sha")
    if not isinstance(raw["deps"], dict):
        raise LockError(f"{path}: deps must be an object")

    patch = path.parent / raw.get("patch", DEFAULT_PATCH)
    if not patch.is_file():
        raise LockError(f"{path}: patch {patch} does not exist")
    return Lock(path, str(raw["version"]), str(raw["tag"]), str(raw["commit"]),
                patch, {str(k): str(v) for k, v in raw["deps"].items()})


def save_lock(lock: Lock) -> None:
    data = {
        "schema": 1,
        "version": lock.version,
        "tag": lock.tag,
        "commit": lock.commit,
        "patch": lock.patch.relative_to(lock.root).as_posix(),
        "deps": lock.deps,
    }
    lock.path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if check and p.returncode:
        detail = (p.stderr or p.stdout).strip()
        raise LockError(f"git {' '.join(args)} failed ({p.returncode}) in {repo}: {detail}")
    return p


def git_out(repo: Path, *args: str) -> str:
    return git(repo, *args).stdout.strip()


def ensure_repo(repo: Path) -> None:
    if not (repo / ".git").exists():
        raise LockError(f"{repo} is not a git checkout -- run "
                        f"'git submodule update --init --recursive'")


def head(repo: Path) -> str:
    return git_out(repo, "rev-parse", "HEAD")


def status_paths(repo: Path) -> list[str]:
    # -uall keeps Gradle outputs as individual files instead of collapsing
    # harmonyos/ into one untracked entry we cannot classify.
    out = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    parts = out.split("\0")
    paths: list[str] = []
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        if "R" in code or "C" in code:
            i += 1  # the destination path follows the source path
        paths.append(path)
    return paths


def fingerprint(repo: Path) -> dict[str, str]:
    toml_path = repo / "gradle" / "libs.versions.toml"
    wrapper = repo / "gradle" / "wrapper" / "gradle-wrapper.properties"
    try:
        versions = tomllib.loads(toml_path.read_text(encoding="utf-8")).get("versions", {})
    except FileNotFoundError as e:
        raise LockError(f"{toml_path} is missing") from e

    fp: dict[str, str] = {}
    for key in CRITICAL_VERSIONS:
        value = versions.get(key)
        if value is None:
            raise LockError(f"{toml_path} has no [versions].{key}")
        fp[key] = str(value)

    try:
        text = wrapper.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise LockError(f"{wrapper} is missing") from e
    m = GRADLE_RE.search(text)
    if not m:
        raise LockError(f"cannot read the Gradle version from {wrapper}")
    fp["gradle"] = m.group(1)
    return fp


def diff_deps(old: dict[str, str], new: dict[str, str]) -> list[tuple[str, str, str]]:
    keys = sorted(set(old) | set(new))
    return [(k, old.get(k, "-"), new.get(k, "-")) for k in keys if old.get(k) != new.get(k)]


def patch_targets(patch: Path) -> set[str]:
    targets: set[str] = set()
    for line in patch.read_text(encoding="utf-8").splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            if len(parts) == 4 and parts[3].startswith("b/"):
                targets.add(parts[3][2:])
    return targets


def patch_new_files(patch: Path) -> set[str]:
    new: set[str] = set()
    is_new = False
    for line in patch.read_text(encoding="utf-8").splitlines():
        if line.startswith("diff --git "):
            is_new = False
        elif line.startswith("new file mode"):
            is_new = True
        elif is_new and line.startswith("+++ b/"):
            new.add(line[6:])
    return new


def _expected_status(path: str, targets: set[str]) -> bool:
    p = path.rstrip("/")
    return p in targets or any(t.startswith(p + "/") for t in targets)


def is_build_artifact(path: str) -> bool:
    """Gradle outputs under any build/ directory are regenerated, not user edits.

    The injected harmonyos module is built inside unciv/, and Unciv's .gitignore
    does not cover harmonyos/build. Those files survive a reverse patch and must
    not look like conflicting work.
    """
    return "build" in path.rstrip("/").split("/")[:-1]


def patch_applied(repo: Path, patch: Path) -> bool:
    return git(repo, "apply", "-R", "--check", str(patch), check=False).returncode == 0


def _reverse_patch(repo: Path, patch: Path) -> None:
    """Undo the patch in the worktree and the index.

    apply_patch uses --3way, which stages what it applies, so a plain
    'git apply -R' would leave staged additions behind (status AD) even though
    the worktree looks restored. Try the index-aware reverse first; fall back
    for checkouts where the patch was applied without touching the index.
    """
    p = git(repo, "apply", "-R", "--index", str(patch), check=False)
    if p.returncode == 0:
        return
    git(repo, "apply", "-R", str(patch))
    git(repo, "reset", "-q", "--", *sorted(patch_targets(patch)))


def prepare_clean(repo: Path, patch: Path) -> None:
    """Remove exactly the patch, refusing to touch anything else.

    The normal worktree is dirty by design: two gradle files and the untracked
    harmonyos/ module. Reverse-applying the patch is the test that the dirt is
    still only the patch. Build outputs under harmonyos/build are left alone:
    they are regenerated and git does not track them.
    """
    dirty = [p for p in status_paths(repo) if not is_build_artifact(p)]
    if not dirty:
        return
    if not patch_applied(repo, patch):
        raise LockError(
            "unciv/ is dirty, but it no longer matches the patch, so it cannot "
            "be restored automatically. Inspect and clean it first:\n  "
            + "\n  ".join(dirty))
    _reverse_patch(repo, patch)
    left = [p for p in status_paths(repo) if not is_build_artifact(p)]
    if left:
        raise LockError("unexpected changes remain after reversing the patch:\n  "
                        + "\n  ".join(left))


def apply_patch(repo: Path, patch: Path) -> None:
    targets = patch_targets(patch)
    p = git(repo, "apply", "--3way", "--whitespace=nowarn", str(patch), check=False)
    if p.returncode:
        raise LockError("the harmonyos patch does not apply to this Unciv tree:\n"
                        + (p.stderr or p.stdout).strip())
    unexpected = [x for x in status_paths(repo)
                  if not _expected_status(x, targets) and not is_build_artifact(x)]
    if unexpected:
        raise LockError("the patch touched unexpected paths:\n  " + "\n  ".join(unexpected))


def core_is_clean(repo: Path) -> bool:
    return not git(repo, "status", "--porcelain=v1", "--", "core",
                   check=False).stdout.strip()


def _tag_present(repo: Path, tag: str) -> str | None:
    p = git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}",
            check=False)
    return p.stdout.strip() if p.returncode == 0 else None


def fetch_commit(repo: Path, tag: str, commit: str) -> None:
    probe = git(repo, "cat-file", "-e", f"{commit}^{{commit}}", check=False)
    if probe.returncode == 0:
        return

    if tag and _tag_present(repo, tag) is None:
        git(repo, "fetch", "--depth", "1", "origin",
            f"refs/tags/{tag}:refs/tags/{tag}", check=False)
    if _tag_present(repo, tag) == commit:
        return

    p = git(repo, "fetch", "--depth", "1", "origin", commit, check=False)
    if p.returncode:
        detail = (p.stderr or p.stdout).strip()
        raise LockError(f"cannot fetch Unciv {tag or commit}:\n{detail}")
    if git_out(repo, "rev-parse", f"{commit}^{{commit}}") != commit:
        raise LockError(f"fetched {commit}, but the repository resolved it differently")


def remote_tags(repo: Path) -> dict[str, str]:
    p = git(repo, "ls-remote", "--tags", "origin", "refs/tags/*", check=False)
    if p.returncode:
        raise LockError("cannot list Unciv tags:\n" + (p.stderr or p.stdout).strip())
    tags: dict[str, str] = {}
    for line in p.stdout.splitlines():
        if not line.strip():
            continue
        sha, ref = line.split("\t", 1)
        name = ref.removeprefix("refs/tags/")
        if name.endswith("^{}"):
            tags[name[:-3]] = sha
        else:
            tags.setdefault(name, sha)
    return tags


def latest_tag(repo: Path) -> str:
    tags = remote_tags(repo)
    semver = [(tuple(int(x) for x in SEMVER_RE.fullmatch(t).groups()), t)
              for t in tags if SEMVER_RE.fullmatch(t)]
    if not semver:
        raise LockError("upstream has no numeric x.y.z tags")
    return max(semver)[1]


def switch_version(repo: Path, tag: str, commit: str, patch: Path) -> str:
    """Check out commit and apply the patch; return the commit we came from.

    On any failure the previous checkout is restored, patch included, so a
    failed update leaves the repository exactly as it was.
    """
    ensure_repo(repo)
    previous = head(repo)
    fetch_commit(repo, tag, commit)
    prepare_clean(repo, patch)
    try:
        git(repo, "checkout", "-f", "--detach", commit)
        apply_patch(repo, patch)
        if not core_is_clean(repo):
            raise LockError("core/ is dirty after applying the patch")
    except Exception:
        _restore(repo, previous, patch)
        raise
    return previous


def _restore(repo: Path, commit: str, patch: Path) -> None:
    git(repo, "checkout", "-f", "--detach", commit)
    for rel in patch_new_files(patch):
        target = repo / rel
        if target.is_file():
            target.unlink()
    apply_patch(repo, patch)


def ensure_lock_matches(repo: Path, lock: Lock) -> None:
    errors: list[str] = []
    ensure_repo(repo)
    if head(repo) != lock.commit:
        errors.append(f"submodule HEAD is {head(repo)[:12]}, lock wants {lock.commit[:12]}")
    if not patch_applied(repo, lock.patch):
        errors.append("the harmonyos patch is not applied")
    if not core_is_clean(repo):
        errors.append("core/ has local changes")
    try:
        actual = fingerprint(repo)
    except LockError as e:
        errors.append(str(e))
        actual = {}
    for key, want, got in diff_deps(lock.deps, actual):
        errors.append(f"{key}: lock {want}, tree {got}")
    if errors:
        raise LockError("unciv/ does not match unciv.lock.json:\n  " + "\n  ".join(errors))


def main(argv: list[str] | None = None) -> int:
    # Small helper for humans and CI: print what the lock points at.
    import argparse
    ap = argparse.ArgumentParser(description="inspect unciv.lock.json")
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--unciv-dir", type=Path, default=ROOT / "unciv")
    ap.add_argument("--check", action="store_true", help="also verify the checkout")
    args = ap.parse_args(argv)

    try:
        lock = load_lock(args.lock)
        print(f"Unciv {lock.version}  tag {lock.tag}  {lock.commit}")
        print(f"patch {lock.patch}")
        print("deps " + " ".join(f"{k}={v}" for k, v in lock.deps.items()))
        if args.check:
            ensure_lock_matches(args.unciv_dir.resolve(), lock)
            print("checkout matches the lock")
    except LockError as e:
        print(f" !! {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
