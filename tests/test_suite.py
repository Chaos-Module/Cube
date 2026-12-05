"""Compatibility discovery entry for the selected target's Python unit suites."""

import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from buildlib.targets import load_target  # noqa: E402


def load_tests(loader, tests, pattern):
    target = load_target(os.environ.get("CUBE_TEST_TARGET"))
    paths = [ROOT / "tests/common", *(target.path(path) for path in target.data["tests"]["suites"])]
    if list((target.directory / "tests").glob("test_*.py")):
        paths.append(target.directory / "tests")
    return unittest.TestSuite(
        unittest.TestLoader().discover(str(path), pattern or "test_*.py") for path in paths
    )
