#!/usr/bin/env python3
"""Build a C module for the Chaos Core experimental SDK using Cube's tooling."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def new_source(directory, identifier, name):
    manifest = {"id": identifier, "name": name, "version": "0.1.0", "target": "p67-3.101.043"}
    source = '''#include "chaos_module.h"

static int32_t activate(const struct chaos_host *host, void *context) {
    static const uint8_t text[] = MESSAGE;
    if (!host || !context || host->header.abi != CHAOS_MODULE_ABI ||
        host->header.size < sizeof(*host) || !host->publish_text) {
        return -71;
    }
    return host->publish_text(context, text, sizeof(text) - 1);
}

static int32_t deactivate(void) { return 0; }

CHAOS_MODULE(IDENTIFIER, activate, deactivate);
'''
    directory.mkdir(parents=True)
    (directory / "chaos.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    source = source.replace("IDENTIFIER", json.dumps(identifier)).replace("MESSAGE", json.dumps(name, ensure_ascii=False))
    (directory / "main.c").write_text(source, encoding="utf-8")


def build(directory, core, output, clang, linker):
    manifest = json.loads((directory / "chaos.json").read_text(encoding="utf-8"))
    identifier = manifest.get("id", "")
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", identifier):
        raise ValueError("invalid Chaos module ID")
    if manifest.get("target") != "p67-3.101.043":
        raise ValueError("the Chaos authoring tool currently supports p67-3.101.043")
    sources = sorted(directory.glob("*.c"))
    if not sources:
        raise ValueError("no C sources found")
    header = core / "sdk/include/chaos_module.h"
    script = core / "toolchain/module.ld"
    if not header.is_file() or not script.is_file():
        raise ValueError("--core must point to a Chaos Core checkout with the module SDK")
    clang_path, linker_path = shutil.which(clang), shutil.which(linker)
    if not clang_path or not linker_path:
        raise ValueError("LLVM clang and ld.lld are required")

    with tempfile.TemporaryDirectory(prefix="cube-chaos-module-") as temp:
        products = Path(temp)
        objects = []
        for index, source in enumerate(sources):
            obj = products / f"{index}.o"
            subprocess.run([
                clang_path, "--target=thumbv8m.main-none-eabi", "-mcpu=cortex-m33", "-mthumb", "-mfloat-abi=soft",
                "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-fno-builtin",
                "-fno-unwind-tables", "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-fdata-sections",
                "-I", str(header.parent), "-c", str(source), "-o", str(obj),
            ], check=True)
            objects.append(str(obj))
        artifact = products / f"{identifier}.elf"
        subprocess.run([
            linker_path, "-r", "--gc-sections", "--strip-debug", "-u", "CHAOS_MODULE_DESCRIPTOR",
            "-T", str(script), "-o", str(artifact), *objects,
        ], check=True)
        # Run Core's own validator as a process from the checkout selected by the developer.
        subprocess.run([
            sys.executable, "-c",
            "from pathlib import Path; import sys; from toolchain.elf_postprocess import validate_artifact; "
            "validate_artifact(Path(sys.argv[1]), descriptor_id=sys.argv[2])",
            str(artifact), identifier,
        ], cwd=core, check=True)
        output.mkdir(parents=True, exist_ok=True)
        result = output / artifact.name
        result.write_bytes(artifact.read_bytes())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", type=Path)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--linker", default="ld.lld")
    args = parser.parse_args()
    try:
        result = build(args.module.resolve(), args.core.resolve(), args.output.resolve(), args.clang, args.linker)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(result)


if __name__ == "__main__":
    main()
