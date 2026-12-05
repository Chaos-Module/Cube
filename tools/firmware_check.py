#!/usr/bin/env python3
"""Compatibility command for the target-selected exact firmware ABI check."""

import argparse
import json
from pathlib import Path
from buildlib.targets import load_target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target")
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    target = load_target(args.target)
    checker = target.module(target.data["tests"]["firmware_check"], f"cube_abi_{target.id}")
    print(json.dumps(checker.verify(target.firmware(args.firmware))))


if __name__ == "__main__":
    main()
