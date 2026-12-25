# INIX-228: the nested-code seal of the codesign stand-in against Apple's codesign

Task: 3.INIX-228. Date 2026-10-22. Oracle: `codesign-verify-inix-228.yml`, run 39706825803 on `mac-vm-apple` (macOS 26.0, Xcode 26.0), conclusion success. Full output: `inix-228-seal.log`. Tools: `scripts/signing/seal_fixture.py` (fixture, signing, comparison, self-test), `scripts/signing/vm_codesign_seal.sh` (the macOS side).

## 1. Method

`seal_fixture.py build` links an unsigned iOS-layout app with LLVM 23.1.3 (`clang`, `ld64.lld`, arm64, iOS 17.0): `App.app` with `Frameworks/Fw.framework`, `PlugIns/Ext.appex`, `Frameworks/libswiftCore.dylib` and a resource. `sign` signs it with the stand-in (rcodesign 0.29.0) in the order Swift Build uses: framework, extension, library, then the app. The macOS script signs the same unsigned tree three ways: Apple nested code first, Apple `--deep`, and takes the stand-in tree as it is. Fixtures: `docs/research/artifacts/inix-228/{unsigned,standin}.zip`.

## 2. Findings

| Item | Apple nested first | Apple `--deep` | Stand-in |
|---|---|---|---|
| Nested code in the app's `CodeResources` | `hash2` per file inside `Fw.framework` and `Ext.appex`, including their `_CodeSignature/CodeResources`; the library by file; no `cdhash`, no `requirement` | the same, minus the nested `_CodeSignature/CodeResources` (and the nested code was left unsigned: `code object is not signed at all`) | identical to Apple nested first |
| `files`, `files2`, `rules`, `rules2` of the app | | | equal to Apple's (compared as plists) |
| `CodeResources` of each nested bundle | no files, same rules | | byte-equal text to Apple's |
| `codesign --verify --deep --strict` on the app | valid, satisfies its Designated Requirement | | valid, satisfies its Designated Requirement |
| `codesign --verify --strict` on each nested item | valid | | valid |
| Change a sealed file after signing | `a sealed resource is missing or invalid` | | the same |

So Apple's `codesign` seals this layout flat, as rcodesign does: for an iOS-shaped bundle (no `Contents/`) nested bundles are sealed by their files, not by `cdhash`. The 3.INIX-190 limit "whether Apple writes `cdhash` entries here" is answered: it does not. The `cdhash` form is a macOS-layout feature (the 8.INIX-253 controls).

The 3.INIX-190 note about a SHA-1 primary code directory does not apply to a library signed by this stand-in: Apple reports `Hash choices=sha256` for both the Apple and the stand-in library, and accepts both.

## 3. Differences that remain (not fixed)

1. **Special slots.** Stand-in code directories report `hashes=9+3`, Apple's `3+3`; rcodesign always reserves the slots up to 9 (entitlements DER and constraint slots). Apple's verifier accepts it. Not changed: the slot count is inside rcodesign. Update (3.INIX-398, `inix-398-slots.md`): the first number of `hashes=9+3` is the code slots, not the special slots; the special slots were equal and the difference was rcodesign's 4 KiB pages against Apple's 16 KiB on arm64, now rewritten by the stand-in.
2. **Bare dylib identifier.** Apple writes `libswiftCore-<40 hex>` for a dylib with no `-i`; the stand-in writes `libswiftCore` (file name). Nothing seals the identifier of a nested dylib, so it does not affect the app's seal. Callers that need Apple's form pass `--identifier`. Update (3.INIX-398): the stand-in now writes Apple's `<stem>-<hex("UUID" + LC_UUID)>` itself.
3. **Code directory bytes** differ everywhere (different page and slot layout, different hashes). That is expected, not a seal difference.

## 4. Gap: device

No iPhone was available to this task and the simulators do not enforce code signatures, so whether installd and amfid on a device accept the stand-in seal is untested. Apple's own verifier accepts the seal and the seal equals Apple's, which is the strongest evidence short of a device. Follow-up row 3.INIX-398 (device part dropped by the owner's rule; Apple's verifier is the bar).

## 5. Reproduce

```
python3 -I scripts/signing/seal_fixture.py --self-test
gh workflow run codesign-verify-inix-228.yml --ref <branch> -f ref=<branch>
python3 -I scripts/signing/seal_fixture.py compare docs/research/inix-228-seal.log
```
