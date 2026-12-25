# 10.INIX-590: frozen Apple signing-verdict corpus

Goal: signing checks need no Mac. Apple's verdicts are captured once, with the exact input files, and a Linux CI cell reproduces every one with the network off.

## What is in it

| Part | Where |
|---|---|
| 95 inputs: 14 committed signed bases (`examples/install-artefacts`, `examples/runtime-artefacts`) and 7 deterministic mutations of the sealed ones (code byte, byte inside a fat slice, sealed file changed or removed, extra file, CodeResources removed or changed, Info.plist changed) | `scripts/signing-corpus/inputs.py`; ids, mutations and tree hashes in `docs/research/signing-corpus/inputs.json` |
| `codesign --verify --deep --strict -vvv`, `codesign -dvv` and `spctl --assess` of each input on Xcode 26.0 and Xcode 27.0 | `docs/research/signing-corpus/verdicts/xcode-{26,27}.json`, captured by `scripts/signing-corpus/capture.py` (workflow `codesign-verify-inix-590.yml`; run 41100818061 for 91 inputs, run 41116463649 for the 4 fat-slice ones, and run 41158163017 for `maclab-universal-unsealed` after 3.INIX-571 replaced `MacLab-macos-universal.zip` on main (blob `5499a92a`; tree hash re-frozen, Apple's verdict unchanged: exit 1, invalid resource directory); each captured with `--have` so only the missing inputs ran) |
| `altool --validate-app` verdicts already captured (36, both Xcodes) with reason, source run and who decided (server or client) | `docs/research/signing-corpus/altool.json` |
| 24 listed differences, each with a reason | `docs/research/signing-corpus/expected_differences.json` |

The Mac host is macOS 26.5 for both Xcodes, so `codesign` and `spctl` are the same binaries and every verdict is identical on Xcode 26 and 27 (checked: 0 differing exit codes, 0 differing spctl exit codes). That is itself the finding for the retirement: the signing verdicts do not depend on the Xcode version on these hosts; only `altool` (inside Xcode) does, and its two real differences (error 90174 for a missing profile, the platform-detection wording) are recorded.

## The Linux cell

Cell `signing-corpus-reproduce` (toolchain, group shared, needs `INIX_RCODESIGN`): `scripts/signing-corpus/reproduce.py`, run in an empty network namespace (`unshare -rn`; if the pod forbids namespaces the script refuses sockets in-process and says so). It rebuilds every input, requires each tree hash to equal the frozen one, then predicts verify exit, failure class and spctl exit with `rcodesign`, `adhoc.py` and `suite.py`'s checks, and compares them with both Xcodes. A difference that is not listed in `expected_differences.json` fails the cell; so does an input without a frozen Apple verdict. Offline cells `signing-corpus-selftest` and `signing-corpus-inputs-selftest` run in every PR.

Linux rules: the chain is judged first (an identity signature that does not chain to an Apple root is "not trusted", Apple's CSSMERR_TP_NOT_TRUSTED, whatever else is wrong); then the seal (`adhoc.verify`: code pages, Info and Resources slots, every sealed file, nested cdhashes, unsealed extra files); `spctl` accepts only a trusted and stapled Developer ID app, rejects an ad hoc or untrusted seal (3) and a broken one (1).

Result on all 95 inputs, both Xcodes (570 comparisons of verify, failure class and spctl): 546 same, 24 expected, 0 unexplained. The 24 expected are the `exe-code-byte` mutation of the four Mac Catalyst fat executables: the flipped byte lies in the fat header padding, outside every slice, and Apple answers "An internal error has occurred" where every slice is intact; `slice-code-byte` covers a byte inside a slice instead.

## altool

`altool` contacts App Store Connect for most rules. Of the 36 recorded verdicts, the ones decided on the client (platform detection of a watchOS-only app) have a Linux rule; the rest (profile, entitlements, SDK version, package permissions) are server verdicts that are frozen with their inputs' provenance but not reproduced. They are rebuilt from `~/.secrets` profiles, so the IPAs are not committed. A new App Store rule shows up only when someone validates on the Mac, which is the remaining Mac use for signing.

## Gaps

- spctl with an enforcing Gatekeeper was not run (7.INIX-297 shows VM Gatekeeper is not enforcing); the recorded spctl exit codes are the VM's.
- Real-identity, App Store profile and notarisation inputs are not in the corpus (their keys and profiles are secrets).
