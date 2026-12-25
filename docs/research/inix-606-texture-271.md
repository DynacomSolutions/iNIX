# 4.INIX-606: TextureConverter 27.1 against the native writer

Date 2026-10-31. Question: 4.INIX-587b found 136 of 8897 functions of TextureConverter changed from Xcode 27.0 (27A266a) to 27.1 (27A9275), BC6/BC7 `emit_block` and `map_colors` among them. The native writer `tc27` was fitted to 27.0 and 26.0, and CI uses the 27.1 Cirrus image. Does 27.1 need its own mode?

**Answer: no. The 27.1 tool is the 27.0 tool rebuilt in another build directory. None of the 136 functions changes output. Every 27.1 output on the fixtures and the five labs is byte-equal to the committed 27.0 output. `tc27 --xcode=27.1` is accepted as the 27.0 writer and is gated like it.**

## 1. Which of the 136 functions affect output: none

`refit.py diff --tool TextureConverter --old 27.0 --new 27.1` (Cirrus `:27` and `:27.1`, no Mac) was rerun, and each changed function's normalised listing was compared line by line, old against new:

- All 136 functions have the same length and the same opcodes in both releases.
- The listings differ on 452 lines, all of them `add xN, -> str:"..."`: the address of a C string. In every case the string is a source path under Apple's build directory, `/AppleInternal/Library/BuildRoots/4~CWSJugAJ.../TemporaryDirectory.RXTpdl/` in 27.0 and `/AppleInternal/Library/BuildRoots/4~CWf7ugD9.../TemporaryDirectory.4mv3iD/` in 27.1. Once that directory is masked, 0 lines differ.
- These are the `__FILE__` arguments of NVTT's `nvCheck`/`nvDebugCheck` assertions (`.../nvidia-texture-tools/src/bc6h/bits.h`, `bc7/avpcl_*.cpp`, `nvimage/FloatImage.cpp`, ...). The path is used only in the message of a failed assertion. It never reaches a written texture.
- The same holds for the six non-texture functions 4.INIX-587b listed: AssetCatalogFoundation (1), AssetCatalogKit (2) and IDEInterfaceBuilderKit (3) are build-directory-only too (Swift `#file`).

Byte proof (`refit.py bytes`, `docs/research/artifacts/inix-606/texture-converter-27.0-27.1-bytes.json`):

- Both files are 7 367 328 bytes. sha256 is `f890de37...1341` for 27.0 and `9f551053...e271` for 27.1. They have the same section headers, and the version string is `5.0.220200` in both.
- 6 607 bytes differ in the raw files. With the build directory masked (the two directories have the same length), 990 bytes still differ: 16 in `LC_UUID` and 974 in the code signature. Nothing else differs.
- Both binaries link only system libraries (CoreFoundation, AppKit, Metal, Accelerate, ImageIO, libc++, libSystem, ...), so nothing in the Xcode app can make them behave differently. A difference could come only from macOS. The oracle runs on one macOS, 26.5 (25F71), for both binaries (section 2).

The refit engine now records this class itself. A listing that differs only in the build directory is counted under `build_root_only`, not as changed. With that, all four tools of the gate (TextureConverter, actool, ibtool, momc) are `relinked` from 27.0 to 27.1, and TextureConverter shows `build_root_only: 136`, `changed: 0`. The committed report is `docs/research/artifacts/inix-587/refit-27.0-27.1.json`.

## 2. Mac oracle: the 27.1 binary against the installed 27.0 one

Run [41136181665](https://github.com/DynacomSolutions/iNIX/actions/runs/41136181665): `apple-tools-oracle.yml` with mode `texture-271` and runner `xcode27`, on runner `mac-vm-apple-xcode27-runner-kpb7h`. The pool has Xcode 27.0 (27A266a) installed on macOS 26.5 (25F71). The 27.1 binary from the Cirrus image went to the runner through the draft release `inix-606-oracle`, which was deleted after the run. `scripts/texture-native/oracle606.sh` runs the 69 fixture cases and the 335 lab cases through both binaries on the same machine. `oracle606_compare.py` compares the results:

| List | Cases | Exit codes equal | Files written | 27.1 = installed 27.0 | 27.1 = committed 27.0 | Differ |
|---|---|---|---|---|---|---|
| fixtures | 69 | 69 | 68 | 68 | 68 | 0 |
| gamma | 14 | 14 | 14 | 14 | 14 | 0 |
| mips | 30 | 30 | 30 | 30 | 30 | 0 |
| enc | 104 | 104 | 104 | 104 | 104 | 0 |
| hdr | 37 | 37 | 37 | 37 | 37 | 0 |
| curves | 150 | 150 | 142 | 141 | 141 | 0, plus 1 that varies |

The one case outside the counts is `lab-a-BC1-Fastest`, which varies from run to run. The installed 27.0 binary does not reproduce its own committed 27.0 file either: 6 bytes are off, against 7 for 27.1, and the two runs are 5 bytes apart. This is the uninitialised-stack read of `QuickCompress::compressDXT1a` found in 4.INIX-582, and `tc27` refuses the case in every mode. The sha256 of all 395 written 27.1 outputs is in `docs/research/artifacts/inix-606/oracle606-41136181665.json`. Runner cell `texture-271-equal` checks offline that each one still equals the committed 27.0 file.

## 3. Counts per mode (tc27 against the committed oracle; equal / refused / different)

Local run, `INIX_TC27=... ci_oracle.py` (the `texture-oracle` gate, now with a 27.1 lane):

| Mode | Fixtures (69) | gamma | mips | enc | hdr | curves |
|---|---|---|---|---|---|---|
| `--xcode=27` (27.0) | 68 / 0 / 0, 1 no-oracle | 14/0/0 | 30/0/0 | 104/0/0 | 36/1/0 | 141/1/0 |
| `--xcode=27.1` | 68 / 0 / 0, 1 no-oracle | 14/0/0 | 30/0/0 | 104/0/0 | 36/1/0 | 141/1/0 |
| `--xcode=26` (26.0) | 64 / 4 / 0, 1 no-oracle | 14/0/0 | 30/0/0 | 102/2/0 | 36/1/0 | 140/10/0 |

The 27.1 lane compares with the 27.0 oracle directories. Section 2 shows those directories are the 27.1 output.

## 4. Changes

- `scripts/sdk/refit.py`: `build_root_only` class (`BUILD_ROOT`); `bytes` command (a byte compare with the build directory masked); `compact` command (the committed form of a multi-tool `diff`, used for both reports); self-test cases for build directories and for the regenerated reports.
- `docs/research/artifacts/inix-587/refit-26.0-27.0.json`: regenerated with the current engine (nameless functions paired by listing). Named binaries are unchanged. AssetCatalogFoundation changed 4154 to 4152. IDEInterfaceBuilderKit went from added/removed/changed 854/290/11658 to 844/280/11657. IBCocoaBuildSupport is now `relinked`. Every row adds up: unchanged + changed + build_root_only + removed = old. The self-test checks this.
- `docs/research/artifacts/inix-587/refit-27.0-27.1.json`: regenerated, with all four tools `relinked`.
- `scripts/sdk/lazy_sdks.py`: the retry path of `Registry.blob` named `http.client.HTTPException`, but the module's own `http()` helper shadowed the `http` package. A dropped transfer therefore raised `AttributeError` instead of retrying. That happened in the first 27.1 extraction here. The package is now imported as `httpclient`.
- `tc27 --xcode=27.1` is accepted (the 27.0 writer). `selftest.py` passes `TC27_XCODE` through and takes `TC27_ORACLE`. `ci_oracle.py` adds the 27.1 lane for the fixtures and all labs.
- `apple-tools-oracle.yml` job `texture-271` and `scripts/texture-native/oracle606.sh`: the oracle of section 2. It is listed in the texture Mac inventory as fixture-only. `mac_inventory.py` now also sees selectors with digits.

## 5. Gaps

- The oracle ran on macOS 26.5, the pool's host. The 27.1 Cirrus image may ship another macOS, and its ImageIO (PNG decode) or libm could differ. Those are macOS libraries, not Xcode ones, and the 27.0 fixtures carry the same dependency. The Linux path does not use them.
- This pull request is stacked on #620 (`inix-587b`) and on the texture stack tip `inix-601` (#608), which holds the 26.0 and 27.0 writer. One conflict in `inix-545-native-textureconverter.md` was resolved by keeping both sections.
