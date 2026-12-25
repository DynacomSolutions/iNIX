fn main() {
    println!("cargo:rerun-if-changed=csrc/probe.c");
    println!("cargo:rerun-if-changed=csrc/probe.cpp");
    cc::Build::new().file("csrc/probe.c").compile("probe");
    // 10.INIX-773: C++ through CXX_<triple> (scripts/cargo-apple/bin/<triple>-c++); the cc crate links libc++ for Apple targets.
    cc::Build::new().cpp(true).file("csrc/probe.cpp").compile("probecxx");
}
