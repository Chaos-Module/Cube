#!/usr/bin/env python3
"""Archive exactly the Git-tracked source; exclude firmware and build outputs."""

import argparse
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).split(b"\0")
    if not any(files):
        parser.error("stage or commit the source before packaging")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        args.output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for raw in sorted(files):
            if not raw:
                continue
            relative = raw.decode()
            path = ROOT / relative
            if relative.startswith(("dist/", "target/", "work/", "firmware/", "fwbins/")):
                raise ValueError("generated or firmware path is tracked")
            info = zipfile.ZipInfo("cube/" + relative, date_time=(2025, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())
    print(args.output)


if __name__ == "__main__":
    main()
