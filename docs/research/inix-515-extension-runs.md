# INIX-515: Linux-built extensions running on Apple simulators and macOS

Evidence: `docs/research/evidence/inix-515-{topshelf,macos-helper,extension-test}-evidence.json` (evidence-v1; logs `docs/research/artifacts/inix-515-xcode{26,27}.txt`). Runs 40782481466 (Xcode 27.0, tvOS 27.0, macOS 26.5) and 40783729141 (Xcode 26.0, tvOS 26.0, macOS 26.5), workflow `xctest-oracle.yml`, `script=scripts/ext-run/oracle.sh`, no workflow change needed.

Linux side: `scripts/ext-run/build.py` builds probes and XCTest bundles (`examples/ext-run/Sources`) into `examples/ext-run/ext-run.tar.gz`. The apps under test are the existing `TVLab` and `MacLab` runtime artefacts.

| Cell | Result |
|---|---|
| tvOS Top Shelf run | partial: provider returns `TVTopShelfSectionedContent` (section Lab, 3 items) on both runtimes; extension registered with pluginkit. Provider ran in a probe, not in the OS Top Shelf host: the `.appex` is MH_EXECUTE and cannot be dlopen'd, and runs host-less trap. |
| macOS helper run | partial: XPC reply, SMAppService register/enabled/unregister, helper output proved unsandboxed (ad-hoc, no entitlements). Sandboxed variant traps at launch (signal 5) in the runner's Background session. |
| extension test | demonstrated: TopShelfTests 1 test and MacTests 2 tests, 0 failures. |

Follow-ups: run the sandboxed variant in an Aqua session (`INIX_515_AQUA=true`, needs the workflow to export it); drive the real Top Shelf host.
