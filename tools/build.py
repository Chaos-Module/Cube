#!/usr/bin/env python3
"""Build Cube for the hash-pinned Band 10 Pro 3.101.043 target."""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path
import assets
import elf
import installer
import package
import firmware_check

ROOT = Path(__file__).resolve().parents[1]
TARGET = "band10pro-3.101.043"


def run(argv, **kwargs):
    print("+", shlex.join(map(str, argv)), flush=True)
    subprocess.run(list(map(str, argv)), check=True, cwd=ROOT, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument(
        "--zig", type=Path, help="optional zig executable used as the ARM C compiler"
    )
    parser.add_argument(
        "--plugin",
        type=Path,
        action="append",
        help="build selected C plugin directories; default: all plugins/*/manifest.json",
    )
    args = parser.parse_args()
    target = json.loads((ROOT / "targets" / TARGET / "target.json").read_text())
    firmware = args.firmware.read_bytes()
    if zipfile.is_zipfile(args.firmware):
        if (
            hashlib.sha256(firmware).hexdigest()
            != "a4ce8564778624f8287ea91015867dc1725b649fbc10f2c4fa4b6813af7bc4d9"
        ):
            parser.error("full firmware package SHA-256 differs from the supported release")
        with zipfile.ZipFile(args.firmware) as archive:
            firmware = archive.read("vela_ap.bin")
    if (
        len(firmware) != target["ap_size"]
        or hashlib.sha256(firmware).hexdigest() != target["ap_sha256"]
    ):
        parser.error("AP identity does not match the target")
    firmware_check.verify(firmware)
    for sample in target["runtime_code_signatures"]:
        offset = int(sample["address"], 16) - 0x0C0C0000
        if list(firmware[offset : offset + 16]) != sample["bytes"]:
            parser.error("runtime fingerprint differs")
    version = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]["version"]
    output = ROOT / "dist" / TARGET
    work = ROOT / "work" / "build"
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    (output / "plugins").mkdir(exist_ok=True)
    environment = os.environ.copy()
    environment["RUSTFLAGS"] = "-C target-cpu=generic"
    environment["ZIG_GLOBAL_CACHE_DIR"] = str(ROOT / "work/zig-cache")
    run(
        ["cargo", "build", "-p", "cube-device", "--release", "--target", "thumbv8m.main-none-eabi"],
        env=environment,
    )
    run(["cargo", "build", "-p", "cubectl", "--locked"])
    sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
    host = next(
        line[6:]
        for line in subprocess.check_output(["rustc", "-vV"], text=True).splitlines()
        if line.startswith("host: ")
    )
    lld = Path(sysroot) / "lib" / "rustlib" / host / "bin" / "rust-lld"
    target_dir = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
    if not target_dir.is_absolute():
        target_dir = ROOT / target_dir
    control = target_dir / "debug" / "cubectl"
    flags = [
        "-flavor",
        "gnu",
        "-r",
        "--gc-sections",
        "-u",
        "module_main",
        "-u",
        "cube_module_ctor",
        "-T",
        ROOT / "tools/module.ld",
    ]
    platform = output / "platform.ko"
    run(
        [
            lld,
            *flags,
            "-o",
            platform,
            target_dir / "thumbv8m.main-none-eabi/release/libcube_device.a",
        ]
    )
    platform_stats = elf.normalize(platform)
    run([control, "verify-elf", platform])
    if args.zig:
        cc = [
            args.zig,
            "cc",
            "-target",
            "thumb-freestanding-eabi",
            "-mcpu=cortex_m33",
            "-mfloat-abi=soft",
        ]
    elif shutil.which("arm-none-eabi-gcc"):
        cc = ["arm-none-eabi-gcc", "-mcpu=cortex-m33", "-mthumb", "-mfloat-abi=soft"]
    else:
        cc = [
            os.environ.get("CC", "clang"),
            "--target=thumbv8m.main-none-eabi",
            "-mcpu=cortex-m33",
            "-mthumb",
            "-mfloat-abi=soft",
        ]
    cflags = [
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Os",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        ROOT / "sdk/c",
    ]
    plugin_reports = {}
    selected = args.plugin or [p.parent for p in sorted((ROOT / "plugins").glob("*/manifest.json"))]
    for directory in selected:
        directory = directory.resolve()
        source_manifest = json.loads((directory / "manifest.json").read_text())
        identifier = source_manifest["id"]
        # Validate names before using the id as an output filename.
        package.metadata(source_manifest, b"", assets.icon(90, "brightness"))
        objects = []
        sources = sorted(directory.glob("*.c")) + [ROOT / "sdk/c/entry_043.c"]
        if len(sources) < 2:
            raise ValueError("C plugin has no source files")
        for i, source in enumerate(sources):
            obj = work / f"{identifier}-{i}.o"
            run([*cc, *cflags, "-c", source, "-o", obj], env=environment)
            objects.append(obj)
        module = work / f"{identifier}.ko"
        run([lld, *flags, "-o", module, *objects])
        plugin_stats = elf.normalize(module)
        run([control, "verify-elf", module])
        package_path = output / "plugins" / f"{identifier}.cube"
        icon = (
            (directory / "icon.bin").read_bytes()
            if (directory / "icon.bin").is_file()
            else assets.icon(90, "brightness" if identifier == "display-brightness" else "platform")
        )
        package.build(directory / "manifest.json", module, icon, package_path)
        run([control, "inspect", package_path])
        plugin_reports[identifier] = plugin_stats
    script = (ROOT / "installer/main.lua").read_bytes()
    version_code = (
        int(version.split(".")[0]) << 16
        | int(version.split(".")[1]) << 8
        | int(version.split(".")[2])
    )
    declared = re.search(rb"local BUILD_VERSION=0x([0-9a-fA-F]+)", script)
    if not declared or int(declared.group(1), 16) != version_code:
        raise ValueError("installer BUILD_VERSION differs from workspace version")
    resources = [
        ("main.lua", script),
        ("platform.bin", platform.read_bytes()),
        ("icon.bin", assets.icon(96)),
        ("logo.bin", assets.icon(64)),
    ]
    packed = installer.pack(
        resources,
        assets.preview(),
        version=int(version.split(".")[0]) << 16
        | int(version.split(".")[1]) << 8
        | int(version.split(".")[2]),
    )
    if installer.inspect(packed) != {
        installer.LUA_RESOURCE_PREFIX + name: data for name, data in resources
    }:
        raise ValueError("installer round-trip failed")
    install_path = output / f"cube-installer-10pro-3.101.043-v{version}.bin"
    install_path.write_bytes(packed)
    report = {
        "project": "cube",
        "icon_svg_sha256": hashlib.sha256((ROOT / "assets/cube.svg").read_bytes()).hexdigest(),
        "version": version,
        "channel": "release",
        "watchface_id": installer.WATCHFACE_ID.decode("ascii"),
        "watchface_resource_prefix": installer.LUA_RESOURCE_PREFIX,
        "target": TARGET,
        "firmware_ap_sha256": target["ap_sha256"],
        "platform": platform_stats,
        "plugins": plugin_reports,
        "protocols": {
            "package": "CBM1",
            "native_abi": "CBA1",
            "registration": "CBR1",
            "control": "CBH1",
            "input": "CBK1",
        },
        "connectivity": "not included",
        "device_validation": "not performed",
        "installer_validation": "12-digit watchface ID, device Lua directory and container resources verified; not installed on a device",
        "firmware_included": False,
    }
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    report["source_revision"] = revision.stdout.strip() if revision.returncode == 0 else None
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True
    )
    report["source_dirty"] = bool(dirty.stdout.strip()) if dirty.returncode == 0 else None
    (output / "build-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    sums = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            sums.append(
                hashlib.sha256(path.read_bytes()).hexdigest()
                + "  "
                + path.relative_to(output).as_posix()
            )
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print("Build complete:", output)


if __name__ == "__main__":
    main()
