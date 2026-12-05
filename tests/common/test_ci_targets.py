"""Affected-target routing and real Git range semantics for the CI matrix."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from buildlib.targets import Target  # noqa: E402
import ci_targets  # noqa: E402
from ci_targets import affected_targets, changed_paths, previous_reader, publish, selection  # noqa: E402


def fixture(root, identifier, family, installer):
    directory = f"targets/{identifier}"
    return Target(
        root,
        root / directory,
        {
            "id": identifier,
            "family": family,
            "port": f"ports/{family}/mod.rs",
            "bindings": f"{directory}/bindings.rs",
            "signatures": f"{directory}/signatures.rs",
            "fingerprints": f"{directory}/fingerprints.json",
            "build": {
                "builder": "tools/buildlib/rust_arm.py",
                "rust_target": "thumbv8m.main-none-eabi",
            },
            "installer": {
                "builder": f"installer/{installer}/build.py",
                "script": f"installer/{installer}/main.lua",
            },
            "tests": {
                "driver": f"{directory}/tests/driver.py",
                "firmware_check": f"{directory}/tests/firmware.py",
                "suites": [f"tests/installers/{installer}"],
            },
            "firmware": {"url": f"https://example.invalid/{identifier}.bin"},
        },
    )


class AffectedTargets(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.targets = [
            fixture(self.root, "a-1", "family-a", "inject-a"),
            fixture(self.root, "a-2", "family-a", "inject-a"),
            fixture(self.root, "b-1", "family-b", "inject-b"),
        ]

    def selected(self, paths, previous_file=lambda path: None):
        targets, _ = affected_targets(self.targets, paths, self.root, previous_file)
        return [target.id for target in targets]

    def test_exact_firmware_changes_select_only_that_target(self):
        self.assertEqual(self.selected(["targets/a-2/bindings.rs"]), ["a-2"])

    def test_family_defaults_select_all_firmware_versions_in_family(self):
        self.assertEqual(self.selected(["targets/_families/family-a.toml"]), ["a-1", "a-2"])

    def test_device_port_selects_its_family(self):
        self.assertEqual(self.selected(["ports/family-a/ui.rs"]), ["a-1", "a-2"])

    def test_configured_port_consumer_is_selected_across_families(self):
        self.targets[2].data["port"] = "ports/family-a/mod.rs"
        self.assertEqual(self.selected(["ports/family-a/ui.rs"]), ["a-1", "a-2", "b-1"])

    def test_reused_firmware_binding_selects_every_declared_consumer(self):
        self.targets[2].data["bindings"] = "targets/a-1/bindings.rs"
        self.assertEqual(self.selected(["targets/a-1/bindings.rs"]), ["a-1", "b-1"])

    def test_injection_strategy_selects_only_its_consumers(self):
        self.assertEqual(self.selected(["installer/inject-b/main.lua"]), ["b-1"])
        self.targets[0].data["installer"]["builder"] = "installer/inject-b/build.py"
        self.assertEqual(self.selected(["installer/inject-b/helper.py"]), ["a-1", "b-1"])

    def test_installer_suite_uses_configured_paths(self):
        self.assertEqual(
            self.selected(["tests/installers/inject-a/test_container.py"]), ["a-1", "a-2"]
        )

    def test_shared_code_and_build_inputs_select_all_targets(self):
        for path in [
            "crates/device/src/ui.rs",
            "sdk/c/cube_plugin.h",
            "tools/build.py",
            "assets/cube.svg",
            "tests/platform/scenarios.py",
            "tests/support/arm_elf.py",
            "Cargo.lock",
            "rust-toolchain.toml",
            "requirements-dev.txt",
            "pyproject.toml",
            "targets/registry.toml",
            ".github/workflows/ci.yml",
        ]:
            with self.subTest(path=path):
                self.assertEqual(self.selected([path]), ["a-1", "a-2", "b-1"])

    def test_shared_port_and_installer_helpers_select_all_targets(self):
        for path in [
            "ports/common/timer.rs",
            "installer/common/ui.lua",
            "targets/_shared/layout.rs",
        ]:
            with self.subTest(path=path):
                self.assertEqual(self.selected([path]), ["a-1", "a-2", "b-1"])

    def test_documentation_and_common_unit_tests_need_no_device_build(self):
        self.assertEqual(
            self.selected(["README.md", "docs/BUILD.md", "tests/common/test_targets.py"]), []
        )

    def test_mixed_changes_are_deduplicated(self):
        self.assertEqual(
            self.selected(
                [
                    "targets/a-1/target.toml",
                    "targets/a-1/bindings.rs",
                    "installer/inject-b/main.lua",
                    "docs/BUILD.md",
                ]
            ),
            ["a-1", "b-1"],
        )

    def test_added_target_is_selected_and_deleted_target_is_not_built(self):
        self.targets.append(fixture(self.root, "c-1", "family-c", "inject-c"))
        self.assertEqual(
            self.selected(["targets/c-1/target.toml", "targets/deleted-1/target.toml"]), ["c-1"]
        )
        self.assertEqual(self.selected(["targets/deleted-1/bindings.rs"]), [])

    def test_target_specific_plugin_changes_follow_its_target_directory(self):
        self.assertEqual(self.selected(["plugins/feature/targets/a-2/main.c"]), ["a-2"])

    def test_plugin_common_sources_select_its_declared_targets(self):
        for identifier in ["a-1", "b-1"]:
            manifest = self.root / "plugins/feature/targets" / identifier / "manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"target": identifier}))
        self.assertEqual(self.selected(["plugins/feature/common/state.c"]), ["a-1", "b-1"])

    def test_deleted_legacy_plugin_manifest_uses_base_target(self):
        def old(path):
            return '{"target":"a-2"}' if path == "plugins/legacy/manifest.json" else None

        self.assertEqual(self.selected(["plugins/legacy/manifest.json"], old), ["a-2"])

    def test_legacy_plugin_target_change_selects_old_and_new_targets(self):
        manifest = self.root / "plugins/legacy/manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"target":"b-1"}')

        def old(path):
            return '{"target":"a-2"}' if path == "plugins/legacy/manifest.json" else None

        self.assertEqual(self.selected(["plugins/legacy/manifest.json"], old), ["a-2", "b-1"])

    def test_invalid_plugin_target_retains_full_coverage(self):
        manifest = self.root / "plugins/legacy/manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"target":[]}')
        self.assertEqual(self.selected(["plugins/legacy/manifest.json"]), ["a-1", "a-2", "b-1"])

    def test_unknown_sources_retain_full_coverage(self):
        self.assertEqual(self.selected(["new-runtime/entry.c"]), ["a-1", "a-2", "b-1"])

    def test_empty_selection_publishes_a_skippable_matrix(self):
        plan = selection(self.targets, ["docs/BUILD.md"], self.root)
        output, summary = self.root / "output", self.root / "summary"
        with (
            patch.dict(
                os.environ, {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
            ),
            redirect_stdout(io.StringIO()),
        ):
            publish(plan)
        values = dict(line.split("=", 1) for line in output.read_text().splitlines())
        self.assertEqual(values["has_targets"], "false")
        self.assertEqual(json.loads(values["matrix"]), {"include": []})
        self.assertIn("Selected targets: 0", summary.read_text())

    def test_full_selection_includes_matrix_toolchains_and_firmware_urls(self):
        plan = selection(self.targets)
        self.assertTrue(plan["has_targets"])
        self.assertEqual(len(plan["matrix"]["include"]), 3)
        self.assertEqual(plan["matrix"]["include"][2]["target"], "b-1")
        self.assertEqual(plan["matrix"]["include"][2]["rust_target"], "thumbv8m.main-none-eabi")


class GitRanges(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")
        self.write("targets/a-1/original.rs", "original")
        self.base = self.save("base")

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=CI fixture",
                "-c",
                "user.email=ci-fixture@example.invalid",
                *args,
            ],
            cwd=self.root,
            text=True,
            stderr=subprocess.PIPE,
        ).strip()

    def write(self, path, content):
        destination = self.root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content)

    def save(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def event_plan(self, name, event, *arguments):
        event_file = self.root / "event.json"
        event_file.write_text(json.dumps(event))
        targets = [
            fixture(self.root, "a-1", "family-a", "inject-a"),
            fixture(self.root, "a-2", "family-a", "inject-a"),
            fixture(self.root, "b-1", "family-b", "inject-b"),
        ]
        output = io.StringIO()
        with (
            patch.object(ci_targets, "ROOT", self.root),
            patch.object(ci_targets, "list_targets", return_value=targets),
            patch.dict(
                os.environ,
                {"GITHUB_EVENT_NAME": name, "GITHUB_EVENT_PATH": str(event_file)},
                clear=True,
            ),
            redirect_stdout(output),
        ):
            ci_targets.main(arguments)
        return json.loads(output.getvalue())

    def test_push_event_selects_changed_firmware(self):
        self.write("targets/b-1/bindings.rs", "binding")
        self.save("firmware change")
        plan = self.event_plan("push", {"before": self.base})
        self.assertEqual(plan["selected_targets"], ["b-1"])
        self.assertEqual(plan["mode"], "changed")

    def test_pr_event_with_only_docs_has_no_device_jobs(self):
        self.write("docs/BUILD.md", "documentation")
        self.save("docs change")
        plan = self.event_plan("pull_request", {"pull_request": {"base": {"sha": self.base}}})
        self.assertFalse(plan["has_targets"])
        self.assertEqual(plan["changed_files"], ["docs/BUILD.md"])

    def test_manual_event_runs_all_targets(self):
        plan = self.event_plan("workflow_dispatch", {})
        self.assertEqual(plan["selected_targets"], ["a-1", "a-2", "b-1"])
        self.assertEqual(plan["mode"], "all")

    def test_first_push_runs_all_targets(self):
        plan = self.event_plan("push", {"before": "0" * 40})
        self.assertEqual(plan["selected_targets"], ["a-1", "a-2", "b-1"])
        self.assertEqual(plan["mode"], "all")

    def test_missing_base_runs_all_targets_with_visible_reason(self):
        plan = self.event_plan("push", {"before": "f" * 40})
        self.assertEqual(plan["mode"], "all")
        self.assertEqual(plan["selected_targets"], ["a-1", "a-2", "b-1"])
        self.assertIn("unavailable", plan["reason"])

    def test_explicit_full_run_overrides_push_diff(self):
        plan = self.event_plan("push", {"before": self.base}, "--all")
        self.assertEqual(plan["mode"], "all")
        self.assertEqual(plan["selected_targets"], ["a-1", "a-2", "b-1"])

    def test_rename_reports_both_source_and_destination(self):
        destination = self.root / "targets/b-1/new.rs"
        destination.parent.mkdir(parents=True)
        (self.root / "targets/a-1/original.rs").rename(destination)
        head = self.save("rename")
        paths, _ = changed_paths(self.root, self.base, head)
        self.assertEqual(paths, ["targets/a-1/original.rs", "targets/b-1/new.rs"])

    def test_null_delimited_diff_preserves_spaces_and_newlines(self):
        path = "targets/a-1/a file\nwith newline.rs"
        self.write(path, "new")
        paths, _ = changed_paths(self.root, self.base, self.save("unusual path"))
        self.assertEqual(paths, [path])

    def test_pr_uses_merge_base_without_other_branch_changes(self):
        self.write("targets/b-1/main-only.rs", "main")
        base_tip = self.save("main changes")
        self.git("checkout", "-qb", "feature", self.base)
        self.write("targets/a-1/pr-only.rs", "feature")
        feature_tip = self.save("PR changes")
        paths, resolved = changed_paths(self.root, base_tip, feature_tip, merge_base=True)
        self.assertEqual(resolved, self.base)
        self.assertEqual(paths, ["targets/a-1/pr-only.rs"])

    def test_push_compares_exact_trees_across_diverged_history(self):
        self.write("targets/b-1/removed-by-push.rs", "main")
        before = self.save("before")
        self.git("checkout", "-qb", "replacement", self.base)
        self.write("targets/a-1/new-after-push.rs", "replacement")
        paths, _ = changed_paths(self.root, before, self.save("after"))
        self.assertEqual(paths, ["targets/a-1/new-after-push.rs", "targets/b-1/removed-by-push.rs"])

    def test_deleted_manifest_can_be_read_at_base(self):
        self.write("plugins/legacy/manifest.json", '{"target":"a-1"}')
        base = self.save("legacy plugin")
        (self.root / "plugins/legacy/manifest.json").unlink()
        self.save("remove plugin")
        reader = previous_reader(self.root, base)
        self.assertEqual(json.loads(reader("plugins/legacy/manifest.json"))["target"], "a-1")
        self.assertIsNone(reader("missing.json"))


if __name__ == "__main__":
    unittest.main()
