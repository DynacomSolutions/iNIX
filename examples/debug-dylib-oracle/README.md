Reference output for 4.INIX-343 (Debug debug-dylib stub), run 39646458129 of `.github/workflows/xcode-bundles-oracle.yml` with `scope=debugdylib` on `mac-vm-apple`, Xcode 26.0 (17A324), simulator destinations.
`trees.txt` holds the file tree of every product (type, size, path) per variant, see `scripts/bundle/debug_dylib_probe.sh` for the variants. `check.log` and `roundtrip.log` are the output of `scripts/bundle/check.py` and `oracle.py roundtrip` on the 12 products that carry a stub.

`bundles-xcode26.tar.xz` (9.INIX-585) holds the 12 stub bundles of run 41118827174 (Xcode 26.0 17A324, host macOS 25F71; part 2 replaced those of run 39646458129), packed by `scripts/bundle/xcode_fixture.py pack` from the job log. The Debug dylibs and `BuildMachineOSBuild` differ between the two runs, as they carry the run's build paths and host. Runner cell `bundle-xcode-oracle` checks them with `check.py` and `oracle.py roundtrip` (0 mismatches, as `roundtrip.log`).

`bundles-xcode27.tar.xz` (9.INIX-585) holds the same 12 stub bundles from run 41118831183 (Xcode 27.0 27A266a, `DTXcodeBuild` 27A266a in all 15 Info.plist files). `bundle-xcode-oracle` checks both Xcodes.
