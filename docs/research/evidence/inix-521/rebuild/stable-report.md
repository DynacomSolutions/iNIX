# Xcode 23.1.4-llvm intake (stable lane)

Candidate image `None` None; baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Patches: swift-build | n/a | swift-6.4.1-RELEASE -> None; 12 patches apply |
| Patches: swiftpm | n/a | swift-6.4.1-RELEASE -> None; 1 patches apply |
| Patches: lld | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 2 patches apply |
| Patches: clang-x1 | same | llvmorg-23.1.3 -> llvmorg-23.1.4; 1 patches apply |
| Patches: compiler-rt | n/a | swift-6.4.1-RELEASE -> None; 3 patches apply |
| Rebuild: lld | same | 86.8 s on llvmorg-23.1.4 |
| Rebuild: clang-x1 | same | 199.6 s on llvmorg-23.1.4 |
| Rebuild: swift-build | skipped | swift-build: no newer tag |
| Rebuild: swift-build-driver | skipped | swift-build: no newer tag; swiftpm: no newer tag |
| Rebuild: compiler-rt | skipped | compiler-rt: no newer tag |

## Steps

| Step | Seconds |
|---|---|
| rebase-check | 169.5 |
| rebuild | 287.0 |

python3 -I scripts/intake/intake.py run --version 23.1.4-llvm --lane stable    4494.94s user 413.97s system 1075% cpu 7:36.59 total
