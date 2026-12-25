pin xcode-27-cirrus sha256:71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601 layers=261 matches_committed=True
fetch {"app": "Xcode_27.app", "sdk_files": 99081, "bytes_downloaded": 20010652873, "layer_loads": 5005, "seconds_listing": 7140.3, "seconds_sdk_written": 8420.2, "seconds_total": 8488.0, "peak_rss_kb": 4978516}
bootstrapped <worktree-root>/inix-521/iNIX/scripts/intake/baselines/xcode-27.0-tools.json
# Xcode 27.0 intake (stable lane)

Candidate image `27` sha256:71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601; baseline = the pinned release 27.0.

| Component | Result | Detail |
|---|---|---|
| Pin digest | same | registry sha256:71d9dc1d6c46 vs committed sha256:71d9dc1d6c46 |
| SDK headers | same |  |
| SDK tbd | same |  |
| SDK swiftinterface | same |  |
| SDK settings | same |  |
| actool | same | 17 files compared |
| ibtool | same | 12 files compared |
| momc | same | 3 files compared |
| mapc | same | 1 files compared |
| coremlc | same | 3 files compared |
| app-intents | same | 6 files compared |
| signing | same | 5 files compared |
| swift-build | same | 9 files compared |
| llvm-lld | same | 9 files compared |
| xcode | same | 1 files compared |

## Steps

| Step | Seconds |
|---|---|
| pin | 1.2 |
| fetch | 8488.3 |
| drift | 4.1 |

systemd-run --user --scope -p IOWeight=10 --setenv=INIX_PYDEPS=$INIX_PYDEPS    4260.68s user 1752.03s system 70% cpu 2:21:33.75 total
