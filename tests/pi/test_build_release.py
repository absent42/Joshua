# SPDX-License-Identifier: GPL-3.0-or-later
"""pi/scripts/build-release.sh: the version argument must be VERSION in pi/Makefile."""
import subprocess

from daemon import PKG_VERSION, ROOT

SCRIPT = ROOT / "pi" / "scripts" / "build-release.sh"


def test_refuses_other_version():
    major, minor = (int(n) for n in PKG_VERSION.split("."))
    other = "%d.%d" % (major, minor + 1)
    r = subprocess.run(["sh", str(SCRIPT), other], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode != 0
    assert "pi/Makefile has VERSION %s" % PKG_VERSION in r.stderr, r.stderr
    assert not (ROOT / "build" / "release" / ("joshua-pi-%s.zip" % other)).exists()
