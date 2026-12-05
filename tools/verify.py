#!/usr/bin/env python3
"""Run common checks once, then the selected target's platform and installer checks."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from buildlib.context import BuildContext, checksums, source_state
from buildlib.targets import ROOT, load_target


def common_checks():
    python_roots = ["tools", "tests", "targets", "ports", "installer"]
    rust_paths = sorted(
        [
            *ROOT.joinpath("ports").rglob("*.rs"),
            *ROOT.joinpath("targets").rglob("*.rs"),
            ROOT / "tools/buildlib/rust_config.rs",
        ]
    )
    return [
        ("rust-format", ["cargo", "fmt", "--all", "--", "--check"]),
        ("port-rust-format", ["rustfmt", "--edition", "2021", "--check", *map(str, rust_paths)]),
        ("python-lint", [sys.executable, "-m", "ruff", "check", *python_roots]),
        ("python-format", [sys.executable, "-m", "ruff", "format", "--check", *python_roots]),
        ("rust-core", ["cargo", "test", "--locked"]),
        (
            "common-python",
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests/common",
                "-p",
                "test_*.py",
                "-v",
            ],
        ),
    ]


def run_checks(checks, logs, environment, results, report_path, report):
    logs.mkdir(parents=True, exist_ok=True)
    for name, command in checks:
        print("+", shlex.join(command), flush=True)
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        (logs / f"{name}.log").write_text(result.stdout, encoding="utf-8")
        results.append({"name": name, "passed": result.returncode == 0})
        if name == "platform-integration" and result.returncode == 0:
            report["arm_integration"] = json.loads(result.stdout)
        report["checks"] = results
        report["status"] = "running" if result.returncode == 0 else "failed"
        report["passed"] = False
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        if result.returncode:
            print(result.stdout)
            raise SystemExit(result.returncode)
        print(name + ": passed", flush=True)
    report.update(status="passed", passed=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target")
    parser.add_argument("--firmware", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--common-only", action="store_true")
    group.add_argument("--skip-common", action="store_true")
    args = parser.parse_args()
    environment = os.environ.copy()
    if args.common_only:
        logs = ROOT / "work/common/verification"
        logs.mkdir(parents=True, exist_ok=True)
        run_checks(
            common_checks(),
            logs,
            environment,
            [],
            logs / "verification.json",
            {"scope": "common", "device_validation": "not performed"},
        )
        return
    if args.firmware is None:
        parser.error("--firmware is required for target verification")
    target = load_target(args.target)
    context = BuildContext(target, args.firmware.resolve())
    build_report = context.output / "build-report.json"
    if not build_report.is_file():
        parser.error("build the selected target before verification")
    build = json.loads(build_report.read_text())
    if build["target"] != target.id or build["configuration"] != target.data:
        parser.error("build report differs from the selected target configuration; rebuild first")
    for path in build["artifacts"].values():
        if not (context.output / path).is_file():
            parser.error(f"missing build artifact: {path}")
    environment["CUBE_TEST_TARGET"] = target.id
    checks = [] if args.skip_common else common_checks()
    checks.append(
        (
            "firmware-page-abi",
            [
                sys.executable,
                "tools/firmware_check.py",
                "--target",
                target.id,
                "--firmware",
                str(args.firmware.resolve()),
            ],
        )
    )
    for index, suite in enumerate(target.data["tests"]["suites"]):
        checks.append(
            (
                f"installer-{index}",
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    str(target.path(suite)),
                    "-p",
                    "test_*.py",
                    "-v",
                ],
            )
        )
    if list((target.directory / "tests").glob("test_*.py")):
        checks.append(
            (
                "target-specific",
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    str(target.directory / "tests"),
                    "-p",
                    "test_*.py",
                    "-v",
                ],
            )
        )
    checks.append(
        (
            "platform-integration",
            [
                sys.executable,
                "tools/platform_smoke.py",
                "--target",
                target.id,
                "--firmware",
                str(args.firmware.resolve()),
            ],
        )
    )
    report = {
        "target": target.id,
        **source_state(ROOT),
        "common_checks": "delegated to common job" if args.skip_common else "included",
        "feature_package_tests": "not run",
        "device_validation": "not performed",
        "artifacts": {
            path: hashlib.sha256((context.output / path).read_bytes()).hexdigest()
            for path in build["artifacts"].values()
        },
    }
    run_checks(
        checks,
        context.work / "verification",
        environment,
        [],
        context.output / "verification.json",
        report,
    )
    checksums(context.output)
    print("Platform checks passed; feature packages are not tested; device validation is pending.")


if __name__ == "__main__":
    main()
