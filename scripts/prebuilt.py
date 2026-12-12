# SPDX-License-Identifier: MIT
"""Pre-built example programs: manifest of source hashes, the check against the tree, and the local rebuild."""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

DIR = "next/prebuilt"
MANIFEST = "next/prebuilt/sources.sha256"

SOURCES = {
    "hello_c.bin": [
        "next/examples/hello.c",
        "next/lib/speech.asm",
        "next/lib/speech_z88dk.asm",
        "next/lib/speech.h",
        "protocol/joshua_proto.inc",
    ],
    "hello.nex": [
        "next/examples/hello.bas",
        "next/lib/speech.bas",
        "next/lib/speech.asm",
        "protocol/joshua_proto.inc",
    ],
    "game.nex": [
        "next/examples/game.bas",
        "next/lib/speech.bas",
        "next/lib/speech.asm",
        "protocol/joshua_proto.inc",
    ],
}


def digest(path, raw=False):
    """SHA-256 hex of a file; unless raw, every CR byte is removed first."""
    data = Path(path).read_bytes()
    if not raw:
        data = data.replace(b"\r", b"")
    return hashlib.sha256(data).hexdigest()


def manifest_text(root, built=None):
    """Manifest lines; the built files are read from `built` (default <root>/DIR)."""
    root = Path(root)
    built = Path(built) if built else root / DIR
    lines = []
    for name, sources in SOURCES.items():
        lines.append("%s %s %s/%s" % (name, digest(built / name, raw=True), DIR, name))
        for src in sources:
            lines.append("%s %s %s" % (name, digest(root / src), src))
    return "\n".join(lines) + "\n"


def _read_manifest(root):
    entries = {}
    for line in (root / MANIFEST).read_text(encoding="ascii").splitlines():
        parts = line.split()
        if len(parts) == 3:
            entries[(parts[0], parts[2])] = parts[1]
    return entries


def check(root):
    """Problems found comparing the tree with the manifest; empty when they agree."""
    root = Path(root)
    if not (root / MANIFEST).is_file():
        return ["manifest missing: %s" % MANIFEST]
    entries = _read_manifest(root)
    problems = []
    for name, sources in SOURCES.items():
        built = "%s/%s" % (DIR, name)
        for path, raw in [(built, True)] + [(s, False) for s in sources]:
            want = entries.get((name, path))
            f = root / path
            if want is None:
                problems.append("%s: %s not in manifest" % (name, path))
            elif not f.is_file():
                problems.append("%s: %s missing" % (name, path))
            elif digest(f, raw) != want:
                problems.append("%s: %s differs from manifest" % (name, path))
    return problems


def _run(cmd, cwd, what, env=None):
    res = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if res.returncode != 0:
        raise RuntimeError("%s failed:\n%s%s" % (what, res.stdout, res.stderr))


def build_c(root, z88dk, work):
    """Build next/examples/hello.c with z88dk; returns the built hello_CODE.bin."""
    root, z88dk, work = Path(root), Path(z88dk), Path(work)
    if not (z88dk / "bin").is_dir():
        raise RuntimeError("z88dk not found at %s" % z88dk)
    work.mkdir(parents=True, exist_ok=True)
    for f in work.glob("hello*"):
        f.unlink()
    env = dict(os.environ)
    env["ZCCCFG"] = str(z88dk / "lib" / "config") + os.sep
    env["PATH"] = str(z88dk / "bin") + os.pathsep + env.get("PATH", "")
    exe = ".exe" if os.name == "nt" else ""
    lib = root / "next" / "lib"
    _run([str(z88dk / "bin" / ("zcc" + exe)), "+zxn", "-vn", "-clib=sdcc_iy", "-I" + str(lib),
          str(root / "next" / "examples" / "hello.c"), str(lib / "speech_z88dk.asm"),
          "-o", str(work / "hello"), "-create-app"], work, "zcc (z88dk)", env)
    return work / "hello_CODE.bin"


def _nextbuild_config(config):
    cfg = {}
    for line in config.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = (s.strip() for s in line.split("=", 1))
            cfg[k] = v
    return cfg


def build_nex(root, nextbuild, name, work):
    """Build next/examples/<name>.bas with NextBuild's Boriel ZX Basic; returns the built <name>.nex."""
    root, nextbuild, work = Path(root), Path(nextbuild), Path(work)
    scripts = nextbuild / "Scripts"
    config = scripts / "nextbuild.config"
    if not config.is_file():
        raise RuntimeError("NextBuild not found at %s (no Scripts/nextbuild.config)" % nextbuild)
    work.mkdir(parents=True, exist_ok=True)
    if os.path.splitdrive(work.resolve())[0].lower() != os.path.splitdrive(nextbuild.resolve())[0].lower():
        raise RuntimeError("NextBuild and the repository must be on one drive")
    cfg = _nextbuild_config(config)
    stage = work / "stage"
    examples = stage / "next" / "examples"
    build = examples / "build"
    if build.is_dir():
        shutil.rmtree(build)
    build.mkdir(parents=True)
    (stage / "next" / "lib").mkdir(parents=True, exist_ok=True)
    (stage / "protocol").mkdir(parents=True, exist_ok=True)
    for rel in ("next/examples/%s.bas" % name, "next/lib/speech.bas", "next/lib/speech.asm",
                "protocol/joshua_proto.inc"):
        shutil.copyfile(root / rel, stage / rel)
    bas = examples / (name + ".bas")
    py = nextbuild / "Python" / "python.exe"
    py = str(py if py.is_file() else sys.executable)
    flags = ["--arch=zxnext", "-W", "160", "-W", "140", "-W", "150", "-W", "170", "-W", "190",
             "-S", cfg.get("DEFAULT_ORG", "32768"), "-O", cfg.get("DEFAULT_OPTIMIZE", "4"),
             "-H", cfg.get("DEFAULT_HEAP", "1024")]
    # zxbc splits -I at colons, so the folder goes without its drive, from a working folder on that drive
    _run([py, str(nextbuild / cfg["ZXBASIC"] / "zxbc.py"), str(bas)] + flags +
         ["-M", str(build / (name + ".bas.map")), "-o", str(build / (name + ".bin")),
          "-I", os.path.splitdrive(scripts)[1], "-D", "ZXNEXT"], scripts, "zxbc " + name)
    nex = examples / (name + ".nex")
    if nex.exists():
        nex.unlink()
    # nexbuild.py exits 0 on failure, so the file is the result
    res = subprocess.run([py, str(scripts / "nexbuild.py"), "-b", str(bas)], cwd=examples,
                         capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if not nex.is_file():
        raise RuntimeError("nexbuild.py made no %s.nex:\n%s%s" % (name, res.stdout, res.stderr))
    return nex


def build(root, z88dk, nextbuild, out):
    """Build the three programs under <root>/build/prebuilt, then write them and the manifest to out."""
    root, out = Path(root), Path(out)
    work = root / "build" / "prebuilt"
    built = {"hello_c.bin": build_c(root, z88dk, work / "c")}
    for name in ("hello", "game"):
        built[name + ".nex"] = build_nex(root, nextbuild, name, work / "nex")
    collected = work / "out"
    if collected.is_dir():
        shutil.rmtree(collected)
    collected.mkdir(parents=True)
    for name, src in built.items():
        shutil.copyfile(src, collected / name)
    text = manifest_text(root, collected)
    out.mkdir(parents=True, exist_ok=True)
    for name in built:
        shutil.copyfile(collected / name, out / name)
    (out / "sources.sha256").write_bytes(text.encode())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    root_default = Path(__file__).resolve().parent.parent
    c = sub.add_parser("check", help="compare the tree with the manifest")
    c.add_argument("--root", type=Path, default=root_default)
    b = sub.add_parser("build", help="build the three programs and write them with the manifest")
    b.add_argument("--z88dk", type=Path, required=True)
    b.add_argument("--nextbuild", type=Path, required=True)
    b.add_argument("--root", type=Path, default=root_default)
    b.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    if args.cmd == "build":
        try:
            build(args.root, args.z88dk, args.nextbuild, args.out or args.root / DIR)
        except (RuntimeError, OSError) as e:
            print("prebuilt build: %s" % e, file=sys.stderr)
            return 1
        return 0
    problems = check(args.root)
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
