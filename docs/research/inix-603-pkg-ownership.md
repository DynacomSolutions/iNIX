# 10.INIX-603: owner and mode bits of the Linux-built macOS package

Row: 10.INIX-603. Date: 2026-10-31. Evidence of the refusal: `docs/research/inix-268-watch-vision-compare.md` on branch inix-578 (PR #600), Xcode 27 run 41082964570 and Xcode 26 run 41082976324.

## Cause

App Store Connect refused the Linux-built macOS package with server error 90255: "The installer package includes files that are only readable by the root user."

The packages refused in runs 41082964570 and 41082976324 are gone with their draft release, so they could not be dumped. Build 436092 comes from the same `scripts/nested-store/build.py` path, and App Store Connect refused it with the same 90255 (processing in 10.INIX-592, altool in the control below). A dump of it shows exactly one such member, in both the Payload cpio and the Bom:

```
cpio 100600 0 0 ./MacLab.app/Contents/embedded.provisionprofile
bom  100600 0 0 ./MacLab.app/Contents/embedded.provisionprofile
```

`scripts/nested-store/build.py` writes the root profile into the bundle's `Contents` with `ascup.write_private` (mode 0600) after `normalise_modes` had run (before PR #616). `archive.tree()` copies `st_mode & 0o7777` from the disk, and both pkg writers (`make_pkg`, `productbuild_pkg`) packed that mode with owner 0:0. `scripts/asc-upload/build_artefacts.py`, the 8.INIX-273 path, writes the profile before `normalise_modes`, so only the nested path has this order.

## Fix

`scripts/bundle/archive.py`: `store_modes()` runs on the entries of both pkg writers. Group and other may read every file and enter every directory, and may execute what the owner may execute. Every caller goes through these two writers (`assemble.make_macos_pkg`, reached by `scripts/nested-store/build.py` and `scripts/asc-upload/build_artefacts.py`), so a stray 0600 file in any later tree cannot reach a package.

`make_pkg` (the component and generic product form) also wrote root:admin (0:80) in the Bom and 0:0 in the cpio for `/Applications`. Apple writes 0:0 in both (below), so the Bom now has 0:0 too. This answers the "unverified" owner note in `docs/research/inix-124-distribution-layouts.md`, which is not edited here.

The tree the caller passes is not changed.

Two fixes now cover this. PR #616 (10.INIX-592) merged a `chmod 0644` of the profile in `scripts/nested-store/build.py`, which closes the source. `store_modes` is the guard in the writer: it covers any later root-only file, from any caller. Build 436113 below was built without the #616 change, so its VALID verdict proves the writer fix on its own.

## Apple oracle: productbuild and pkgbuild keep the disk modes

`codesign-verify.yml` scope `pkg-inix-603`, run 41124294202, does three things (the jobs are now in `codesign-verify-inix-603.yml`, 13.INIX-637). That run used one matrix job; the org `no-hosted-runners` check refuses an expression in `runs-on`, so the job is now two static jobs, `pkg-ownership-xcode26` and `pkg-ownership-xcode27`, with the same steps. The static form has not been dispatched.
- builds the `pkg_ownership.py fixture` on the macOS VM (a real universal executable, regular 0644, 0755 and 0755-executable members, plus a 0600 profile and a 0700 directory holding a 0600 file);
- packs it with `productbuild --component App.app /Applications`, `pkgbuild --install-location /Applications` and `pkgbuild --ownership preserve`;
- dumps the Payload cpio and the Bom with `pkg_ownership.py dump`, cross-checked with Apple's `lsbom -p mugf` and `cpio -itv`.

| | Xcode 26.0 (17A324), job 124298681613 | Xcode 27.0 (27A266a), job 124298681334 |
|---|---|---|
| productbuild owners | 0:0 (root:wheel) on every member | same |
| productbuild modes | copied from disk: 0600 and 0700 kept on 3 paths, in both cpio and Bom (6 lines) | same |
| productbuild Bom root `.` | mode 000000 (the cpio `.` is 040755) | same |
| pkgbuild default | 0:0, modes from disk, `.` 040755 in both | same |
| pkgbuild `--ownership preserve` | runner's 501:20, modes from disk | same |

The member lines are identical on both Xcodes. They are committed as `docs/research/oracle/productbuild-ownership.txt`. Apple's packaging tools therefore do not normalise modes, so they give no protection against this shape. An Apple-built package holding a 0600 file was not sent through altool, so its verdict is inferred, not measured. The Linux writer deliberately differs from Apple here: it adds the read bits.

Kept difference: productbuild writes the Bom's root entry with mode 0, and the Linux writer writes 040755, as pkgbuild does. The Linux form passed validation (below), so it is recorded in `KNOWN` in `pkg_ownership.py` and not copied.

## Validation (altool --validate-app only, iNIX record dev.inix.throwaway)

Both packages were signed on Linux with the Mac App Distribution and Mac Installer Distribution identities by `scripts/nested-store/build.py --variants macos` (rcodesign 0.29.0, Apple timestamp). They were carried on a draft release `inix-603-oracle`, which was deleted after the run.

| Package | Xcode 26 altool 26.0.18 | Xcode 27 altool 27.0.5 |
|---|---|---|
| `macos` build 436113 (this fix): 0 root-only members | **VALID** (VERIFY SUCCEEDED with no errors) | **VALID** (VERIFY SUCCEEDED with no errors) |
| `macos-before` build 436092 (control, before the fix): profile 0600 in cpio and Bom | REFUSED: the 90255 text, reported as STATE_ERROR.VALIDATION_ERROR, status 409 | REFUSED: code 90255 |

`pkgutil --check-signature` and `codesign --verify --deep --strict` pass on both packages on both Xcodes. Each job ends `failure` because the control is refused, by design, so a `failure` conclusion alone says nothing: read the two `RESULT` lines. The 10.INIX-592 note that altool had accepted the 0600 package does not hold on these two Xcodes: altool refused it. Nothing was uploaded, submitted for review or released.

## Offline cell

`pkg-ownership-selftest` runs `python3 -I scripts/bundle/pkg_ownership.py --self-test`. It builds the same fixture on Linux and packs it with `assemble.make_macos_pkg(min_os="27.0")`. It then compares every Payload and Bom line with the oracle:
- owners must be Apple's (0:0);
- regular modes must be Apple's;
- private members must be Apple's mode with group and other read (and enter, for directories) added;
- the Bom root is the known difference;
- no member may be root-only.

The test also checks that the caller's tree keeps its 0600 file. It checks that the comparison catches the 0600 profile shape of build 436092, a group change and a changed regular mode. It checks that the component form (`product=False`) has no root-only member. With `store_modes` stubbed out, the cell fails on the three private members.

Tests run on Linux: `pkg_ownership.py --self-test`, `pkg_oracle.py --self-test`, `scripts/bundle/selftest.py`, `selftest124.py`, `selftest165.py`, `selftest247.py` (exit 0 each, no failed line), `scripts/runner/selftest.py`, `scripts/asc-upload/selftest.py` and `scripts/nested-store/build.py --self-test`.
