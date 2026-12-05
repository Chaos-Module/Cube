include!("../../tools/buildlib/rust_config.rs");
fn main() {
    generate("--emit-device", "target.rs");
}
