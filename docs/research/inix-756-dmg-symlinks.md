# 10.INIX-756: symlinks in the HFS+ dmg writer, and the drag-install `/Applications` link

## Change

- `scripts/distribute/dist.py` `build_dmg`: libdmg-hfsplus's `hfsplus addall` follows symlinks (a dangling one stops it with fopen ENOENT; a framework's `Versions/Current` would be copied as a folder). Each symlink is now taken out of the staging tree (`dmg_links`) and made afterwards with the pinned libdmg's `hfsplus symlink` (kSymLinkFileType `slnk`, creator `rhap`, S_IFLNK, target in the data fork). Every link is read back with `hfsplus ls` before `dmg build`.
- `--applications-link` on `dmg` and `release-macos` adds `/Applications -> /Applications` at the volume root. With it, `release-macos` also checks the link in its dmg verify step.
- `verify --path X.dmg --link NAME=TARGET`: the volume root must hold these links, read as `scripts/gatekeeper/attach726.py` attaches the image.
- dxrun (`scripts/darwinuser/dxrun/path.c`): a link with an absolute target in a host folder named a host path, so `/Volumes/X/Applications` did not resolve. When a host lookup fails, each component is checked: an absolute link target is mapped again through the Darwin root, as xnu's namei does. The last component is followed only by calls that follow it (stat, open without O_NOFOLLOW/O_SYMLINK, access, chdir, statfs, getattrlist without FSOPT_NOFOLLOW, exec); lstat and readlink still see the link.

## Evidence

Fixture: `scripts/distribute/fixtures/applink756.dmg` (made by `dist.py dmg --applications-link --volname A`). It holds A.app, with a framework `Versions/Current -> A`, `F -> Versions/Current/F`, a dangling link and an executable, plus the `/Applications` link.

| Check | Linux (attach726 + dxrun, `lane756.sh`) | Mac (`oracle756.sh`, runs 43190448913 and 43190455063, macOS 26.5) |
|---|---|---|
| UDIF checksums | attach726: verified CRC32 | `hdiutil verify`: VALID |
| HFS+ consistency | - | `fsck_hfs -fn` (hfs-715.120.4): The volume A appears to be OK |
| `/Applications` | symlink -> /Applications, follows: dir [Xcode_27.app] (Darwin root) | Symbolic Link -> /Applications, follows: dir [Safari.app Utilities...] |
| `Versions/Current` | symlink -> A, follows: dir [F] | Symbolic Link -> A, follows: dir [F] |
| `F.framework/F` | symlink -> Versions/Current/F, file 4 bytes "lib" | same |
| `MacOS/A` | file, 3 bytes, executable | Regular File, 3 bytes, -rwxr-xr-x |
| `dangling` | symlink -> nowhere, unresolved | same |

dxrun before the change (`/var/tmp/inix-770/bin/dxrun`): `lane756.sh` fails, because `/Applications` follows to unresolved. The new `examples/consumer-ci/c/selftest.c` case `absolute_symlink_into_darwin_root` fails before the change and passes after it. Run on the Mac with `gh workflow run xctest-oracle.yml -f ref=<sha> -f script=scripts/distribute/oracle756.sh`.

CI: `dist.py --self-test` group 10 (link staging, fixture read, `verify --link`), plus the writer round trip when `INIX_HFS_TOOLS` is set. apple-distribute-check dry-run releases the Catalyst lab with `--applications-link` and runs `verify --link Applications=/Applications`. consumer-setup runs selftest.c (5 cases) under darwin-run.
