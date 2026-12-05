// SPDX-License-Identifier: AGPL-3.0-only
// Shared by device and desktop build scripts; target parsing has one implementation.
fn generate(mode: &str, output: &str) {
    use std::{env, fs, path::Path, process::Command};
    let manifest = env::var("CARGO_MANIFEST_DIR").unwrap();
    let root = Path::new(&manifest).parent().unwrap().parent().unwrap();
    for directory in ["targets", "ports", "tools/buildlib", "tools/targets.py"] {
        println!("cargo:rerun-if-changed={}", root.join(directory).display());
    }
    println!("cargo:rerun-if-env-changed=CUBE_TARGET");
    println!("cargo:rerun-if-env-changed=PYTHON");
    let mut command = Command::new(env::var("PYTHON").unwrap_or_else(|_| "python3".into()));
    command.arg(root.join("tools/targets.py")).arg(mode);
    if mode == "--emit-device" {
        if let Ok(target) = env::var("CUBE_TARGET") {
            command.args(["--target", &target]);
        }
    }
    let result = command
        .output()
        .expect("Python 3.11+ is required to load the target registry");
    assert!(
        result.status.success(),
        "target configuration failed: {}",
        String::from_utf8_lossy(&result.stderr)
    );
    fs::write(
        Path::new(&env::var("OUT_DIR").unwrap()).join(output),
        result.stdout,
    )
    .unwrap();
}
