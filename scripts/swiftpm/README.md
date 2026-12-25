# SwiftPM engine cells (3.INIX-013)

`cell.sh NAME BACKEND SDK CONFIG [ENV=VALUE...]` builds `examples/swiftpm-sample` (copied to `$W/src`) with `swift build --swift-sdk SDK --build-system BACKEND -c CONFIG` under a memory-limited scope, logging to `$W/logs/NAME.log`. `$D` and `$W` are the iNIX `.data` folder and its `scratch/inix-013` directory. The Swift 6.4.1 toolchain and the global `darwin.artifactbundle` Swift SDK (xtool, Xcode 27.0) are read only.

`make_evidence.py` turns the logs and binaries into `docs/research/evidence/inix-013-evidence.json`. Logs hold the caller environment (Swift Build echoes `env -i ...`), so they are sanitised before hashing and are not committed.
