# SPDX-License-Identifier: MIT
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import localenv  # noqa: E402

localenv.load()

_FILE_ARG = re.compile(r"\.py(::|$)")


def pytest_configure(config):
    if os.environ.get("FULL_SUITE") == "1":
        return
    if not any(_FILE_ARG.search(a) for a in config.invocation_params.args):
        raise pytest.UsageError(
            "name a specific test file (path.py or path.py::id); "
            "whole-directory runs need FULL_SUITE=1"
        )
