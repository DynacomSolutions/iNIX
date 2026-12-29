# iNIX Parity Runner

Native macOS ARM64 (`arm64`) double-clickable AppKit test harness built on Linux with iNIX (`clang` + `ld64.lld` + `MacOSX.sdk` + `rcodesign`) and zero external runtime dependencies.

## Features

- **Real local macOS ARM64 parity checks:**
  1. Environment & Hardware Probe (`sw_vers`, `uname -m`, `spctl --status`, `csrutil status`, `xcode-select -p`)
  2. Self-Bundle & Resource Parity Check (`file`, `lipo -archs`, `otool -L`, `plutil -lint`, `AppIcon.icns`, `en-GB`/`th` localization resources)
  3. Gatekeeper & Code Signing Verification (`codesign --verify --deep --strict --verbose=2`, `spctl --assess`, optional quarantine `xattr` probe on a temporary copy)
  4. GUI & Display Launch Check (AppKit window scale factor, CoreText English/Thai glyph shaping, main-thread responsiveness)
  5. Simulator Verification (`xcrun simctl list runtimes/devices`, gracefully marks `Warn`/`Skipped` when runtimes are absent)
- **i18n out of the box:** Complete `en-GB` and `th` localization with a native vector country-flag dropdown language selector.
- **Drag-and-drop & picker:** Drop or select any `.app`, `.dmg`, or `.pkg` to assess alongside self-checks.
- **Report export:** Export timestamped JSON + standalone HTML reports from the GUI or via `--headless --output <dir>`.
- **Deterministic icon:** Pure Python stdlib `scripts/generate_icns.py` produces a multi-resolution `AppIcon.icns`.

## Build

On Linux with iNIX toolchain paths:

```bash
INIX_LLVM_BIN=/path/to/llvm/bin \
INIX_MACOS_SDK=/path/to/MacOSX.sdk \
INIX_RCODESIGN=/path/to/rcodesign \
./apps/inix-parity-runner/build.sh --out ./dist --version 1.0.0 --build 1
```

On macOS:

```bash
./apps/inix-parity-runner/build.sh --out ./dist --version 1.0.0 --build 1
```

## Signing & Gatekeeper

CI release builds are **ad-hoc signed** and **not notarised**. Because macOS Gatekeeper rejects ad-hoc signed apps downloaded from the internet, use right-click **Open** or clear the quarantine attribute before launch:

```bash
xattr -dr com.apple.quarantine "iNIX Parity Runner.app"
```

Set `INIX_REQUIRE_SIGN=1` (enabled in the release workflow) to make `build.sh` fail if signing tooling is unavailable instead of producing an unsigned bundle.

## Offline self-tests

```bash
python3 -I apps/inix-parity-runner/scripts/selftest.py
bash -n apps/inix-parity-runner/build.sh
```
