#!/usr/bin/env python3
"""Compatibility entry; new callers should select a driver through buildlib.targets."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from buildlib.targets import load_target

_target = load_target()
_driver = _target.module(_target.data["tests"]["driver"], "cube_default_driver")
globals().update({k: v for k, v in vars(_driver).items() if not k.startswith("_")})
if __name__ == "__main__":
    from platform_smoke import main

    main()
