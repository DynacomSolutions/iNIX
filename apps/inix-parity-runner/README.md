# iNIX Parity Runner

Native macOS ARM64 (`arm64`) double-clickable AppKit test harness built on Linux with iNIX (`clang` + `ld64.lld` + `MacOSX.sdk` + `rcodesign`) and zero external runtime dependencies.

## Features

- **Real local macOS ARM64 parity checks:**
  1. Environment & Hardware Probe (`sw_vers`, `uname -m`, `spctl --status`, `csrutil status`, `xcode-select -p`)
  2. Self-Bundle & Resource Parity Check (`file`, `lipo -archs`, `otool -L`, `plutil -lint`, `AppIcon.icns`, `en-GB`/`th` localization resources)
  3. Gatekeeper & Code Signing Verification (`codesign --verify --deep --strict --verbose=2`, `spctl --assess`, optional quarantine `xattr` probe on a temporary copy)
  4. Installer Package Trust (`gk_mac_pkg_trust`: `pkgutil --check-signature`, Team ID pin, `spctl --assess --type install`; reports yellow `Needs Hardware` when no signed `.pkg` is provided)
  5. Offline Stapled Ticket Check (`gk_mac_offline`: `xcrun stapler validate -v` and `spctl --assess`; reports yellow `Needs Hardware` when no notarised target is provided)
  6. Xcode Resource Compiler Oracles (`xcode_resource_oracles`: bounded `xcrun` compile/probe runs for `scntool`, `ibtool`, `actool`, `momc`, `metal`, and `coremlc` with SHA-256 digests and monotonic `duration_ms`)
  7. GUI & Display Launch Check (AppKit window scale factor, CoreText English/Thai glyph shaping, main-thread responsiveness)
  8. Simulator Verification (`xcrun simctl list runtimes/devices`, gracefully marks `Warn`/`Skipped` when runtimes are absent)
  9. Apple Silicon Performance Baseline (`perf_baseline`: records monotonic `duration_ms`, chip model, macOS version, and Xcode version)
- **i18n out of the box:** Complete `en-GB` and `th` localization with a native vector country-flag dropdown language selector.
- **Drag-and-drop & picker:** Drop or select any `.app`, `.dmg`, or `.pkg` to assess alongside self-checks.
- **Report export & clipboard:** Copy Report JSON to clipboard or export timestamped JSON (`inix.parity-runner.report.v1.1`) + standalone HTML reports from the GUI or via `--headless --output <dir>`.
- **Deterministic icon:** Pure Python stdlib `scripts/generate_icns.py` produces a multi-resolution `AppIcon.icns`.

## Build

On Linux with iNIX toolchain paths:

```bash
INIX_LLVM_BIN=/path/to/llvm/bin \
INIX_MACOS_SDK=/path/to/MacOSX.sdk \
INIX_RCODESIGN=/path/to/rcodesign \
./apps/inix-parity-runner/build.sh --out ./dist --version 1.1.0 --build 1
```

On macOS:

```bash
./apps/inix-parity-runner/build.sh --out ./dist --version 1.1.0 --build 1
```

## Signing, Gatekeeper & Self-Update

Release builds dispatched from `main` are **Developer ID signed, Apple notarised, and stapled** 100% on Linux CI (`environment: macos-notarise` with `scripts/distribute/dist.py release-macos --mode real --applications-link`). Non-`main` dispatches stay ad-hoc signed for dry-run testing without secrets.

The app includes built-in self-update (reading `CFBundleShortVersionString` and `CFBundleVersion` dynamically from `Info.plist`). Updates are downloaded over HTTPS from published non-prerelease GitHub Releases (`inix-parity-runner-v*`), verified against `SHA256SUMS`, checked for matching bundle identifier, pinned Team ID (`codesign --verify --deep --strict -R=...`), and Gatekeeper (`spctl --assess --type execute`), and swapped atomically after verifying the install location is writable and not App Translocated.

Set `INIX_REQUIRE_SIGN=1` (used in the ad-hoc non-`main` path) to make `build.sh` fail if signing tooling is unavailable instead of producing an unsigned bundle.

## Offline self-tests

```bash
python3 -I apps/inix-parity-runner/scripts/selftest.py
bash -n apps/inix-parity-runner/build.sh
```
