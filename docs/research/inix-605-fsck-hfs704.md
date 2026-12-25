# INIX-605: fsck_hfs of hfs-704 on Linux

4.INIX-589 checks the HFS+ images written on Linux with `fsck_hfs` 540.1, built from the vendored Debian `hfsprogs` (`DOWNLOADS/inix-136/hfsprogs.tar.gz`). macOS 26 runs the hfs-704 checker. This row builds Apple's hfs-704 `fsck_hfs` on Linux with clang and checks the same images with it. The result agrees with the Mac, and the damaged copies fail.

## 1. Source

The owner approved one download on 2026-10-31: Apple's hfs sources from `github.com/apple-oss-distributions/hfs`, at the hfs-704 tag, pinned by tag and SHA-256, kept in `/var/tmp/inix-605` only.

There is no tag named plain `hfs-704`. `refs/tags/hfs-704` does not exist, and its archive URL returns 404. The repository has four hfs-704 tags: `hfs-704.0.3.0.2`, `hfs-704.40.4.0.1`, `hfs-704.60.1.0.3` and `hfs-704.60.4`. The Mac of run 39639408468 (macOS 26.0, 25A354) reports `fsck_hfs` `hfs-704.0.3.0.2` (`docs/research/inix-207-results.json`, `host.fsck_hfs`). That is the tag used here, so the checker is the same build the Mac ran.

| Item | Value |
|---|---|
| URL | `https://github.com/apple-oss-distributions/hfs/archive/refs/tags/hfs-704.0.3.0.2.tar.gz` |
| SHA-256 | `95e2508b9f38091f505111fd2154c97c8b1b13a8f01f0b61a1353b0fcfb80958` (1 800 461 bytes) |
| Commit | `0290c341bb23d4a1d1810e75da6d457fd9011c83` (from `git get-tar-commit-id` on the tarball, and the peeled tag of `git ls-remote`) |
| Tag object | `be47bf7d1a0f5891402674f6feeb53c90fc28214` |
| Licence | `APPLE_LICENSE` in the tarball (Apple Public Source License) |
| Local copy | `/var/tmp/inix-605/dl/hfs-704.0.3.0.2.tar.gz` |

This was the only download. A first request for the plain `hfs-704` tag returned 404 and transferred nothing. `git ls-remote --tags` then listed the tags. The pin lives in `scripts/hfsdmg/fsck_check.py` (`HFS704`), in the same way `scripts/hfsdmg/run.py` pins hfsprogs. `build704` refuses a tarball whose SHA-256 differs from the pin.

## 2. Build

`python3 -I scripts/hfsdmg/fsck_check.py run --checker 704 --downloads DIR --work DIR --repo DIR [--out FILE]` builds the checker and then checks the images.

- **Sources.** 35 C files: `fsck_hfs/*.c`, `lib_fsck_hfs/*.c` and `lib_fsck_hfs/dfalib/*.c`. Apple's sources are not changed. Two files are left out:
  - `dfalib/DecompMakeData.c` is a table generator with its own `main`.
  - `dfalib/uuid.c` finds an external journal device through IOKit. Its one function is a shim (see below).
- **Compiler.** clang 22.1.8. Flags: `-O1 -w -std=gnu11 -fcommon -fblocks -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 -DBSD=1 -DDEBUG_BUILD=0 -include hfs704/inix_compat.h`. Four compile jobs run in parallel, and the link uses `-lpthread`. The cell builds in about 2 s.
- **From the hfsprogs tarball** (already vendored and pinned): `BlocksRunTime` (`fsck_messages.c` uses blocks) and BSD `include/bitstring.h`. `<hfs/hfs_format.h>` and `<hfs/hfs_mount.h>` are Apple's own copies in `core/` of the hfs-704 tarball, reached through a symlink in the build's include directory.
- **Warnings** (without `-w`): 26. These are 7 unknown escape sequences, 7 pointer-sign warnings, and 4 format warnings (`off_t` and `UInt64` printed with `%llu`/`%lld`, the same width on LP64 Linux). There are also 3 deprecated non-prototype definitions, 2 gcc-compat, 1 ignored format attribute, 1 qualifier discard and 1 packed-member address. None comes from a shim.

### Shims

Each shim is recorded here and in `scripts/hfsdmg/hfs704/`.

| Shim | Why | Behaviour |
|---|---|---|
| `inix_compat.h` (forced with `-include`) | Darwin `<sys/cdefs.h>` and libc items that glibc lacks | `__printflike` and `__unused`, `uuid_string_t`, `bool` as `_Bool` (not `<stdbool.h>`, because `SRuntime.h` declares `true` and `false` itself), `TRUE`/`FALSE`, `__APPLE_API_PRIVATE`/`__APPLE_API_UNSTABLE` (needed by `hfs_format.h` and `hfs_mount.h`), `XATTR_MAXNAMELEN` 127, `KAUTH_FILESEC_XATTR`, and the BSD `UF_*`/`SF_*` file flags with Darwin values. `O_EXLOCK` and `O_SHLOCK` are 0: the image is a private copy. `F_FREEZE_FS`, `F_THAW_FS`, `F_FULLFSYNC` and `F_NOCACHE` are numbers that Linux `fcntl` rejects; they are reached only for a mounted volume. `SIGINFO` is `SIGUSR1`, and nothing sends it. `ioctl` is renamed `inix_ioctl`. |
| `inix_compat.c` | Darwin calls | `fgetln` (on `getline`). `inix_ioctl` answers `DKIOCGETBLOCKSIZE` and `DKIOCGETBLOCKCOUNT`: 512-byte blocks and size/512 for a regular file, `BLKSSZGET`/`BLKGETSIZE64` for a block device. `DKIOCGETFEATURES`, `DKIOCUNMAP` and `DKIOCSYNCHRONIZECACHE` fail, so `fsck_hfs` never trims; any other request goes to glibc `ioctl`. `statfs`, `fstatfs`, `getmntinfo`, `getfsstat` and `mount` report no mounted file system, which is true of an image file. `sysctlbyname` answers only `hw.memsize` (it sizes the cache). `getvfsbyname` and `sysctl` fail with ENOENT. `fsck_hfsVersionString` is the string Apple's `vers_string` generates, `PROJECT:hfs-704.0.3.0.2`. `OpenDeviceByUUID` returns ENODEV. |
| `sys/disk.h` | Darwin disk ioctls | Private request numbers, `dk_extent_t`, `dk_unmap_t`, `DK_FEATURE_UNMAP`. |
| `sys/mount.h` | Darwin `struct statfs` (`f_flags`, `f_mntonname`) and `MNT_*` | Declarations only; the functions are in `inix_compat.c`. It hides glibc's `<sys/mount.h>`. |
| `sys/sysctl.h` | `struct vfsconf`, `CTL_VFS`, `getvfsbyname`, `sysctl` | Declarations only. |
| `libkern/OSByteOrder.h` | `OSSwap*` byte order macros | On `<endian.h>` and `__builtin_bswap*`. |
| Empty, made by the build (`EMPTY704`) | Included, nothing used on this path | `MacTypes.h`, `TargetConditionals.h`, `util.h`, `os/log.h` (only `#import`ed; no `os_log` call), `os/variant_private.h`, `sys/acl.h`, `sys/appleapiopts.h`, `sys/kauth.h`, `sys/syslimits.h`, `sys/ucred.h`, `IOKit/storage/IOMediaBSDClient.h`. |

`fsck_hfs` sizes its cache at an eighth of RAM. On <ci-node> that was 583 MB resident for an 8 MB volume, and 17 MB with `-c 64m`. The cell passes `-d -n -c 64m` (`FSCK_ARGS["704"]`). The cache size does not change the verdict.

## 3. Results

The volumes come from each UDIF in `docs/research/artifacts/inix-207`, cut by `hfs_partition` as in 4.INIX-589. Each is checked from a private temporary copy, because `fsck_hfs` opens its target read-write even with `-n`. The evidence is `docs/research/artifacts/inix-605/fsck704-linux.json`.

| Image | Verdict (exit) | header-signature control | catalog-node control |
|---|---|---|---|
| `pure.dmg` | `** The volume INIX appears to be OK.` (0) | `** The volume INIX was found corrupt and needs to be repaired.` (8) | `** The volume   was found corrupt and needs to be repaired.` (8) |
| `pure-hfsx-label.dmg` | `** The volume INIX appears to be OK.` (0) | same (8) | same (8) |

Without `-d`, the run on `pure.dmg` prints `Executing fsck_hfs (version hfs-704.0.3.0.2).`, `Checking non-journaled HFS Plus Volume.` and the seven check phases (extents overflow, catalogue, multi-linked files, catalogue hierarchy, extended attributes, volume bitmap, volume information). Then it prints `The volume INIX appears to be OK.` The Mac said `both: The volume INIX appears to be OK (non-journaled HFS Plus)` (`inix-207-results.json`), so the two agree. For the damaged copies, the header-signature copy gives `Volume header needs minor repair`, and the catalogue-node copy gives `Exceeded maximum B-tree depth`.

The 540.1 cell was run again with the refactored build. Its output equals `docs/research/artifacts/inix-589/fsck-linux.json` once the new `volume_lines` field is set aside.

Commands and output lines (logs under `<data-dir>/inix-605/`):

```
INIX_DOWNLOADS=/var/tmp/inix-605/downloads INIX_WORK=/var/tmp/inix-605/rwork python3 -I scripts/runner/run.py run --mode all --strict --only hfsdmg-fsck,hfsdmg-fsck704 --out .../runner-results.json
PASS    hfsdmg-fsck (6362 ms)
PASS    hfsdmg-fsck704 (1959 ms)
2 pass, 0 fail, 0 skipped
python3 -I scripts/hfsdmg/fsck_check.py --self-test
fsck_check self-test: ok
python3 -I scripts/runner/run.py run --mode offline --only hfsdmg-fsck-evidence
PASS    hfsdmg-fsck-evidence (196 ms)
```

`/var/tmp/inix-605/downloads` held `inix-136` (a symlink to the shared downloads) and a hard link to the one hfs-704 tarball. Nothing was copied into the shared downloads directory.

## 4. Cells

- `hfsdmg-fsck` (540.1) is unchanged.
- `hfsdmg-fsck704` (new; toolchain, group `macos`) runs next to it. It needs `INIX_DOWNLOADS` with `inix-136/hfsprogs.tar.gz` and `inix-605/hfs-704.0.3.0.2.tar.gz`, and clang. It runs `fsck_check.py run --checker 704`. Where the hfs-704 tarball is missing, the runner skips the cell; it never fetches it.
- `hfsdmg-fsck-evidence` (offline, in PR CI) now checks both evidence files against the committed images and the Mac result. For hfs-704 it also checks that the Mac's version equals the pinned tag, that the evidence pins the same SHA-256 and arguments, that the shims are present, that the image line is `appears to be OK` and that every control says `was found corrupt`.

**How CI gets the source.** CI fetches nothing new. Neither fsck cell has a `ci` recipe, so no CI leg runs them; they run where `INIX_DOWNLOADS` is set up, as `hfsdmg-fsck` did before. PR CI runs only `hfsdmg-fsck-evidence`, from committed files.

**Vendoring needs the owner.** The approval puts the tarball in `/var/tmp/inix-605` only. To run `hfsdmg-fsck704` from the shared downloads, the tarball must be copied to `DOWNLOADS/inix-605/hfs-704.0.3.0.2.tar.gz` (`<data-dir>/downloads/inix-605/`). That copy needs the owner's yes, because it is a new file outside the approved location. It is a local copy with a SHA-256 check, not a new download. The tarball is kept at `/var/tmp/inix-605/dl/` for that purpose. The rest of `/var/tmp/inix-605` was deleted. Making the cell a CI leg would also need a `scripts/ci/<recipe>-inputs.sh` artefact; that is not done here.

## 5. Limits

- **Image files, not block devices.** The Mac checked the attached slice (`disk7s3`). Here the checker reads a regular file, and prints `$IMG is not a character device` and `CONTINUE? yes`. The `inix_ioctl` block-device branch was not exercised.
- **Journaled volumes.** A dirty journal would be replayed by the kernel on macOS (`journal_replay`, `sysctl` `HFS_REPLAY_JOURNAL`). Here that call fails, and an external journal device is never found. The INIX images are not journaled, so this path did not run.
- **Mounts and trim.** Mount state, live verify (`-l`, freeze), the update mount after a repair, and TRIM are all off. None applies to a read-only check of an image file.
- **Repairs.** Only `-n` was run. Repair paths are built but not exercised.
