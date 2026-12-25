beta lane: no -beta or -rc Cirrus tag above 27.0; image steps are skipped, the upstream rebase check still runs
# Xcode 27.1 intake (beta lane)

Candidate image `None` None (None: no image step in this run); baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Patches: swift-build | same | swift-6.4.1-RELEASE -> swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a; 12 patches apply |
| Patches: swiftpm | same | swift-6.4.1-RELEASE -> swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a; 1 patches apply |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | same | swift-6.4.1-RELEASE -> swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a; 3 patches apply |
| Rebuild: swift-build | same | 759.5 s on swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a |
| Rebuild: swift-build-driver | same | 925.9 s on swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a |
| Rebuild: compiler-rt | same | 120.2 s on swift-6.4.x-DEVELOPMENT-SNAPSHOT-2026-09-26-a (a4d9cc4f7e42) |

## Steps

| Step | Seconds |
|---|---|
| rebase-check | 205.4 |
| rebuild | 1808.4 |

python3 -I scripts/intake/intake.py run --version 27.1 --lane beta --swift-ta  6140.91s user 796.24s system 344% cpu 33:34.58 total
