"""Compatibility import for the original p67 container helper."""

from buildlib.targets import load_target

_target = load_target()
_container = _target.module("installer/p67-watchface/container.py", "cube_legacy_p67_container")
WATCHFACE_ID = _container.WATCHFACE_ID
LUA_RESOURCE_PREFIX = _container.LUA_RESOURCE_PREFIX
validate_watchface_id = _container.validate_watchface_id
pack = _container.pack
inspect = _container.inspect
