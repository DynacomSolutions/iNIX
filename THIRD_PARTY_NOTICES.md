# Third-Party Notices

This repository incorporates or fetches third-party open-source software components. Each component remains subject to its own upstream licence.

iNIX does not bundle or redistribute proprietary Apple SDKs, runtime libraries, or Apple developer tools. Users supply or populate their own local root at runtime under the applicable vendor terms. In particular, `scripts/metal-wine/` wraps a user-supplied `Metal_Developer_Tools*.exe` installer (or private CI cache) and bundles or redistributes zero Apple binaries.

## Components Under `GPL-2.0-only` in This Repository

The following directories contain patches to QEMU or a QEMU TCG plugin (`qemu-plugin.h`) and are licensed under the GNU General Public License, version 2 only (`GPL-2.0-only`):

- `scripts/darwinuser/qemu/patches/`: Local patch series applied to QEMU `11.1.3` (`aarch64-linux-user`). See [scripts/darwinuser/qemu/patches/COPYING](scripts/darwinuser/qemu/patches/COPYING) and [scripts/darwinuser/qemu/patches/README.md](scripts/darwinuser/qemu/patches/README.md).
- `scripts/darwinuser/dxtrap/`: QEMU user-mode TCG plugin (`dxtrap.so`). See [scripts/darwinuser/dxtrap/COPYING](scripts/darwinuser/dxtrap/COPYING) and [scripts/darwinuser/dxtrap/README.md](scripts/darwinuser/dxtrap/README.md).

## Third-Party Source in This Repository

Each folder keeps the licence text of its project. The Metal shader corpus is test input: `examples/metal-real-corpus/pins.json` records the commit and the hash of each file.

| Component | Version | Upstream | Licence | Path |
| --- | --- | --- | --- | --- |
| MetalPetal | `f9b78897bd42` | https://github.com/MetalPetal/MetalPetal | MIT | `examples/metal-real-corpus/MetalPetal/` (LICENSE) |
| GPUImage3 | `84466fc344e1` | https://github.com/BradLarson/GPUImage3 | BSD-3-Clause | `examples/metal-real-corpus/GPUImage3/` (License.txt) |
| Inferno | `a40c7a0bdec0` | https://github.com/twostraws/Inferno | MIT | `examples/metal-real-corpus/Inferno/` (LICENSE) |
| sample-metal | `0003824a5251` | https://github.com/dehesa/sample-metal | MIT | `examples/metal-real-corpus/sample-metal/` (LICENSE) |
| Forge | `04109c856237` | https://github.com/hollance/Forge | MIT | `examples/metal-real-corpus/Forge/` (LICENSE.txt) |
| llama.cpp | `0ac1a7fd35c1` | https://github.com/ggml-org/llama.cpp | MIT | `examples/metal-real-corpus/llama.cpp/` (LICENSE) |
| mlx | `a21f892a6e8e` | https://github.com/ml-explore/mlx | MIT | `examples/metal-real-corpus/mlx/` (LICENSE) |
| omarchy-apple-dev | Adapted code | https://github.com/joshuaswarren/omarchy-apple-dev | MIT | `scripts/appintents/` (LICENSE.omarchy-apple-dev) |
| FoundationMacros (swift-foundation) | Adapted code | https://github.com/swiftlang/swift-foundation | Apache-2.0 WITH Swift-exception | `scripts/apple-macros/Sources/FoundationMacros/` (LICENSE.md) |
| sRGB IEC61966-2.1 colour profile | 1998, unchanged (3144 bytes, made in code from its published values) | https://scancode-licensedb.aboutcode.org/srgb.html | HP sRGB Profile Licensing Agreement: free to copy and distribute unchanged, with its copyright tag | `scripts/assets/pdfdraw.py` (`srgb_profile()`), `internal/scntool/srgb.go` (`sRGBProfile()`) |

## Go Module Dependencies (`go.mod`)

| Component | Version | Upstream | Licence |
| --- | --- | --- | --- |
| `github.com/spf13/cobra` | v1.7.0 | https://github.com/spf13/cobra | Apache-2.0 |
| `github.com/inconshreveable/mousetrap` | v1.1.0 | https://github.com/inconshreveable/mousetrap | Apache-2.0 |
| `github.com/spf13/pflag` | v1.0.5 | https://github.com/spf13/pflag | BSD-3-Clause |

## Toolchain, Container, and Runtime Components

The following open-source projects are fetched or used by `Dockerfile.inix`, `Dockerfile.toolchains`, build scripts, or runtime test lanes:

| Component | Version / Scope | Upstream | Licence |
| --- | --- | --- | --- |
| QEMU (`qemu-aarch64`) | 11.1.3 (patched via `scripts/darwinuser/qemu/patches/`) | https://www.qemu.org/ | GPL-2.0-only |
| bubblewrap (`bwrap`) | 0.13.1 | https://github.com/containers/bubblewrap | LGPL-2.0-or-later |
| LLVM, Clang, `ld64.lld`, `compiler-rt` | 23.1.3 (local patches in `scripts/lld-arm64e/`, `scripts/llvm-x1/`, `scripts/compilerrt/patches/`, `scripts/swiftbuild/standins/`) | https://github.com/llvm/llvm-project | Apache-2.0 WITH LLVM-exception |
| Swift Toolchain | 6.4.1 | https://github.com/swiftlang/swift | Apache-2.0 (with Swift Runtime Library Exception) |
| Swift Build | Local patches in `scripts/swiftbuild/patches/` | https://github.com/swiftlang/swift-build | Apache-2.0 |
| `rcodesign` (`apple-codesign`) | 0.29.0 | https://github.com/indygreg/apple-platform-rs | MPL-2.0 |
| `OpenAppleMacrosServer` | v1.3.0 | https://github.com/xtool-org/OpenAppleMacros | MIT |
| Go Toolchain | 1.26.5 | https://go.dev/ | BSD-3-Clause |
| ORAS CLI | Pinned in `scripts/ci/common-transport.sh` | https://github.com/oras-project/oras | Apache-2.0 |
| `lzfse` | 1.0 | https://github.com/lzfse/lzfse | BSD-3-Clause |
| `zstd` | 1.5.7 | https://github.com/facebook/zstd | BSD-3-Clause OR GPL-2.0-only |
| `libxml2` | 2.14.6 | https://gitlab.gnome.org/GNOME/libxml2 | MIT |
| `xorriso` | 1.5.8.pl02 | https://www.gnu.org/software/xorriso/ | GPL-3.0-or-later |
| `libfsapfs-python` | 20260921 | https://github.com/libyal/libfsapfs | LGPL-3.0-or-later |
| `hfsprogs` | 540.1.linux3 (fetched by `scripts/distribute/dist.py`, `scripts/hfsdmg/run.py`) | https://packages.debian.org/source/hfsprogs | APSL-2.0 |
| `libdmg-hfsplus` | `7ac55ec64c96` (fetched by the same scripts) | https://github.com/planetbeing/libdmg-hfsplus | GPL-3.0-only |
| CocoaPods | 1.16.2 (gem closure pinned in `scripts/ci/cocoapods-inputs.sh`) | https://github.com/CocoaPods/CocoaPods | MIT |
| Ruby | 3.3.6 (for CocoaPods) | https://www.ruby-lang.org/ | Ruby OR BSD-2-Clause |
| NumPy | 2.4.4 | https://github.com/numpy/numpy | BSD-3-Clause |
| GLib | Host package (linked by QEMU and `dxtrap`) | https://gitlab.gnome.org/GNOME/glib | LGPL-2.1-or-later |
| Mesa / Lavapipe | Host Vulkan ICD (used by Metal-on-Linux runtime tests) | https://www.mesa3d.org/ | MIT |
| Wine | 11.19 (optional runtime used by `scripts/metal-wine/` and the `metal-wine` setup component to run a user-supplied Apple Metal Developer Tools for Windows installer offline; no Apple binaries are bundled or redistributed) | https://www.winehq.org/ | LGPL-2.1-or-later |

## Measured Data

These files hold numbers that iNIX measured from the output of Apple's tools for iNIX's own test inputs. They hold no Apple code, font, image or other Apple file. The scripts that made them are in this repository.

| File | Content | Made by |
| --- | --- | --- |
| `scripts/assets/icon_tables_509.bin` | Colour levels that `actool` gives to flattened test icons of one plain fill | `scripts/assets/make_icon_tables_509.py` (`docs/research/inix-509-icon-render.md`) |
| `scripts/assets/icon_levels_527.bin` | The same for 256 grey fills | `scripts/assets/make_icon_tables_527.py` (`docs/research/inix-527-icon-host-render.md`) |
| `scripts/ib/font_metrics_626.json.gz` | Text widths and line heights of system fonts | `scripts/ib/make_metrics_626.py` (`docs/research/inix-626-font-metrics.md`) |
| `scripts/ib/uikit_record.json.gz` | SHA-256 digests of what `ibtool` wrote for the documents of `examples/ib-fixtures/uikit27` | `scripts/ib/make_uikit_record.py` (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/archive_record.json` | The same for the archives of `examples/ib-fixtures/archive27` | `ibtool` runs on those archives (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/mac_record.json` | The same for the macOS XIBs of `examples/ib-fixtures/mac-hmukin` | `scripts/ib/make_mac_record.py` (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/mac_story_record.json` | The same for the macOS storyboards of `examples/ib-fixtures/mac-story-hmukin` | `scripts/ib/make_mac_story_record.py` (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/mac_layout_record.json` | The same for the layout documents of `examples/ib-fixtures/mac-layout-hmukin` | `scripts/ib/make_mac_layout_record.py` (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/watch_record.json` | The same for the WatchKit storyboards of `examples/ib-fixtures/watch-hmukin` | `scripts/ib/make_watch_record.py` (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/oracle_record.json.gz` | The same for the older documents of `examples/ib-fixtures`, for Xcode 26.0 and 27.0 | `scripts/ib/make_oracle_record.py` (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/ib/mac_color_record.json` | Colour components that `ibtool` writes for custom colours in our probe documents | `ibtool` runs on those documents (`docs/research/inix-847-ibtool-parity.md`) |
| `examples/ib-fixtures/mac-tile-hmukin/record.json` | Frames and column widths that `ibtool` writes for the scroll views of that folder | `ibtool` runs on those documents (`docs/research/inix-847-ibtool-parity.md`) |
| `scripts/assets/syscolours.py` | Components that `actool` writes for a colour set that names a system colour, for each platform and appearance | `scripts/assets/make_unified_digests.py` (`colours`) |
| `scripts/assets/selftest_unified.py` (`EXPECTED`) | SHA-256 digests of the files that `actool` writes for the catalogues of that self-test | `scripts/assets/make_unified_digests.py` (`digests`) |
