# Freestanding Apple Mach-O compiler smoke

This fixture checks a narrow toolchain property: whether an x86-64 Linux host
can use Clang and `ld64.lld` to emit a minimal arm64 Mach-O executable whose
architecture, `LC_BUILD_VERSION` platform, and `LC_MAIN` entry point match the
requested target.

The C source is freestanding and uses no Apple SDK, headers, frameworks,
runtime, resource compiler, signing, packaging, or Apple API. A passing probe
does not demonstrate that an application can be built, that an Apple API is
available, or that any current or latest SDK is supported. Simulator-target
Mach-O output also does not imply that a simulator can run on Linux.

Run `scripts/probes/run-probes.sh --output-dir <empty-external-directory>` on
x86-64 Linux with Clang, `ld64.lld`, `llvm-readobj`, and `llvm-objdump` on
`PATH`. The runner emits one Mach-O file per target and a
`probe-results.json` record containing the host, compiler/linker versions,
commands, checks, and hashes. It fails if the host is not x86-64 Linux, if a
target does not validate, or if either negative test is accepted.

The target set is arm64 iOS and iOS Simulator, tvOS and tvOS Simulator,
watchOS and watchOS Simulator, visionOS (`xros`) and its simulator, plus
arm64 macOS (no x86_64 macOS: iNIX makes arm64 macOS apps only, 10.INIX-940).
The deployment versions are fixed probe inputs, not a statement about the
latest supported SDK or OS, and the macOS slice does not establish application
support.
