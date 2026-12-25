# INIX-004: Reproducible evidence and acceptance schema

Task: 1.INIX-004 in `TASKS.md`. Schema: `schemas/evidence-v1.schema.json`. Examples: `schemas/examples/valid.json` and `schemas/examples/invalid.json`. Self-check: `go test ./schemas/`.

Inputs: the INIX-002 platform matrix (`docs/research/inix-002-platform-matrix.md`), the INIX-003 API inventory (`docs/research/inix-003-api-inventory.md` and `.csv`), both unmerged pull requests, and the manifest style of the Linux container probes (command records with argv and exit code, tool versions, SHA-256 of inputs and outputs, separate build and acceptance results). Nothing here was built or run on Apple hardware. The schema is a contract; no investigation has produced a real record yet.

## 1. What every result records

One JSON file per investigation run, validated against `evidence-v1`.

| Field | Content |
|---|---|
| `schema_version`, `investigation_id`, `created_utc` | Fixed `evidence-v1`; the `INIX-nnn` row; UTC timestamp. |
| `host` | `os` is `Linux`, `arch` is `x86_64`, kernel, optional container platform, and `apple_build_execution: false`. The record is the proof that no Apple build execution happened; a record that cannot say `false` is invalid. |
| `source` | Repository, full 40-character revision, `dirty` flag. A dirty tree is recorded, not hidden. |
| `tools` | Name, exact version string and SHA-256 of each tool binary used (compiler, linker, signer, resource compilers). Versions are resolved at run time, not copied from documentation. |
| `inputs` | Each SDK, toolchain, source archive, fixture and dependency: SHA-256, `produced_on` (`upstream-download` or `linux-x86_64`), and provenance (origin, retrieval time, whether the channel was authenticated, archive hash if extracted). |
| `commands` | Id, argv array, exit code, start time, SHA-256 of the sanitised log, and `log_sanitised: true`. |
| `outputs` | Id, path, SHA-256 of every produced artefact. |
| `stages` | Eight fixed stages, below. Each lists the command and output ids that support it. |
| `negative_tests` | Per stage: a deliberately wrong input, the failure expected, and whether that failure was observed. |
| `coverage` | References into the INIX-003 CSV: `csv_id` (the `id` column), `platform`, `assertion` (`compile`, `link`, `package`, `runtime`) and result. Cells not exercised stay absent from the record or are `not_run`/`unverified`; the CSV keeps them visible. |
| `conclusion` | `pass`, `fail` or `partial`, with a statement that names what is not demonstrated. |

Logs stay outside the record and are referenced by hash. Sanitise them before hashing: no credentials, signing keys, private profiles, tokens or downloaded SDK content. Credentials appear only as `credential-reference` inputs (an identifier, never the secret).

## 2. Stages and acceptance rules

Stage statuses: `pass`, `fail`, `not_run`, `unverified`, `not_applicable`. Every status other than `pass` needs a `reason`. A stage never inherits a status from another stage.

| Stage | Passes only when |
|---|---|
| `source_inspection` | Sources, headers or documentation were read and cited with hash or URL and date. This is never proof of a build. |
| `compile` | The compiler exited 0 on x86-64 Linux against the named SDK and the object hash is recorded. The SDK version must meet the target floor from INIX-002 (stable and beta tracked separately). |
| `link` | The linker exited 0 on Linux and the output was inspected to confirm platform, architecture and minimum OS. |
| `resource_processing` | Each resource compiler (asset catalogues, storyboards, Core Data models and so on) ran on Linux and its output hash is recorded. `not_applicable` needs a reason. |
| `packaging` | The bundle or archive (`.app`, `.ipa`, zip, installer) was assembled on Linux and its entries and hash are recorded. |
| `signing` | A signature was produced on Linux and verified by an independent check. Ad-hoc signing is recorded as ad-hoc and does not satisfy device or distribution signing. |
| `runtime` | An Apple device or Apple hardware host executed the Linux-built artefact. The record names the executor kind and the artefact output ids. |
| `distribution` | A distribution outcome (for example notarisation result, TestFlight or App Store processing) was obtained for the Linux-built artefact, with the same executor rule. |

A `pass` needs at least one command id and one output id. `runtime` and `distribution` also need an `executor` of kind `apple-device` or `apple-hardware-host` with at least one artefact id. These checks are in the schema.

Negative tests: a stage claim is only acceptable if its negative test also passes, meaning the expected failure was observed (for example a source using a 27.0 API must fail against an older SDK; a tampered signed binary must be rejected). A scaffold with no meaningful negative test per claimed stage is incomplete. This rule is a review rule; the schema checks only that each negative test record is complete.

Conclusion: `pass` requires every claimed stage to be `pass`. Missing tools or skipped mandatory checks make the stage `fail` or `not_run`, never `pass` (fail closed).

## 3. What never counts

- A compile is not a link, package, signature or runtime pass. Each stage stands on its own commands.
- A simulator binary is not a working Linux simulator. Running or building for a simulator slice proves a simulator triple was targeted, nothing about execution.
- Anything produced on a Mac, by a hosted Mac, a remote Apple build service or an Apple hardware bootstrap job is forbidden as a build input or intermediate. `produced_on` has no value for it, so such an input cannot validate. Reference output from the macOS VM runner is listed only under `oracles` (section 3a). Apple SDK and framework inputs extracted on Linux from downloaded archives are allowed, with provenance.
- Running an old-SDK application on a new OS is not "latest" support. Latest means compiled against the current SDK with new APIs exercised.
- Device tests may validate Linux-built artefacts but never generate build inputs. If no device or service exists, `runtime` and `distribution` are `unverified`.
- Source inspection, documentation and DocC availability data are not evidence of a working build.
- A diagnostic result against an older SDK is not current-stable acceptance. Record the build result and the acceptance result separately.
- ARM emulation, compatibility layers and the like may be investigated, but an unsuccessful result cannot satisfy a platform acceptance gate.

## 3a. Oracle output (INIX-105)

A record may carry an optional top-level `oracles` array (still `evidence-v1`: records without it validate unchanged). Each entry lists reference output captured by a manual workflow on the sanctioned macOS VM runner, for example `actool`, `ibtool` or `xcodebuild -showBuildSettings`.

| Field | Content |
|---|---|
| `id`, `role` | Entry id; `role` is fixed to `reference-only`. |
| `run_url`, `workflow`, `runner` | GitHub Actions run URL, the workflow file under `.github/workflows/`, and `runner`, fixed to `mac-vm-apple`. |
| `xcode` | `version` and `build` of the Xcode on the runner. |
| `tools` | Name and version of each oracle tool. |
| `outputs` | At least one committed file: `path` and `sha256`. |

An oracle is comparison data only. It is not in `inputs` (`produced_on` still allows only `upstream-download` and `linux-x86_64`), no stage may cite it in `command_ids` or `output_ids`, it has no stage or build role, and `host.apple_build_execution` stays `false`. The schema cannot check that stages do not cite oracle paths or that the run exists; review and the collector (INIX-051) do.

## 4. Limits

- JSON Schema cannot check that referenced command, output and CSV ids exist, that hashes match files, or that logs are truly sanitised. A later collector (INIX-051) must verify these before emitting a record.
- `host.os` and `host.arch` are fixed to Linux x86_64 because every build stage must run there. Records of runtime on Apple devices describe the executor under `stages.runtime.executor`, not under `host`.
- The Go self-check implements only the JSON Schema keywords this schema uses and fails on any other keyword. It reports the first violation found, so the invalid example (which has several defects) shows one of them per run.
- The schema is version 1. Breaking changes need a new `schema_version`.
