# INIX-357: macOS lab run on the plug-in DER blob stand-in

Task: 3.INIX-357. Date 2026-10-22. x86-64 Linux, nothing ran on Apple hardware. Builds on 3.INIX-292 (the `codesign` stand-in writes the DER entitlements blob for the `MH_BUNDLE` plug-in).

## Result

**Pass.** Both runs used `swbuild` from the 3.INIX-227 pin (sha256 `01d99b5b...9420`, patches 0001 to 0010), the Xcode 27.0 SDK and the verified Metal cache (`INIX_METAL_CACHE`), under `systemd-run` limits.

- `scripts/macos-lab/swbuild_sign.py`: `build_ok` true, no problems, `ok` from `codesign_assert.py` for all five Mach-O files including `Contents/PlugIns/LabPlugIn.bundle/Contents/MacOS/LabPlugIn`, `185/185 checks hold` (`verify.py --require-signed`, 0 entitlement failures), `adhoc.py` report with 2 slices and nested cdhashes for the plug-in, XPC service, login item and tool, the no-codesign negative `pass`. Five `Sign` tasks, each with `--generate-entitlement-der`.
- `scripts/macos-lab/run.py`: `schema ok`, `{"arm64": true, "x86_64": true, "gate": {"arm64": true, "x86_64": true}, "signed": true, "dist": true}`, `ALL OK`, every `neg-*` case `pass`.

## Evidence statements

The conclusion statements of `docs/research/evidence/inix-189-evidence.json` and `inix-032-evidence.json` do not mention a missing DER blob, so the records stay as they are. Only the notes `inix-189-maclab-swbuild.md` and `inix-223-224-maclab-swbuild-run.md` carried the old exception; they now point here.

## Apple's codesign (macOS 26.0 VM)

Fixture: `docs/research/artifacts/inix-357-MacLab.app.zip` (the swbuild-signed `MacLab.app` of the run above). `codesign-verify-inix-357.yml`, script `scripts/signing/vm_codesign_lab.sh`, run 39645946855 on `mac-vm-apple` (conclusion success). Decisive lines:

- `codesign --verify --deep --strict --verbose=4 MacLab.app`: `valid on disk`, `satisfies its Designated Requirement`, rc=0; `--validated:` for lab-helper, LabPlugIn.bundle, LabLoginItem.app, LabXPCService.xpc.
- Same on `Contents/PlugIns/LabPlugIn.bundle`: `valid on disk`, `satisfies its Designated Requirement`, rc=0.
- `codesign -d --entitlements :- --xml` on the plug-in: rc=0, prints the entitlements plist.
- `codesign -d -vvv` on the plug-in: `Identifier=uk.co.dynacom.inix.macoslab.plugin`, `Format=bundle with Mach-O universal (x86_64 arm64)`, `flags=0x10002(adhoc,runtime)`, `CDHash=cdb600d4ac74808391d426f724a3a105f7758ec7` (equals the cdhash the Linux `adhoc.py` report gives for the plug-in slice 1).
- `spctl -a -vv -t exec MacLab.app` (information only): `accepted`, `override=security disabled` (the VM has Gatekeeper off, so this proves nothing about notarisation).

Apple's tool does not print the DER slot, so its acceptance shows the blob (and the re-hashed page 0) does not break the seal; the blob's presence is proven by `codesign_assert.py` on Linux.

## Limits

No device or simulator ran the app. Run logs stay in the task's `.data` folder.
