# INIX-508: the rcodesign-signed universal MacLab did not spawn

Task: 10.INIX-508 in `TASKS.md`. Date: 2026-10-28. Runs (runner `[apple-builder, apple-xcode27]`, macOS 26.5, SIP enabled): 40748417053 (cause), 40753007288 (fix). Probe: `scripts/xctest/spawn_probe508.sh`, workflow input `sign508`.

Verdict: **fixed**. Cause: not the fat Mach-O (see `docs/research/inix-355-rcodesign-fat.md`) but the entitlements. `examples/macos-lab` signs MacLab with `application-identifier` in its entitlements. rcodesign keeps the entitlements of an existing signature, while `codesign --force --deep` starts from none. An ad hoc signature cannot back a restricted entitlement, so AMFI refuses the exec.

## 1. Evidence (run 40748417053)

Variant A, the Linux-signed MacLab as shipped. `open` fails with `RBSRequestErrorDomain Code=5 "Launch failed."`. The unified log, in order:

```
amfid: Restricted entitlements not validated, bailing out. Error ... Code=-427 "Unable to retrieve certificate chain"
amfid: Adhoc signed app with restricted entitlements detected
amfid: .../MacLab not valid: ... Code=-424 "The file is adhoc signed but contains restricted entitlements"
kernel: (AppleMobileFileIntegrity) AMFI: code signature validation failed.
kernel: mac_vnode_check_signature: ... Code has restricted entitlements, but the validation of its code signature failed.
kernel: proc 1730: load code signature error 4 for file "MacLab"
kernel: AMFI: hook..execve() killing xpcproxy (pid 1730): ...
```

That is launchd's "job spawn failed" (xpcproxy killed, exit 137 for a direct start under the runner). Same cause for variant C (`codesign --deep --preserve-metadata=entitlements`: the same entitlements kept, same failure). Variants B (`codesign --force --deep`, no entitlements), D (`-o runtime`, no entitlements) and E (`--preserve-metadata=entitlements -o runtime`) all spawned (`Successfully spawned MacLab`); E spawning while C (the same without `-o runtime`) fails is not explained (E's entitlements were not printed in the probe output, the main-binary print was broken by a path bug in the probe, fixed in the second run). Offline signature comparison (`rcodesign print-signature-info`): per-slice CodeDirectory v0x20500, flags `ADHOC | RUNTIME`, identifier `uk.co.dynacom.inix.macoslab`, runtime 26.0.0, sha256, 95 code digests, requirement set 12 bytes, entitlements plist and DER blob present on every Mach-O of the bundle (main, helper, XPC service, login item, plug-in). The only restricted key is `application-identifier` (main, helper, XPC service, login item and plug-in all carry it); `com.apple.security.app-sandbox` and the others are not restricted.

## 2. Fix

`scripts/xctest/linux_sign.py`: before `rcodesign sign`, every Mach-O under the path whose embedded entitlements hold a restricted key (`application-identifier`, `com.apple.application-identifier`, `keychain-access-groups`, `com.apple.security.application-groups`, `com.apple.developer.*`) is re-signed with those keys removed (`entitlements_of`, `restricted`, `drop_restricted`); the bundle sign then keeps the cleaned set. `examples/xctest-runner/inputs-macos.tar.gz` was rebuilt from `MacLab-macos-universal.zip` with it. Self-test: `scripts/xctest/selftest_runner.py` (reads the blob, selects only the restricted file, cleaned plist, and the bundle sign follows) with a fake rcodesign.

Run 40753007288: the rebuilt MacLab (F) spawns and stays up (`Successfully spawned MacLab`, `open` exit 0, process running 3 s later), `codesign --verify` valid and satisfies its designated requirement, `flags=0x10002(adhoc,runtime)`, universal (x86_64 arm64); the shipped copy (A) now passes too.

## 3. Limits

- Dropping `application-identifier` also removes it from the signed entitlements of the lab app: harmless for the ad hoc oracle runs, wrong for a real distribution signing, which has a certificate and a profile (8.INIX-040).
- The macOS UI test still cannot foreground an app on the VM (10.INIX-507, not worked on).
- `rcodesign` and `--deep` with entitlements for the swbuild stand-in (`scripts/swiftbuild/standins/codesign.py`) is a separate path; it already refuses `--deep` with `--entitlements`.

## 4. visionOS in `runtime-sim-27`

Yes, it tried: in the `aqua=true` runs of 10.INIX-495 and earlier (40679656205, 40687305759, 40692857772, 40716888777) an empty or default `only` made the cells step run `visionos-sim-api` (pass, about 47 s), `visionos-boot-recipes` (fail, about 560 s) and `visionos-sim-probes` (fail, about 387 s), and the Watch and Vision install step also installed `VisionLab`. Cause: `only` was passed empty on the CLI, which the workflow turns into the default list that names the visionOS cells. Fixed in `runtime-sim-27`: `visionos*` cells are removed from `only`, `only=none` runs no cells, and the install step no longer has a visionOS case (10.INIX-485 stays parked). The 26 job `runtime-sim` is left as it was.
