# Mac parity references

Run **Mac Parity Regression** from `main` for Linux comparison against the committed pinned Mac references.
The `ref` input selects the candidate source and iNIX toolchain. The dispatched workflow revision supplies the harness and the trusted pins.
The comparison checks six build, signing, inspection and execution cases.
The summary records the SDKs, compilers and macOS runtimes used on each side.
SDK or toolchain versions can differ. The result applies to the recorded fixture observations under those versions.
If native launchd does not reply, the C self-test reports partial parity. The iNIX launchd guard must still pass.

The pinned manifests (`xcode26` and `xcode27`) preserve the bytes of two native captures. Both ran for fixture tree
`e329e1451beb3cee53d38b988cb5f36019075475`, before the Mac runner jobs were retired.

- `xcode26`. [Native job](https://github.com/DynacomSolutions/iNIX/actions/runs/48951777305/job/150565108358)
- `xcode27`. [Native job](https://github.com/DynacomSolutions/iNIX/actions/runs/48951774606/job/150563077552)

The original comparator reported a mismatch in `swift-macos-consumerhost` because the Swift dictionary keys appeared in a different order in stdout.
An offline replay of each exact iNIX and Mac manifest pair passed all six cases with the comparator from [PR #1271](https://github.com/DynacomSolutions/iNIX/pull/1271).

## Pinned reference integrity

The repository pins the reference bytes and the capture's exact Xcode build, Swift version and SDK versions.
CI checks every committed JSON and SHA-256 pair against the schema and the committed `examples/consumer-ci` tree.

A pin stays valid when only a file that the suite does not read has changed. `scripts/ci/mac_parity_regression.py` lists each file of the
fixture folder in `MEASURED_FILES` or in `UNMEASURED_FILES`, and CI stops when a file is in neither. `CAPTURED_BLOBS` names each changed file with
its blob ID at the capture, and accepts only files of `UNMEASURED_FILES`. The harness puts these IDs back into the current file list and
calculates the Git tree ID. The result must be the captured tree ID, so every other file is the same, byte for byte.
Since the captures, only comments in `check.sh` changed. Any other change needs a new native capture.
