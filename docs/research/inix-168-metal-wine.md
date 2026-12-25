# 4.INIX-168: Apple Metal Developer Tools for Windows under Wine on Linux

Verdict: pass for the compile and link stages. Apple's own `metal.exe` and `metallib.exe` (Metal Developer Tools 6.2 for Windows, metal 32023.850) run under a portable Wine 11.19 on x86-64 Linux with no network and compile general MSL to AIR and metallib for macOS, iOS, iOS simulator, tvOS and visionOS. The output for the three 4.INIX-021 fixtures is not byte equal to the macOS VM oracle, but is canonically equal to it. Nothing was loaded by Metal on Apple hardware.

Evidence: `docs/research/evidence/inix-168-evidence.json` (generated from a clean commit by `scripts/metal-wine/make_evidence.py`, which re-runs the whole chain). Run record: `docs/research/artifacts/inix-168/manifest.json` with every output under `docs/research/artifacts/inix-168/out/`.

## 1. Installer

`Metal_Developer_Tools6.2Windows.exe`: 339551184 bytes, sha256 `f6f24c4b1fecd69f9495d302837b0edc55b2c4a209ba072e53dd9b5d00c6327e` (the owner's download from 4.INIX-107; never committed). The file was only read.

Authenticode (`scripts/metal-wine/authenticode.py`, standard library plus `openssl`; `osslsigncode` is not installed). The script recomputes the PE Authenticode SHA-256 (skipping the checksum, the certificate directory entry and the certificate table), compares it with the digest signed inside the PKCS#7 `SpcIndirectDataContent`, checks the signer's RSA signature over the signed attributes and the message digest by hand (`openssl cms` rejects the Authenticode content type), and verifies the chain with the system roots.

| Check | Result |
|---|---|
| PE digest (SHA-256 `9ec59afcc85217f26b5a39bbd36181362abb884a2d9239bc60fa431bb2f3526e`) equals the signed digest | yes |
| Message digest of the signed content | matches |
| Signer RSA signature (first SignerInfo, SHA-1 digest) | valid |
| Signer | `C=US, ST=California, L=Cupertino, O=Apple Inc., CN=Apple Inc.` |
| Issuer | `DigiCert Trusted G4 Code Signing RSA4096 SHA384 2021 CA1`, valid 2026-01-16 to 2027-03-12 |
| Chain to the system trust store (DigiCert Trusted Root G4), expiry not judged | OK |
| Timestamp | countersignature dated 2026-02-25 20:00:34 UTC (the signing certificate was valid then) |

Not checked: a nested second (SHA-256) signature, and the timestamp countersignature's own chain. Result: Apple-signed.

## 2. Unpacking

`7zz x` (7-Zip 26.04) reads the NSIS container without running it: 263 files, 1.8 GB, in `.data/.../scratch/inix-168/unpack/` (never committed). Layout: `bin/` holds 43 KB launchers (`metal.exe`, `metallib.exe`, `metal-*.exe`, `TextureConverter.exe`); the real tools and their DLLs (`applegpu-nt.dll`, `igc.dll`, `MTLPasses.dll`, `wrapper-nt.dll`, AMD and Intel GPU back ends) are in `metal/32023/bin` and `metal/32023/lib`, with the Metal headers (`metal_stdlib`) under `metal/32023/lib/clang/32023.850/include/metal`. The launchers start the real tools from there, so no registry entry or install step was needed. `README.md` says the tools should match the OS SDK you target (6.2 is for Xcode 26.2).

## 3. Wine

Kron4ek Wine-Builds 11.19 (`wine-11.19-amd64.tar.xz`, tag 11.19, 2026-10-03): <https://github.com/Kron4ek/Wine-Builds/releases/download/11.19/wine-11.19-amd64.tar.xz>, 101940736 bytes, sha256 `40068b3825887224d4b95364e3f49342d4bf7efac5486614b8bc4e7173bbef3e`, equal to the digest the GitHub release API reports. Unpacked into scratch; no sudo and no system package. `WINEPREFIX` is in scratch, created by `wineboot -i`, with `WINEDLLOVERRIDES=mscoree,mshtml=d` (no Mono or Gecko download) and `DISPLAY` empty.

Both tools run with no extra setup: `metal.exe --version` prints `Apple metal version 32023.850 (metalfe-custom-windows)` and `metallib.exe` is `AIR-LLD 32023.850`.

Isolation. `scripts/metal-wine/run.py` starts every tool in `unshare -U --map-user=$(id -u) -n`: a user and network namespace with only a down loopback interface, which works without sudo (plain `unshare --net` fails with "Operation not permitted" on this host; `-r` would map to root, which Wine refuses for a user-owned prefix). Each run is also in `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M` and under `timeout`. The Windows path of the source is fixed through a `m:` drive in the prefix, so the source path inside the AIR does not depend on the work directory.

## 4. Corpus and results

`examples/metal-wine-corpus/` (five MSL files and `cases.json`) plus the 021 fixture `examples/appletools-fixtures/Shader.metal`. `cases.json` lists 22 positive and 6 negative runs. Each positive run is `metal.exe <flags> -c X.metal -o X.air` followed by `metallib.exe X.air -o X.metallib`. A Windows install has no SDK, so the deployment target must be given with `-m<os>-version-min=` or `-target air64-apple-<os><ver>`; without it `metal` defaults to `air64_v22-apple-macosx10.15.0` and Metal 2.2.

| Source | What it covers | Targets and standards that compiled |
|---|---|---|
| `Shader.metal` (021 fixture) | one compute kernel | macOS 26 and iOS 26 (default Metal 4.0); macOS 26 with `-std=metal3.0` (AIR only, as in the oracle) |
| `compute.metal` | two kernels, threadgroup memory, barriers | macOS 14 Metal 3.0 and 3.1, macOS 15 Metal 3.2, macOS 26, iOS 26, iOS simulator 26, tvOS 26, visionOS 26 at Metal 4.0 |
| `render.metal` | vertex and fragment, `[[stage_in]]`, texture, sampler | macOS 26, tvOS 26, visionOS 26 (Metal 4.0), iOS 17.4 (Metal 3.1) |
| `argbuf.metal` | argument buffer struct with buffer, constant and texture members | macOS 26 (Metal 4.0), iOS 16 (Metal 3.0) |
| `fconst.metal` | `function_constant` bool and float | macOS 26, tvOS 26 |
| `mesh.metal` | `[[mesh]]` function and fragment | macOS 13 (Metal 3.0), iOS 17 (Metal 3.1), visionOS 26 (Metal 4.0) |

All 22 compile and link. The triples are `air64_v25` (Metal 3.0), `v26` (3.1), `v27` (3.2) and `v28` (4.0) with `macosx`, `ios`, `ios-simulator`, `tvos` and `xros`. The libraries carry the right OS byte (0x81 macOS, 0x82 iOS, 0x83 tvOS, 0x87 iOS simulator, 0x8b visionOS), the right function names and types (`vertex`, `fragment`, `kernel`, `mesh`; type 7 is the mesh function) and a per-function SHA-256 that matches that function's module. A run takes about 11 s a case (the whole corpus about 5 min). Two runs of the full corpus gave identical hashes for every `.air` and `.metallib`, so the tools are deterministic through Wine. Not covered: Mac Catalyst, watchOS, Metal 4 tensors and machine-learning types, binary archives, `metal-pack`, debug info, and `TextureConverter.exe`.

Negative cases (all fail as required, each with an error line from the tool): a syntax error (`error: expected expression`); `-target x86_64-pc-linux-gnu` (the Metal headers are not found); an unknown OS (`getLangStandardForKind() on unspecified kind`); `-std=metal9.9`; `-std=c++17` (`not allowed with 'Metal'`); and a `metallib` run on a file that is not bitcode (`Invalid bitcode file!`). `scripts/metal-wine/selftest.py` also checks that `verify.py` rejects a negative that succeeded, a positive that failed, a wrong triple, a wrong function list, corrupt bitcode, a changed output, a missing case and a non-reproduced hash.

## 5. Comparison with the macOS VM oracle

Reference: `docs/research/artifacts/inix-021/oracle/` (run 39033163965, Xcode 26.0, metal 32023.830). The Windows tool is 32023.850, so a byte match was not expected.

| Output | Byte equal | Canonically equal | Header equal |
|---|---|---|---|
| `fixture-macos.air` against `shader-macosx.air` | no (3504 against 3568 bytes) | yes | |
| `fixture-ios.air` against `shader-iphoneos.air` | no | yes | |
| `fixture-macos-metal3.air` against `shader-macosx-metal3.air` | no | yes | |
| `fixture-macos.metallib` against `shader-macosx.metallib` | no | bitcode yes | yes |
| `fixture-ios.metallib` against `shader-iphoneos.metallib` | no | bitcode yes | yes |

"Canonically" means the 4.INIX-021 comparison (`metal.canon_ll`: metadata resolved to trees, so numbering and order do not matter; the compiler ident is ignored) with two more normalisations. The library header equal means platform word, library version 2.9, OS byte and version, function name, type, AIR 2.8 and Metal 4.0 versions, and a valid hash. The three differences that account for every byte difference:

1. The embedded source path. The oracle's was overwritten by a neutral same-length path before committing (see 4.INIX-021); ours is `M:\Shader.metal`.
2. The compiler ident (`metalfe-32023.830.2` against `metalfe-custom-windows` 32023.850).
3. The module flag `SDK Version [26, 0]`, which the macOS compiler adds from the SDK and the Windows tool, having no SDK, does not write. The three `air.max_*` limits and `framebuffer_fetch_enable` are equal.

The instructions, function metadata, language version and target triple are identical. This also answers 4.INIX-021's open question about the front end: Apple's own front end now produces the AIR that the Python prototype could only imitate for one kernel. The prototype in `scripts/appletools/` stays as the back-half check.

## 6. Licence and limits

No Apple binary, DLL, header or installer content is committed: the repository holds only our own MSL sources, the scripts, the manifest (hashes and metadata) and the compiled `.air` and `.metallib` outputs (about 340 KB, produced from our own sources; they contain the Apple compiler ident). The installer's `LICENSE.txt` (Apple Software Licence Agreement for Metal Developer Tools for Windows) grants a licence to install, internally use and test the software "for the sole purpose of processing textures and shaders on Windows systems owned or controlled by you", and forbids copying (except as permitted), decompiling and modification. Whether running the tools under Wine on Linux counts as a Windows system is a licensing question; this investigation does not decide it (the board scopes licensing out), but any redistribution of the tools, or a hosted service that runs them, needs legal review first. The owner downloaded the installer with an Apple sign-in; the pipeline must keep taking it from the owner's own copy.

## 7. Gaps

- Nothing was loaded by a Metal device: whether Apple's runtime accepts these libraries is unverified (4.INIX-126 covers a macOS VM load test; it can now use these Windows-tool outputs as well).
- No SDK: headers are the tool's own `metal_stdlib`, so MSL that includes Apple SDK headers outside the Metal library is untested.
- Only 6.2 (Xcode 26.2) was tried; its version drifts from the Xcode in the oracle (830 against 850).
- The pipeline does not call the route yet (new 4.INIX-169); `TextureConverter.exe` is not tried (new 4.INIX-170).
