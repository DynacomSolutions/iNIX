# INIX-516: stage contracts and `inix` stage subcommands (gap G1)

Implements the interfaces of `docs/decisions/inix-057-backend-boundaries.md`. Row: 11.INIX-516.

## What exists

`inix sdk|ingest|build|package|sign|distribute --request FILE [--out FILE]`. Each reads one JSON request, runs the existing script, and prints one `stage-result-v1` document.

| Stage | Request schema | Script it calls |
|---|---|---|
| sdk | `schemas/sdk-request-v1.schema.json` | `scripts/sdk/sdkextract.py` (`cltools`, `xip`, `inspect`) |
| ingest | `ingest-request-v1` | `scripts/xcodeproj-ingest/ingest.py` |
| build | `build-request-v1` | `scripts/ios-lab/run.py` (recipe for `examples/ios-ipados-lab`) |
| package | `package-request-v1` | `scripts/bundle/dist.py xcarchive` then `export-ipa` |
| sign | `sign-request-v1` | `scripts/signing/sign_ipa.py` (new thin wrapper: unzip, `rcodesign sign`, `adhoc.py` check, `assemble.make_ipa`) |
| distribute | `distribute-request-v1` | `scripts/asc-upload/owner_upload.py` |

- `backend` is `linux` when absent. `macos-ssh` is refused by every stage with exit 2 ("frozen, not Linux-native"). `internal/config.go` gains `backend` and `platforms`; an old `inix.json` with a host and no backend still runs the frozen SSH build when `inix build` gets no `--request`.
- Exit codes as `scripts/runner/run.py`: 0 ok, 1 stage failure (script failed, or exited 0 but left no output), 2 usage or contract (bad JSON, unknown field, wrong schema tag, missing input or tool, unknown backend, cobra flag errors).
- The result is `{stage, code, message, input_sha256, outputs}`; on failure `message` says what failed. Relative request paths resolve against the request file's directory. Unknown request fields are rejected.
- `inix build` with `ipa_dir` chains build, package and sign, so one request turns `examples/ios-ipados-lab` into a signed `.ipa`. `downloads`, `work`, `viraptor_actool` and `rcodesign` default to `$INIX_DOWNLOADS`, `$INIX_WORK`, `$INIX_VIRAPTOR_ACTOOL`, `$INIX_RCODESIGN`.
- CI: cell `inix-build-ios` in `scripts/runner/manifest.json` (group ios) runs `go run . build --request examples/ios-ipados-lab/inix-build-request.json`.

## Proof

Local run on this host, 2026-10-29, no SSH and no Mac: `inix build --request examples/ios-ipados-lab/inix-build-request.json` exited 0 (about 4 minutes; Metal from the pinned cache). Output `IOSLab.ipa`, sha256 `2761b8e15aad116be32cfc04b99f15e9037378423114c5780d8960be565e000d`, 194,823 bytes; `adhoc.py` check passes (flat bundle, ad hoc CodeDirectory, 157 pages, 12 sealed files); `rcodesign print-signature-info`: flags ADHOC, identifier `uk.co.dynacom.inix.ioslab`. Result document and IPA are under `.data/DynacomSolutions/iNIX/inix-516/`. The CI cell `inix-build-ios` repeats it in the ios leg.

## Limits (not done here)

- `build` knows one project recipe (`ios-ipados-lab`). A generic `.xcodeproj` through `ingest.py`, `to_pif.py` and Swift Build is not wired into `inix build`; that is gap G5.
- The signature is ad hoc unless the request names a `p12_file`. Device and App Store signing need owner certificates and profiles (owner-dropped or parked, 058 section 2.4).
- `distribute` was tested with fakes only. It talks to App Store Connect and is owner-run; no upload was made.
- `sdk`, `ingest`, `package` and `sign` were run on real scripts only through the Go tests (ingest) and the build chain (package, sign). `sdk` calls `sdkextract.py` unrun.
- The request schemas are checked by `schemas/stage_test.go` and the Go planners by `internal/stage_test.go`; the two validators are separate, and a test feeds the same example files to both.
