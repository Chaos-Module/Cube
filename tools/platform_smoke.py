#!/usr/bin/env python3
"""Execute shared platform scenarios and the selected target's native ABI checks."""

import argparse
import json
from pathlib import Path

from buildlib.context import BuildContext
from buildlib.targets import load_target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target")
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    target = load_target(args.target)
    context = BuildContext(target, args.firmware.resolve())
    report = json.loads((context.output / "build-report.json").read_text())
    if report["target"] != target.id:
        parser.error("build report belongs to a different target")
    platform = context.output / report["artifacts"]["platform"]
    driver = target.module(target.data["tests"]["driver"], f"cube_driver_{target.id}")
    scenarios = target.module("tests/platform/scenarios.py", "cube_platform_scenarios")
    data = target.firmware(args.firmware)
    result = scenarios.run(driver, data, platform, context.version)
    result.update(driver.target_checks(data, platform))
    result.update(
        target=target.id,
        feature_package_tests="not run",
        level="ARM instructions with mocked firmware APIs; no actual device verification",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
