# INIX-057: replacement backend boundaries

Draft for owner approval. Date: 2026-10-23. Row: 11.INIX-057 in `TASKS.md`.

## Question

Where do the interfaces between iNIX stages sit (SDK, build graph, resources, packaging, signing, distribution), and what happens to the current SSH and `xcodebuild` commands?

## Evidence

- The current CLI is 1,520 lines of Go that drive a remote Mac over SSH (`inix-001-build-path-audit.md` sections 1 and 3; `existing-pipeline.md`). Its audit calls it "a baseline to be replaced, not a candidate to extend". Only its plist generation, tar upload, config schema (`internal/config.go`) and OTA step are reusable.
- The Linux stages already exist as about 45,800 lines of Python and shell under `scripts/`, with self-tests registered in `scripts/runner/manifest.json`.
- Build graph: no open tool reads `.xcodeproj`; Swift Build consumes PIF (`inix-014-xcodeproj-ingestion.md` section 2). `scripts/xcodeproj-ingest/ingest.py` emits `xcodeproj-plan-v1` and `to_pif.py` writes PIF. A patched Swift Build with tool stand-ins builds and ad hoc signs apps (`inix-077`, `inix-189`, `inix-219`, pinned driver `inix-385`).
- Resources: `actool`, `ibtool` and `xcstringstool` stand-ins are partial (`inix-078`). Metal runs under Wine (`inix-050-compat-decision.md`). No compatibility route fills any other host-only gap.
- Signing and distribution: `rcodesign` signs and `scripts/bundle/assemble.py` writes `.xcarchive`, `.ipa`, `.pkg` and `.dmg` (`inix-124`). Linux-built iOS, tvOS, visionOS and macOS artefacts passed App Store Connect processing (`inix-273-asc-upload-all.md`).
- `inix-014` recommends the `.xcodeproj` as an importer that writes the manifest plus a migration report, not as the source of truth. `inix-017`: `cap add ios --packagemanager SPM` works on Linux; CocoaPods does not.

## Options

1. **Go orchestrator over stage contracts; Swift Build owns the graph.** Six stages (sdk, ingest, build, package, sign, distribute), each a subprocess with versioned JSON in and out. The existing tools stay and keep their tests. Costs a contract to maintain per stage and leaves two languages.
2. **Port every stage to Go.** One binary, one language. It discards tested code and evidence, and `rcodesign` (Rust) and Swift Build (Swift) stay external anyway. The audit found nothing in the 1,520 lines worth reusing beyond the ideas listed above.
3. **Keep SSH and `xcodebuild` as the product, add Linux as a mode.** Smallest change, but those stages run on macOS, which the board's requirement forbids as a build path, and `inix-001` says so.

## Recommendation

Option 1. The interface choice follows from the evidence and needs no judgement. The owner decides only the migration policy: freeze the SSH path as `backend: macos-ssh` (labelled "not Linux-native", unchanged, deleted when 11.INIX-060 declares readiness) rather than delete it now.

## What implementing it changes

- Contracts (one schema file each under `schemas/`, the style of `evidence-v1`): `sdk-inputs-v1` (the `inix-012-inputs.json` manifest), `xcodeproj-plan-v1` (exists), `build-request-v1` (PIF, parameters file, SDK root, requested platforms), `package-request-v1`, `sign-request-v1`, `distribute-request-v1`. Each stage reads one JSON document and writes one.
- Exit codes follow `scripts/runner/run.py`: 0 pass, 1 stage failure, 2 bad input or missing tool. A failure also writes `{stage, code, message, input_sha256}` as JSON, so diagnostics name the stage that failed and never a Mac.
- Go: new subcommands `inix sdk|ingest|build|package|sign|distribute` that call the scripts; `internal/config.go` gains `backend` (`linux` or `macos-ssh`, default `macos-ssh` until 11.INIX-059 picks the architecture) and `platforms`. Existing `inix.json` files keep working. The hard-coded keychain passwords and `InsecureIgnoreHostKey` in the old path are not touched here (5.INIX-005).
- `docs/research/`: one note describing the six contracts and the `inix.json` to manifest migration report. No `schedule:`, runner or image changes.

## Not checked

No stage was run for this draft. The contracts are not yet written; whether `ingest` plus `to_pif.py` covers a real customer project (not fixtures) is open, as `inix-014` states.
