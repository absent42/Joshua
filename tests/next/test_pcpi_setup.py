# SPDX-License-Identifier: MIT
"""scripts/pcpi-setup.ps1 with -SkipBuild: the folder jNext is pointed at."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(not shutil.which("pwsh"), reason="pwsh not found")
def test_setup_writes_the_folder(tmp_path):
    d = tmp_path / "pc pi"
    out = subprocess.run(["pwsh", "-NoProfile", "-File", str(ROOT / "scripts" / "pcpi-setup.ps1"),
                          "-Dir", str(d), "-SkipBuild"], capture_output=True, text=True, check=True).stdout
    for f in ("nextpi.img", "release", "overlay.qcow2", "boot/kernel.img", "boot/bcm2708-rpi-zero.dtb"):
        assert (d / f).is_file(), f
    assert (d / "release").read_text().strip() == "1_93D"
    cmd = (d / "pcpi.cmd").read_text()
    assert str(ROOT / "scripts" / "pcpi.py") in cmd
    assert "--nextpi-qemu" in out and str(d) in out
