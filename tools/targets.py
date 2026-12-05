#!/usr/bin/env python3
"""List exact targets or emit their internal Rust build configuration."""

import argparse
import json
from buildlib.targets import list_targets, load_target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--emit-device", action="store_true")
    parser.add_argument("--emit-registry", action="store_true")
    args = parser.parse_args()
    if args.emit_registry:
        targets = list_targets()
        print("pub const TARGETS: &[cube_core::Target<'static>] = &[")
        for target in targets:
            print(target.rust_identity() + ",")
        print("];")
        print(f"pub const DEFAULT_TARGET: &str = {json.dumps(load_target().id)};")
    elif args.list:
        targets = list_targets()
        if args.json:
            print(
                json.dumps(
                    {
                        "include": [
                            {
                                "target": t.id,
                                "firmware_url": t.data["firmware"]["url"],
                                "rust_target": t.data["build"]["rust_target"],
                            }
                            for t in targets
                        ]
                    }
                )
            )
        else:
            print("\n".join(t.id for t in targets))
    else:
        target = load_target(args.target)
        if args.emit_device:
            for name, key in (("port", "port"), ("bindings", "bindings")):
                print(f"#[path = {json.dumps(str(target.path(target.data[key])))}] pub mod {name};")
            print(f"pub const TARGET: cube_core::Target<'static> = {target.rust_identity()};")
            print("pub mod target_config {")
            print(f"pub const HEAP_RESERVE: u32 = {target.data['memory']['reserve']};")
            print(
                f"#[path = {json.dumps(str(target.path(target.data['signatures'])))}] mod signatures;"
            )
            print("pub use signatures::SIGNATURES;")
            print("}")
        else:
            print(json.dumps(target.data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
