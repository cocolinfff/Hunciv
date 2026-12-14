#!/usr/bin/env python3
"""Drive a real arm64 device over hdc: install, launch, capture, pull the evidence.

Everything here exists because the failure modes of this port are not visible in
the UI. The bootstrap can die inside JNI_CreateJavaVM without a Java stack, a
hilog line, or an exit code -- so the harness has to collect three separate
channels and keep them together:

  hilog        the ArkTS stages and the native SDL_Log mirror (tag ArkLauncherPro)
  stdout.log   the JVM's and the game's own output, in the app sandbox
  crash.txt    the bootstrap's signal handler, written before it re-raises

The sandbox path the app sees (/data/storage/el2/base/files) is not the path hdc
sees. From the shell it is /data/app/el2/100/base/<bundle>/files -- hence DATA_DIR.
"""

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HDC = ROOT / "sdk" / "ohos" / "23" / "toolchains" / "hdc.exe"
OUT = ROOT / "build" / "device"

BUNDLE = "com.unciv.harmonyos"
ABILITY = "GameAbility"
DATA_DIR = f"/data/app/el2/100/base/{BUNDLE}/files"
SIGNED_HAP = ROOT / "host" / "entry" / "build" / "default" / "outputs" / "default" / "entry-default-signed.hap"

# ArkLauncherPro is the native mirror, SDL/STARTUP is SDL's own boot logging,
# GameAbility and Exit are the ArkTS side. Anything else is the rest of the OS.
OUR_TAGS = ("ArkLauncherPro", "SDL/STARTUP", "GameAbility", "Exit", "FileBridge")
EVIDENCE = ("crash.txt", "stderr.log", "stdout.log",
            "crash.txt.prev", "stderr.log.prev", "stdout.log.prev")


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def hdc(*args: str, check: bool = True) -> str:
    p = subprocess.run([str(HDC), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if check and p.returncode != 0:
        print(out)
        fail(f"hdc {' '.join(args)} exited {p.returncode}")
    return out


def need_device() -> None:
    if not HDC.exists():
        fail(f"hdc not found at {HDC}")
    targets = hdc("list", "targets").strip()
    if not targets or "[Empty]" in targets:
        fail("no device -- enable developer mode and USB debugging, then check 'hdc list targets'")


def cmd_info(_: argparse.Namespace) -> None:
    need_device()
    for label, args in [
        ("udid", ("shell", "bm", "get", "--udid")),
        ("deviceType", ("shell", "param", "get", "const.product.devicetype")),
        ("apiVersion", ("shell", "param", "get", "const.ohos.apiversion")),
        ("osVersion", ("shell", "param", "get", "const.ohos.fullname")),
        ("abi", ("shell", "param", "get", "const.product.cpu.abilist")),
    ]:
        print(f"  {label:12} {hdc(*args, check=False).strip()}")


def cmd_install(args: argparse.Namespace) -> None:
    need_device()
    hap = args.hap
    if not hap.exists():
        fail(f"{hap} missing -- run scripts/sign_hap.py")
    print(f"  installing {hap.name} ({hap.stat().st_size / 1e6:.1f} MB)")
    out = hdc("install", "-r", str(hap))
    print(out.strip())
    if "success" not in out.lower():
        fail("install did not report success")


def cmd_launch(args: argparse.Namespace) -> None:
    need_device()
    argv = ["shell", "aa", "start", "-a", ABILITY, "-b", BUNDLE]
    # want.parameters, read by GameAbility.buildPlan(). --pb is the boolean form.
    for key, val in [("mobile", args.mobile), ("devNogame", args.nogame),
                     ("devNoexec", args.noexec), ("devLog", args.devlog)]:
        if val is not None:
            argv += ["--pb", key, "true" if val else "false"]
    for i, opt in enumerate(args.jvm_opts.split()[:32]):
        # aa treats a leading '-' as its own option; GameAbility puts it back.
        argv += ["--ps", f"jvmOpt{i}", opt.lstrip("-")]
    print(f"  $ hdc {' '.join(argv)}")
    print(hdc(*argv).strip())


def cmd_stop(_: argparse.Namespace) -> None:
    need_device()
    print(hdc("shell", "aa", "force-stop", BUNDLE, check=False).strip() or "  stopped")


def cmd_logs(args: argparse.Namespace) -> None:
    need_device()
    OUT.mkdir(parents=True, exist_ok=True)
    raw = OUT / f"hilog-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    print(f"  capturing to {raw}")
    print("  (Ctrl-C to stop; the file keeps everything, the console is filtered)")

    pat = re.compile("|".join(re.escape(t) for t in OUR_TAGS))
    deadline = time.time() + args.seconds if args.seconds else None
    with raw.open("w", encoding="utf-8") as fh:
        proc = subprocess.Popen([str(HDC), "hilog"], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", bufsize=1)
        try:
            for line in proc.stdout:
                fh.write(line)
                fh.flush()
                if args.all or pat.search(line):
                    sys.stdout.write(line)
                if deadline and time.time() > deadline:
                    break
        except KeyboardInterrupt:
            pass
        finally:
            proc.terminate()
    print(f"\n  {raw}")


def cmd_pull(args: argparse.Namespace) -> None:
    need_device()
    OUT.mkdir(parents=True, exist_ok=True)
    remote_dir = args.data_dir
    got = 0
    for name in EVIDENCE:
        local = OUT / name
        out = hdc("file", "recv", f"{remote_dir}/{name}", str(local), check=False)
        if local.exists() and local.stat().st_size > 0:
            print(f"  {name:20} {local.stat().st_size:>10,} bytes")
            got += 1
        elif args.verbose:
            print(f"  {name:20} -- {out.strip().splitlines()[-1] if out.strip() else 'absent'}")
    if not got:
        print(f"  nothing under {remote_dir}")
        print("  the app may never have reached redirect_io(); check 'hdc shell ls "
              f"/data/app/el2/100/base/{BUNDLE}'")
    else:
        print(f"\n  {OUT}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="device type, API level, ABI, UDID").set_defaults(fn=cmd_info)

    p = sub.add_parser("install", help="hdc install -r the signed HAP")
    p.add_argument("--hap", type=Path, default=SIGNED_HAP)
    p.set_defaults(fn=cmd_install)

    p = sub.add_parser("launch", help="aa start, optionally with dev flags")
    p.add_argument("--mobile", dest="mobile", action="store_true", default=None,
                   help="tablet touch controls instead of keyboard/mouse")
    p.add_argument("--pc", dest="mobile", action="store_false")
    p.add_argument("--nogame", action="store_true", default=None,
                   help="stop after the JVM is up, do not enter the game")
    p.add_argument("--noexec", action="store_true", default=None,
                   help="force -Xint regardless of the RWX probe")
    p.add_argument("--devlog", action="store_true", default=None,
                   help="verbose hilog mirror (INFO+) and per-event input logs")
    p.add_argument("--jvm-opts", default="", metavar="OPTS",
                   help="space-separated JVM options appended to the plan")
    p.set_defaults(fn=cmd_launch)

    sub.add_parser("stop", help="aa force-stop").set_defaults(fn=cmd_stop)

    p = sub.add_parser("logs", help="stream hilog, keep the raw capture")
    p.add_argument("--seconds", type=int, default=0, help="0 = until Ctrl-C")
    p.add_argument("--all", action="store_true", help="do not filter the console")
    p.set_defaults(fn=cmd_logs)

    p = sub.add_parser("pull", help="fetch stdout/stderr/crash logs from the sandbox")
    p.add_argument("--data-dir", default=DATA_DIR)
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(fn=cmd_pull)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()