"""Per-target build state and shared process/report helpers."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import shlex
import subprocess
import tomllib

from .targets import Target


@dataclass
class BuildContext:
    target: Target
    firmware_path: Path
    zig: Path | None = None
    plugins: list | None = None

    @property
    def root(self):
        return self.target.root

    @property
    def output(self):
        return self.root / "dist" / self.target.id

    @property
    def work(self):
        return self.root / "work" / self.target.id

    @property
    def version(self):
        return tomllib.loads((self.root / "Cargo.toml").read_text())["workspace"]["package"][
            "version"
        ]

    def run(self, argv, **kwargs):
        print("+", shlex.join(map(str, argv)), flush=True)
        subprocess.run(list(map(str, argv)), check=True, cwd=self.root, **kwargs)

    def adapter(self, section):
        return self.target.module(
            self.target.data[section]["builder"], f"cube_{section}_{self.target.id}"
        )


def checksums(directory):
    paths = sorted(p for p in directory.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (directory / "SHA256SUMS").write_text(
        "".join(
            hashlib.sha256(p.read_bytes()).hexdigest()
            + "  "
            + p.relative_to(directory).as_posix()
            + "\n"
            for p in paths
        )
    )


def source_state(root):
    """A downloaded source ZIP has no Git metadata and remains buildable."""
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True
    )
    if revision.returncode:
        return {"source_revision": None, "source_dirty": None}
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True
    )
    return {
        "source_revision": revision.stdout.strip(),
        "source_dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else None,
    }
