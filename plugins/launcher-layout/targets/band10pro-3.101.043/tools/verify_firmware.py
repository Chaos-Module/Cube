#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Verify the exact external AP/OTA and the package's runtime fingerprints."""

import hashlib
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OTA_SHA256 = "a4ce8564778624f8287ea91015867dc1725b649fbc10f2c4fa4b6813af7bc4d9"
AP_SHA256 = "519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec"


def verify(path):
    data = Path(path).read_bytes()
    if zipfile.is_zipfile(path):
        if hashlib.sha256(data).hexdigest() != OTA_SHA256:
            raise ValueError("unsupported OTA SHA-256")
        with zipfile.ZipFile(path) as archive:
            data = archive.read("vela_ap.bin")
    if len(data) != 13_795_728 or hashlib.sha256(data).hexdigest() != AP_SHA256:
        raise ValueError("requires the exact Band 10 Pro 3.101.043 AP")
    samples = json.loads((ROOT / "tools/firmware-samples.json").read_text())
    expected = []
    for sample in samples["samples"]:
        address, offset, signature = (
            sample["address"],
            sample["offset"],
            sample["bytes"],
        )
        if list(data[offset : offset + 16]) != signature:
            raise ValueError(f"firmware signature mismatch at {address:#x}")
        expected.append((address, signature))
    source = (ROOT / "src/fw_api/signatures.rs").read_text()
    encoded = [
        (int(address, 16), list(map(int, re.findall(r"\d+", values))))
        for address, values in re.findall(
            r"\(\s*(0x[0-9a-f]+),\s*(\[[\d,\s]+\])\s*,?\s*\)", source
        )
    ]
    if encoded != expected:
        raise ValueError("runtime signatures and build fingerprints differ")
    return data
