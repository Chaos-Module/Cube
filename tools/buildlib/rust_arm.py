"""Shared Rust/ARM ELF32 build steps, selected by a family or target."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import assets
import elf
import package


def build(context):
    target = context.target
    config = target.data["build"]
    work, output = context.work, context.output
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    (output / "plugins").mkdir(exist_ok=True)
    environment = os.environ.copy()
    environment["CUBE_TARGET"] = target.id
    environment["RUSTFLAGS"] = "-C target-cpu=generic"
    environment["CARGO_TARGET_DIR"] = str(work / "cargo")
    environment["ZIG_GLOBAL_CACHE_DIR"] = str(work / "zig-cache")
    triple = config["rust_target"]
    context.run(
        ["cargo", "build", "--locked", "-p", "cube-device", "--release", "--target", triple],
        env=environment,
    )
    host_environment = os.environ.copy()
    # The host validator includes the entire target registry, independently of
    # which native platform was compiled above.
    context.run(["cargo", "build", "-p", "cubectl", "--locked"], env=host_environment)
    host_dir = Path(host_environment.get("CARGO_TARGET_DIR", context.root / "target"))
    if not host_dir.is_absolute():
        host_dir = context.root / host_dir
    control = host_dir / "debug/cubectl"
    sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
    host = next(
        line[6:]
        for line in subprocess.check_output(["rustc", "-vV"], text=True).splitlines()
        if line.startswith("host: ")
    )
    lld = Path(sysroot) / "lib/rustlib" / host / "bin/rust-lld"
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
        target.path(config["linker_script"]),
    ]
    platform = output / "platform.ko"
    context.run([lld, *flags, "-o", platform, work / "cargo" / triple / "release/libcube_device.a"])
    stats = elf.normalize(platform)
    context.run([control, "verify-elf", platform, "--target", target.id])
    if context.zig:
        cc = [
            context.zig,
            "cc",
            "-target",
            "thumb-freestanding-eabi",
            f"-mcpu={config['zig_cpu']}",
            f"-mfloat-abi={config['float_abi']}",
        ]
    elif shutil.which("arm-none-eabi-gcc"):
        cc = [
            "arm-none-eabi-gcc",
            f"-mcpu={config['cpu']}",
            "-mthumb",
            f"-mfloat-abi={config['float_abi']}",
        ]
    else:
        cc = [
            os.environ.get("CC", "clang"),
            f"--target={triple}",
            f"-mcpu={config['cpu']}",
            "-mthumb",
            f"-mfloat-abi={config['float_abi']}",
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
        context.root / "sdk/c",
    ]
    plugin_reports = {}
    if context.plugins:
        selected = context.plugins
    else:
        candidates = list((context.root / "plugins").glob(f"*/targets/{target.id}/manifest.json"))
        candidates += [
            path
            for path in (context.root / "plugins").glob("*/manifest.json")
            if json.loads(path.read_text())["target"] == target.id
        ]
        selected = [p.parent for p in sorted(candidates) if list(p.parent.glob("*.c"))]
    for directory in selected:
        directory = Path(directory).resolve()
        source_manifest = json.loads((directory / "manifest.json").read_text())
        identifier = source_manifest["id"]
        if identifier in plugin_reports:
            raise ValueError(f"multiple C feature projects produce the same id: {identifier}")
        package.metadata(source_manifest, b"", assets.icon(90), target=target)
        sources = sorted(directory.glob("*.c"))
        if not sources:
            raise ValueError(
                "C plugin has no source files; build Rust feature projects independently"
            )
        # A feature may supply its own entry implementation without changing SDK.
        entry = directory / "entry.c"
        if not entry.is_file():
            sources.append(target.path(config["c_entry"]))
        objects = []
        for index, source in enumerate(sources):
            obj = work / f"{identifier}-{index}.o"
            context.run([*cc, *cflags, "-c", source, "-o", obj], env=environment)
            objects.append(obj)
        module = work / f"{identifier}.ko"
        context.run([lld, *flags, "-o", module, *objects])
        plugin_reports[identifier] = elf.normalize(module)
        context.run([control, "verify-elf", module, "--target", target.id])
        package_path = output / "plugins" / f"{identifier}.cube"
        icon = (
            (directory / "icon.bin").read_bytes()
            if (directory / "icon.bin").is_file()
            else assets.icon(90)
        )
        package.build(directory / "manifest.json", module, icon, package_path, target=target)
        context.run([control, "inspect", package_path, "--target", target.id])
    return {"platform": platform, "platform_stats": stats, "plugins": plugin_reports}
