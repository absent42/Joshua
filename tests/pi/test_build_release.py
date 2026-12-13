# SPDX-License-Identifier: GPL-3.0-or-later
"""pi/scripts/build-release.sh: the version argument must be VERSION in pi/Makefile."""
import subprocess

from daemon import PKG_MAJOR_MINOR, PKG_VERSION, ROOT

SCRIPT = ROOT / "pi" / "scripts" / "build-release.sh"


def test_version_shape():
    for v in ("0.6.", "0.6.1.2", "0..6", "0.6a"):
        r = subprocess.run(["sh", str(SCRIPT), v], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert r.returncode != 0 and "version must be" in r.stderr, (v, r.stderr)
    r = subprocess.run(["sh", str(SCRIPT), "9.8.7"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode != 0 and "pi/Makefile has VERSION %s" % PKG_VERSION in r.stderr, r.stderr


def test_refuses_other_version():
    major, minor = (int(n) for n in PKG_MAJOR_MINOR.split("."))
    other = "%d.%d" % (major, minor + 1)
    r = subprocess.run(["sh", str(SCRIPT), other], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode != 0
    assert "pi/Makefile has VERSION %s" % PKG_VERSION in r.stderr, r.stderr
    assert not (ROOT / "build" / "release" / ("joshua-pi-%s.zip" % other)).exists()
