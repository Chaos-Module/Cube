#!/usr/bin/env python3
"""Run project checks and write an auditable result next to artifacts."""

import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "dist/band10pro-3.101.043"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    if not (TARGET / "platform.ko").is_file():
        parser.error("build the artifacts before verification")
    logs = ROOT / "work/verification"
    logs.mkdir(parents=True, exist_ok=True)
    checks = [
        (
            "firmware-page-abi",
            [sys.executable, "tools/firmware_check.py", "--firmware", str(args.firmware.resolve())],
        ),
        ("rust-format", ["cargo", "fmt", "--all", "--", "--check"]),
        ("python-lint", [sys.executable, "-m", "ruff", "check", "tools", "tests"]),
        ("python-format", [sys.executable, "-m", "ruff", "format", "--check", "tools", "tests"]),
        ("rust-core", ["cargo", "test", "--locked"]),
        (
            "c-plugin-build",
            [
                "cc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DCUBE_HOST_TEST",
                "-Isdk/c",
                "tests/brightness_host.c",
                "plugins/brightness/main.c",
                "-o",
                "work/verification/brightness-host",
            ],
        ),
        ("c-plugin-behavior", [str(logs / "brightness-host")]),
        (
            "package-and-lua",
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
        ),
        (
            "arm-integration",
            [sys.executable, "tests/arm_smoke.py", "--firmware", str(args.firmware.resolve())],
        ),
    ]
    results = []
    arm = None
    for name, command in checks:
        print("+", shlex.join(command), flush=True)
        result = subprocess.run(
            command, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        (logs / f"{name}.log").write_text(result.stdout, encoding="utf-8")
        results.append({"name": name, "passed": result.returncode == 0})
        if result.returncode:
            print(result.stdout)
            raise SystemExit(result.returncode)
        if name == "arm-integration":
            arm = json.loads(result.stdout)
        print(name + ": passed", flush=True)
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    report = {
        "source_revision": revision.stdout.strip() if revision.returncode == 0 else None,
        "checks": results,
        "arm_integration": arm,
        "device_validation": "not performed",
        "artifacts": {
            p.relative_to(TARGET).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in TARGET.rglob("*")
            if p.is_file() and p.suffix in (".ko", ".bin", ".cube")
        },
    }
    (TARGET / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    sums = [
        hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(TARGET).as_posix()
        for p in sorted(TARGET.rglob("*"))
        if p.is_file() and p.name != "SHA256SUMS"
    ]
    (TARGET / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print("All project checks passed; device validation remains pending.")


if __name__ == "__main__":
    main()
