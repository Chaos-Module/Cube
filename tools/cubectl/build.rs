include!("../../tools/buildlib/rust_config.rs");
fn main() {
    generate("--emit-registry", "targets.rs");
}
