#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Build an independent Rust .cube with the current Cube production validator."""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from verify_firmware import AP_SHA256, ROOT, verify


def run(args, **kwargs):
    print("+", shlex.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), cwd=ROOT, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cube-root", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument(
        "--check", action="store_true", help="run this package's manual regressions"
    )
    args = parser.parse_args()
    verify(args.firmware)
    cube = args.cube_root.resolve()
    for file in ["Cargo.toml", "tools/elf.py", "tools/package.py", "tools/module.ld"]:
        if not (cube / file).is_file():
            parser.error(f"Cube source missing: {file}")
    if (cube / "sdk/rust/src/lib.rs").read_bytes() != (
        ROOT / "vendor/cube-sdk/src/lib.rs"
    ).read_bytes():
        parser.error("Cube SDK differs from the version used by this package")
    work, dist = ROOT / "work", ROOT / "dist"
    work.mkdir(exist_ok=True)
    dist.mkdir(exist_ok=True)
    environment = os.environ.copy()
    arm_environment = environment | {"RUSTFLAGS": "-C target-cpu=generic"}
    target = "thumbv8m.main-none-eabi"
    run(
        [
            "cargo",
            "build",
            "--locked",
            "--release",
            "--target",
            target,
            "--target-dir",
            work / "target",
        ],
        env=arm_environment,
    )
    run(
        [
            "cargo",
            "build",
            "--locked",
            "--manifest-path",
            cube / "Cargo.toml",
            "-p",
            "cubectl",
            "--target-dir",
            work / "cube-tools",
        ],
        env=environment,
    )
    sysroot = subprocess.check_output(
        ["rustc", "--print", "sysroot"], text=True
    ).strip()
    host = next(
        line[6:]
        for line in subprocess.check_output(["rustc", "-vV"], text=True).splitlines()
        if line.startswith("host: ")
    )
    lld = Path(sysroot) / "lib/rustlib" / host / "bin/rust-lld"
    module = work / "module.ko"
    run(
        [
            lld,
            "-flavor",
            "gnu",
            "-r",
            "--gc-sections",
            "-u",
            "module_main",
            "-u",
            "cube_module_ctor",
            "-T",
            cube / "tools/module.ld",
            "-o",
            module,
            work / "target" / target / "release/liblauncher_layout.a",
        ]
    )
    sys.path.insert(0, str(cube / "tools"))
    import elf
    import package

    stats = elf.normalize(module)
    control = (
        work / "cube-tools/debug" / ("cubectl.exe" if os.name == "nt" else "cubectl")
    )
    run([control, "verify-elf", module])
    package_path = dist / "launcher-layout-1.0.0.cube"
    package.build(
        ROOT / "manifest.json", module, (ROOT / "icon.bin").read_bytes(), package_path
    )
    run([control, "inspect", package_path])
    checks = "not run"
    if args.check:
        run(["cargo", "test", "--locked", "--lib", "--target-dir", work / "host-tests"])
        run(
            [
                sys.executable,
                ROOT / "tools/arm_check.py",
                "--cube-root",
                cube,
                "--firmware",
                args.firmware,
                "--module",
                module,
            ]
        )
        checks = "passed: host geometry/settings and ARM package integration with modeled firmware APIs"
    report = {
        "package": package_path.name,
        "version": "1.0.0",
        "target": "band10pro-3.101.043",
        "firmware_ap_sha256": AP_SHA256,
        "package_sha256": hashlib.sha256(package_path.read_bytes()).hexdigest(),
        "package_bytes": package_path.stat().st_size,
        "module": stats,
        "cube_production_elf_and_package_validation": "passed",
        "manual_package_checks": checks,
        "device_validation": "not run; display/touch/stability require target hardware",
        "sources": {
            "chaos": "b2dcd6b9315552d5becce52a2181cc322f8f9a51",
            "cube": "f5751596f7c5fef6d0b051faefdfba2b68dfb292",
        },
    }
    (dist / "build-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(f"Built: {package_path}")


if __name__ == "__main__":
    main()
