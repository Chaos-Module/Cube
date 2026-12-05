#!/usr/bin/env python3
"""Build one exact target using its selected device backend and injection strategy."""

import argparse
import hashlib
import json
from pathlib import Path

from buildlib.context import BuildContext, checksums, source_state
from buildlib.targets import load_target


def validate_firmware(target, path):
    data = target.firmware(path)
    checker = target.module(target.data["tests"]["firmware_check"], f"cube_abi_{target.id}")
    checker.verify(data)
    samples = json.loads(target.path(target.data["fingerprints"]).read_text())
    for sample in samples:
        offset = int(sample["address"], 16) - target.data["firmware"]["ap_base"]
        expected = bytes(sample["bytes"])
        if offset < 0 or data[offset : offset + len(expected)] != expected:
            raise ValueError("runtime fingerprint differs from the selected target")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", help="exact target id; defaults to targets/registry.toml")
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument("--zig", type=Path, help="optional ARM C compiler")
    parser.add_argument(
        "--plugin", type=Path, action="append", help="selected independent C feature project"
    )
    args = parser.parse_args()
    try:
        target = load_target(args.target)
        validate_firmware(target, args.firmware)
    except (ValueError, KeyError, FileNotFoundError) as error:
        parser.error(str(error))
    context = BuildContext(target, args.firmware.resolve(), args.zig, args.plugin)
    native = context.adapter("build").build(context)
    injection = context.adapter("installer").build(context, native["platform"])
    artifacts = {
        "platform": native["platform"].relative_to(context.output).as_posix(),
        "installer": injection.pop("installer").relative_to(context.output).as_posix(),
    }
    report = {
        "project": "cube",
        "version": context.version,
        "channel": "release",
        "target": target.id,
        "family": target.data["family"],
        "firmware_ap_sha256": target.data["firmware"]["ap_sha256"],
        "configuration": target.data,
        "artifacts": artifacts,
        "platform": native["platform_stats"],
        "plugins": native["plugins"],
        "icon_svg_sha256": hashlib.sha256(
            (context.root / "assets/cube.svg").read_bytes()
        ).hexdigest(),
        "protocols": {
            "package": "CBM1",
            "native_abi": "CBA1",
            "registration": "CBR1",
            "control": "CBH1",
            "input": "CBK1",
        },
        "connectivity": "not included",
        "device_validation": "not performed",
        "firmware_included": False,
        **source_state(context.root),
        **injection,
    }
    (context.output / "build-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    checksums(context.output)
    print("Build complete:", context.output)


if __name__ == "__main__":
    main()
