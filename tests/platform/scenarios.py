"""Shared empty-catalog behavior, exercised through an exact-target driver."""

import struct


def run(driver, firmware, platform, version):
    machine = driver.boot(firmware, platform)
    major, minor, patch = map(int, version.split("."))
    expected_version = major << 16 | minor << 8 | patch
    assert len(machine.status(32)) == 32
    assert struct.unpack_from("<I", machine.status(36), 32)[0] == expected_version
    machine.open_page(0)
    assert driver.titles(machine) == ["关于"]
    assert not any("guide.done" in path for path in machine.files)
    assert machine.render_count == 1
    machine.tick()
    assert machine.render_count == 1, "idle ticks must not rebuild the page"
    for late in (False, True):
        machine.late_teardown = late
        for _ in range(10):
            before = machine.scan_count()
            machine.click("关于")
            assert machine.current_page() == 1
            machine.back()
            assert driver.titles(machine) == ["关于"]
            assert machine.scan_count() == before
            machine.back()
            assert machine.current_page() is None
            machine.open_page(0)
            assert machine.scan_count() == before + 1
    machine.suspend()
    machine.click("关于")
    assert machine.current_page() == 0
    machine.resume(null=True)
    machine.click("关于")
    assert machine.current_page() == 1
    assert machine.transition_frames and all(visible for _, visible in machine.transition_frames)
    assert not machine.transition_work, "transitions must defer UI updates and scans"
    return {
        "constructor": "passed",
        "versioned_status": "passed",
        "empty_catalog_home_only_about": "passed",
        "no_guide_or_connectivity_ui": "passed",
        "one_scan_per_entry_no_scan_on_back": "passed",
        "one_initial_render_after_scan": "passed",
        "outgoing_content_preserved_during_native_transitions": "passed",
        "ui_or_import_calls_during_transition": 0,
        "repeated_back_and_reenter": "20 home/about/back/reentry cycles passed",
        "callback_order": "parent-first and child-first teardown passed",
        "sleep_wake_and_null_resume": "passed",
    }
