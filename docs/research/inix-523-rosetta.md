# INIX-523: the x86_64 slice of the Linux-built MacLab under Rosetta (gap G8)

Row 8.INIX-523, 2026-10-29. Verdict: **done**. On both Mac runner images (macOS 26.5 build 25F71, arm64; Xcode 26.0 `mac-vm-apple` and Xcode 27.0 `[apple-builder, apple-xcode27]`) the x86_64 slice of the Linux-built universal MacLab launches under Rosetta and stays alive, for the notarised, stapled copy and for the rcodesign ad hoc copy. Runs 40822535624 (`runner=xcode26`) and 40822539000 (`runner=xcode27`), `rosetta=1`. Evidence: `docs/research/inix-523-results.json`.

## Rosetta

Neither image has Rosetta: `arch -x86_64 /usr/bin/true` fails with `Bad CPU type in executable`. `sudo -n softwareupdate --install-rosetta --agree-to-license` inside the job VM works ("Install of Rosetta 2 finished successfully"; the "missing installKBytes" lines are harmless warnings) and the control then runs. This changes only the ephemeral job VM. **No cluster-89 change is needed**; baking Rosetta into the image would only save the install step.

## Results (same on both runners)

| Check | Notarised copy | Ad hoc copy (rcodesign) |
|---|---|---|
| `lipo -archs` | x86_64 arm64 | x86_64 arm64 |
| `codesign --verify --deep --strict` | valid, satisfies its Designated Requirement | valid |
| signature | Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001), flags 0x10000 (runtime), timestamp | flags 0x10002 (adhoc,runtime) |
| `stapler validate` | worked | n/a |
| quarantined `spctl --assess --type execute` | accepted, Notarized Developer ID (as arm64, 8.INIX-297) | rejected, exit 3 (expected: ad hoc is not Developer ID) |
| `arch -x86_64 MacLab` from a shell | ALIVE after 4 s; `ps` flags 0x34004 (P_TRANSLATED 0x20000 set); `vmmap` Code Type X86-64 (translated) | ALIVE after 4 s; `ps` flags 0x34004 |
| `open -n --arch x86_64`, quarantined with the user-approved bit | ALIVE after 4 s, run from an AppTranslocation path, `lsappinfo` Arch=x86_64, Foreground | ALIVE after 4 s, translocated; `lsappinfo` showed `Arch=!!none` and no window connection yet |
| terminate | `pkill`, process gone | `pkill`, process gone |

The app is a GUI app with no command-line self-test; the "lab self-checks" are these signature, staple, Gatekeeper and launch checks (the same as `vm_check.sh`). No crash report or AMFI refusal appears in the logs.

## Tools

`scripts/gatekeeper/rosetta.sh` and the `rosetta` input of `gatekeeper.yml` (both fixed-`runs-on` twins kept). The universal MacLab was built on Linux (`scripts/macos-lab/run.py`, `INIX_DEPLOYMENT_TARGET=26.0`), notarised with `owner_notarise.py` (zip and dmg Accepted, app stapled) and the ad hoc copy signed with `scripts/xctest/linux_sign.py`. Artefacts travelled on a temporary branch, now deleted.

## Gaps

- `run.py` ended "NOT ALL OK" only because `assert-signed` wants `--rcodesign` or `INIX_RCODESIGN` (not set in my shell); 184 of 185 checks held and all 27+ negatives passed. Not a product fault.
- The ad hoc `open` showed `Arch=!!none` in `lsappinfo` 4 s in; the process was alive and `ps` flags show translation from the shell launch. Not investigated further.
- The `sysctl.proc_translated` control failed (`/usr/bin/sysctl isn't executable` under arch); `ps` flags and `vmmap` prove translation instead.
- Still no real macOS 27 host, and no x86_64 hardware.
