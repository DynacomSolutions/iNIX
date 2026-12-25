# INIX-167: ad hoc bundle verifier for macOS layout, fat executables and nested code

Task: 3.INIX-167. Date 2026-10-18. x86-64 Linux, no Apple host. Tool: `scripts/signing/adhoc.py` (extends the 3.INIX-121 verifier); real-bundle negatives: `scripts/signing/adhoc_tamper.py`.

## What it checks now

| Area | Check | Rejection text |
|---|---|---|
| Layout | flat bundle or `Contents/Info.plist` bundle; executable name from `CFBundleExecutable` unless `--executable` is given; sealed paths relative to `Contents/` | `no Contents/_CodeSignature/CodeResources` |
| Fat executable | every slice (32 and 64-bit fat headers), through `rcodesign extract code-directory --universal-index N`: ad hoc, page hashes equal the slice bytes (`code_limit` is per slice), Info and Resources slots | `A slice 1: executable pages differ ...`, `A slice 1: signature is not ad hoc`, `A slice 0: Info slot differs` |
| Nested code | each `cdhash` entry of `files2` (bundle directory or bare Mach-O such as `Helpers/x`): the nested item passes the same checks recursively; its per-slice cdhashes equal the `cdhash` and the `requirement` list | `sealed nested code missing: ...`, `nested code changed or re-signed: ...` |
| Unsealed files | any file not sealed, not omitted by `rules2` and not inside a sealed nested bundle | `files not sealed by CodeResources: [...]` |

The cdhash is the first 20 bytes of the SHA-256 of the CodeDirectory blob (`extract code-directory-raw`). In the lab bundle `cdhash` is slice 0's and the requirement lists one cdhash per slice; that is what the check compares (observed on rcodesign 0.29.0, not taken from Apple documentation).

## Results

- Real bundle: the 6.INIX-032 universal lab app, signed by the 3.INIX-166 stand-in (`MacLab.app`, 2 slices, 302 pages, 6 sealed entries, 4 nested items: helper, login item, plug-in, XPC service, all fat). `adhoc.py` accepts it.
- `adhoc_tamper.py` on a copy of that app: 13 tampered copies, each rejected for its own reason: main executable slice 0, slice 1, `Info.plist`, `CodeResources`, a sealed resource, an added file, nested bundle slice 1, nested bundle `Info.plist`, nested bundle removed, nested bundle re-signed with other flags (valid alone, cdhash no longer matches the outer seal), nested helper slice 0, nested helper re-signed, an unsealed nested bundle.
- Callers kept: real flat thin iOS bundles from the 3.INIX-150 cells (`ResApp.app`, device and simulator) still pass; `e2e_sign_assert.py` asserts substrings (`sealed file changed`, `executable pages differ`, `Resources slot differs`, `Info slot differs`, `files not sealed`, `sealed file missing`) that the new messages keep. The e2e itself was not re-run (it needs a swbuild build).
- `python3 -I scripts/signing/adhoc.py --self-test` (manifest cell `signing-adhoc-selftest`): fake rcodesign over a registry of signatures, macOS layout, fat nested XPC service and fat helper, 20 macOS negatives plus flat-layout controls.

## Not covered

Symlinked frameworks (`Versions/A`), the Entitlements, DER Entitlements and RequirementSet slots, the legacy SHA-1 `files` table, `optional` sealed entries that are absent, SHA-1 CodeDirectories. The macOS lab run does not call `adhoc.py` yet (3.INIX-193). No runtime or Gatekeeper check.

## Reproduce

```
python3 -I scripts/signing/adhoc.py --rcodesign <rcodesign> <MacLab.app>
python3 -I scripts/signing/adhoc_tamper.py --rcodesign <rcodesign> --work <empty dir> <MacLab.app>
```
