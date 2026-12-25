beta lane: no -beta or -rc Cirrus tag above 27.0; image steps are skipped, the upstream rebase check still runs
# Xcode 27.1 intake (beta lane)

Candidate image `None` None (None: no image step in this run); baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Patches: swift-build | drift | swift-6.4.1-RELEASE -> swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a; no longer apply: 0007-SWBCore-find-bitcode_strip-on-the-executable-search-p.patch |
| Patches: swiftpm | same | swift-6.4.1-RELEASE -> swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a; 1 patches apply |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | same | swift-6.4.1-RELEASE -> swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a; 3 patches apply |
| Rebuild: compiler-rt | same | 137.9 s on swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-10-23-a (33d4562f9d61) |
| Rebuild: swift-build | skipped | swift-build: 0007-SWBCore-find-bitcode_strip-on-the-executable-search-p.patch no longer applies |
| Rebuild: swift-build-driver | skipped | swift-build: 0007-SWBCore-find-bitcode_strip-on-the-executable-search-p.patch no longer applies |

## Steps

| Step | Seconds |
|---|---|
| rebase-check | 194.6 |
| rebuild | 139.5 |

python3 -I scripts/intake/intake.py run --version 27.1 --lane beta --out       886.10s user 277.03s system 347% cpu 5:34.96 total
