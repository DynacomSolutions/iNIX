# Licences and source code of this image

The licence texts are in `/opt/inix/share/licenses`. `THIRD_PARTY_NOTICES.md` in this folder lists the components.

| Component | Licence | Source code |
| --- | --- | --- |
| iNIX | MIT | This folder, and https://github.com/DynacomSolutions/iNIX |
| `qemu-aarch64` (x86-64 image only, QEMU 11.1.3 with the iNIX patches) | GPL-2.0-only | Complete source in this image: `/opt/inix/share/sources/qemu-11.1.3.tar.xz` (from https://download.qemu.org/qemu-11.1.3.tar.xz), the patches in `scripts/darwinuser/qemu/patches/` and the build script `scripts/darwinuser/qemu/build.sh`. The script checks the SHA-256 of the archive. |
| `dxtrap.so` (x86-64 image only) | GPL-2.0-only | `scripts/darwinuser/dxtrap/` (with its build script) |
| `bwrap` (bubblewrap 0.13.1) | LGPL-2.0-or-later | `/opt/inix/share/sources/bubblewrap-0.13.1.tar.xz`, not changed |
| `rcodesign` 0.29.0 | MPL-2.0 | https://github.com/indygreg/apple-platform-rs, tag `apple-codesign/0.29.0`, not changed. `rcodesign/COPYING` also lists the Rust crates in the binary, with their licences, and `rcodesign/ring` has the licence of the crate `ring` |
| Swift 6.4.1 | Apache-2.0 WITH Swift-exception | https://github.com/swiftlang/swift, tag `swift-6.4.1-RELEASE`, not changed |
| `swbuild`, `SWBBuildServiceBundle`, `swift-build` | Apache-2.0 WITH Swift-exception | https://github.com/swiftlang/swift-build and https://github.com/swiftlang/swift-package-manager, tag `swift-6.4.1-RELEASE`, changed by the patches in `scripts/swiftbuild/patches/` |
| LLVM 23.1.3 | Apache-2.0 WITH LLVM-exception | https://github.com/llvm/llvm-project, tag `llvmorg-23.1.3`, not changed |
| `OpenAppleMacrosServer` 1.3.0 | MIT | https://github.com/xtool-org/OpenAppleMacros |
| NumPy 2.4.4 | BSD-3-Clause and others, listed in its licence file | https://github.com/numpy/numpy, tag `v2.4.4`. The wheel's own `libgfortran` is replaced by a link to that of the Ubuntu package `libgfortran5`, and any bundled `libquadmath` is removed |

The other packages come from Ubuntu 24.04. Their licences are in `/usr/share/doc/*/copyright`, and `apt-get source PACKAGE` gets their source code.

This image contains no Apple file. It also does not contain `viraptor/actool`, because that repository has no licence text (`scripts/image/no-viraptor/actool`).
