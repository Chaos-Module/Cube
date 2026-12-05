"""The p67 Lua-watchface injection and packaging strategy."""

import re
import assets


def build(context, platform):
    target = context.target
    container = target.module("installer/p67-watchface/container.py", "cube_p67_container")
    script = target.path(target.data["installer"]["script"]).read_bytes()
    major, minor, patch = map(int, context.version.split("."))
    version_code = major << 16 | minor << 8 | patch
    declared = re.search(rb"local BUILD_VERSION=0x([0-9a-fA-F]+)", script)
    if not declared or int(declared.group(1), 16) != version_code:
        raise ValueError("installer BUILD_VERSION differs from workspace version")
    resources = [
        ("main.lua", script),
        ("platform.bin", platform.read_bytes()),
        ("icon.bin", assets.icon(96)),
        ("logo.bin", assets.icon(64)),
    ]
    prefix = target.data["installer"]["resource_prefix"]
    watchface_id = target.data["installer"]["watchface_id"].encode("ascii")
    packed = container.pack(
        resources,
        assets.preview(),
        version=version_code,
        watchface_id=watchface_id,
        resource_prefix=prefix,
    )
    if container.inspect(packed, resource_prefix=prefix) != {
        prefix + name: data for name, data in resources
    }:
        raise ValueError("installer round-trip failed")
    filename = target.data["installer"]["filename"].format(
        firmware=target.data["version"], version=context.version
    )
    output = context.output / filename
    output.write_bytes(packed)
    return {
        "installer": output,
        "watchface_id": watchface_id.decode("ascii"),
        "watchface_resource_prefix": prefix,
    }
