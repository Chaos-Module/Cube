#!/usr/bin/env python3
"""Select the exact targets affected by a Git change range for CI."""

import argparse
from functools import lru_cache
import json
import os
from pathlib import Path, PurePosixPath
import subprocess

from buildlib.targets import ROOT, list_targets, matrix_for

SHARED_DIRECTORIES = (
    "crates/",
    "sdk/",
    "tools/",
    "assets/",
    ".github/",
    "tests/platform/",
    "tests/support/",
    "ports/common/",
    "ports/shared/",
    "installer/common/",
    "installer/shared/",
    "targets/common/",
    "targets/_shared/",
)
SHARED_FILES = {
    "Cargo.toml",
    "Cargo.lock",
    "rust-toolchain.toml",
    "requirements-dev.txt",
    "pyproject.toml",
    "targets/registry.toml",
}
DOCUMENTS = {"README.md", "AGENTS.md", "THIRD_PARTY_NOTICES.md", "LICENSE", "CONTRIBUTING.md"}


def under(path, directory):
    return path == directory.rstrip("/") or path.startswith(directory.rstrip("/") + "/")


def configured_dependencies(target, path):
    """Honor configured consumers even when they share another family's files."""
    data = target.data
    files = [data[key] for key in ("port", "bindings", "signatures", "fingerprints")]
    for section, keys in (
        ("build", ("builder", "linker_script", "c_entry")),
        ("installer", ("builder", "script")),
        ("tests", ("driver", "firmware_check")),
    ):
        files.extend(data[section][key] for key in keys if data[section].get(key))
    # Sibling implementation files belong to a selected module/driver. Shared
    # files outside these scopes live in common/ or in an explicit config path.
    scopes = [str(PurePosixPath(file).parent) for file in files]
    scopes.extend(data["tests"]["suites"])
    return path in files or any(scope != "." and under(path, scope) for scope in scopes)


def plugin_targets(root, project, known, previous_file):
    directory = root / "plugins" / project
    result = {path.parent.name for path in directory.glob("targets/*/manifest.json")} & known
    manifest = f"plugins/{project}/manifest.json"
    current = root / manifest
    contents = [current.read_text() if current.is_file() else None, previous_file(manifest)]
    for content in contents:
        if content is None:
            continue
        try:
            identifier = json.loads(content)["target"]
        except (ValueError, KeyError, TypeError):
            return known.copy()
        if not isinstance(identifier, str):
            return known.copy()
        if identifier in known:
            result.add(identifier)
    # A plugin-level shared directory without its own target manifests may be
    # consumed by other projects; retain full coverage for that unknown case.
    return result or known.copy()


def affected_targets(targets, paths, root=ROOT, previous_file=lambda path: None):
    known = {target.id for target in targets}
    reasons = {}
    for path in sorted(set(paths)):
        parts = PurePosixPath(path).parts
        matched = {target.id for target in targets if configured_dependencies(target, path)}
        if path in SHARED_FILES or path.startswith(SHARED_DIRECTORIES):
            matched = known.copy()
        elif path.startswith("docs/") or path in DOCUMENTS or path.startswith("tests/common/"):
            pass
        elif len(parts) >= 3 and parts[:2] == ("targets", "_families"):
            family = PurePosixPath(parts[2]).stem
            matched.update(target.id for target in targets if target.data["family"] == family)
        elif len(parts) >= 2 and parts[0] == "targets":
            if parts[1] in known:
                matched.add(parts[1])
            # Removed or not-yet-registered targets have no build job.
        elif len(parts) >= 2 and parts[0] == "ports":
            matched.update(target.id for target in targets if target.data["family"] == parts[1])
        elif path.startswith(("installer/", "tests/installers/")):
            pass  # Configured implementation/suite scopes were matched above.
        elif len(parts) >= 4 and parts[0] == "plugins" and parts[2] == "targets":
            if parts[3] in known:
                matched.add(parts[3])
        elif len(parts) >= 2 and parts[0] == "plugins":
            matched.update(plugin_targets(Path(root), parts[1], known, previous_file))
        elif not matched:
            matched = known.copy()  # Unknown source paths must not silently skip builds.
        for identifier in sorted(matched):
            reasons.setdefault(identifier, []).append(path)
    selected = [target for target in targets if target.id in reasons]
    return selected, reasons


def commit(root, revision):
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
        cwd=root,
        text=True,
        stderr=subprocess.PIPE,
    ).strip()


def changed_paths(root, base, head="HEAD", merge_base=False):
    base, head = commit(root, base), commit(root, head)
    if merge_base:
        base = subprocess.check_output(
            ["git", "merge-base", base, head], cwd=root, text=True, stderr=subprocess.PIPE
        ).strip()
    output = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, head, "--"],
        cwd=root,
        stderr=subprocess.PIPE,
    )
    # --no-renames exposes both old and new paths; -z preserves spaces/newlines.
    return sorted({os.fsdecode(path) for path in output.split(b"\0") if path}), base


def previous_reader(root, base):
    @lru_cache(maxsize=None)
    def read(path):
        result = subprocess.run(
            ["git", "show", f"{base}:{path}"], cwd=root, capture_output=True, text=True
        )
        return result.stdout if result.returncode == 0 else None

    return read


def selection(targets, paths=None, root=ROOT, previous_file=lambda path: None, reason="full run"):
    if paths is None:
        selected = targets
        reasons = {target.id: [reason] for target in targets}
    else:
        selected, reasons = affected_targets(targets, paths, root, previous_file)
    return {
        "mode": "all" if paths is None else "changed",
        "reason": reason,
        "changed_files": paths,
        "selected_targets": [target.id for target in selected],
        "has_targets": bool(selected),
        "matrix": matrix_for(selected),
        "reasons": reasons,
    }


def publish(plan):
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write("matrix=" + json.dumps(plan["matrix"], separators=(",", ":")) + "\n")
            stream.write("has_targets=" + str(plan["has_targets"]).lower() + "\n")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write("### Target selection\n\n")
            stream.write(
                f"Mode: {plan['mode']}. Selected targets: {len(plan['selected_targets'])}.\n\n"
            )
            stream.write("```json\n" + json.dumps(plan, ensure_ascii=True, indent=2) + "\n```\n")
    print(json.dumps(plan, ensure_ascii=True, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="build all registered targets")
    group.add_argument("--base", help="compare this Git revision with --head")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument(
        "--merge-base", action="store_true", help="compare PR changes from their common ancestor"
    )
    args = parser.parse_args(argv)
    targets = list_targets()
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    event = (
        json.loads(Path(event_path).read_text())
        if event_path and not args.base and not args.all
        else {}
    )
    base = args.base
    use_merge_base = args.merge_base
    if not args.all and not base:
        if event_name == "pull_request":
            base = event["pull_request"]["base"]["sha"]
            use_merge_base = True
        elif event_name == "push":
            base = event.get("before")
    if args.all or not base or set(base) == {"0"}:
        reason = "manual or initial/full run"
        plan = selection(targets, reason=reason)
    else:
        try:
            paths, resolved_base = changed_paths(ROOT, base, args.head, use_merge_base)
        except subprocess.CalledProcessError:
            plan = selection(targets, reason="Git comparison unavailable; running all targets")
        else:
            plan = selection(
                targets,
                paths,
                root=ROOT,
                previous_file=previous_reader(ROOT, resolved_base),
                reason=f"changes since {resolved_base}",
            )
    publish(plan)


if __name__ == "__main__":
    main()
