# 10.INIX-805: Bun and Node cold start under dxrun

## Target (Mac, run 43693412466 on xcode27, Apple M3 Max VM)
| Command | first run | then (5 runs) |
|---|---|---|
| `/usr/bin/true` (timer offset) | 21 ms | 18-29 ms |
| `node -e 0` (Node 22.21.1) | 1128 ms | 35-42 ms |
| `bun -e 0` (Bun 1.4.4) | 905 ms | 24-39 ms |

Same binaries as on <ci-node> (sha256 checked by `scripts/darwinuser/coldstart805_mac.sh`).

## Where the time goes under dxrun (main, <ci-node>, post-753 root, load average 70-140)
A measurement build (not committed) timed each Darwin trap by kind, the patch scan and the Mach-O loads, written at exit or crash.

| Part | `bun -e 0`, 1.07-1.14 s in dxrun | Node |
|---|---|---|
| dxrun's patch scan of the program's instruction sections | 0.50-0.56 s (77.6 MB, 4 sections) | 0.21-0.23 s (33.9 MB) |
| JS engine start and `-e 0` in qemu (`-e 0` minus `--version`) | 0.42-0.49 s | not measured (Node crashed on main, see 10.INIX-847) |
| dyld, binding and process start in qemu (`--version` minus scan and traps) | 0.14 s | 0.35 s |
| every Darwin trap, in dxrun's handler | 41 ms, 507 traps (largest: one `kqueue`, 16 ms) | 25 ms, 752 traps |
| qemu and dxrun start (dxrun's usage exit) | 13 ms | 13 ms |

The patch scan runs in qemu: dxrun is aarch64 code, so its loop over every instruction word is emulated too.

## Step 1: a pre-filter in the patch scan (this branch)
`dx_patch_text` now skips a word with one table load unless its top byte is one that a rewrite can match (0x9a, 0xd4, 0xd5, 0xd6,
0xd7, 0xda, 0xf8: svc, mrs TPIDR*, hints, PAC*/AUT*/XPAC*, PACGA, BRA*/BLRA*/RETA*, LDRA*). The rewrite of a word is unchanged
(`patch_word`).
- Scan time: Bun 0.50 → 0.26 s, Node 0.23 → 0.12 s. `bun -e 0` wall: 0.82-0.96 s against 1.05-1.41 s on main (same load).
- Byte for byte the same: `DXRUN_PATCH_CHECK=1` patches each section both ways and stops on the first word that differs.
  `scripts/darwinuser/patch805_check.sh` runs programs that way: Bun (`-e 0`, `--version`), Node `--version` and three Bun-built
  programs, 33.9-77.6 MB each, all identical. The probe ran with `DXRUN_PATCH_CHECK=1` on both triples (results in the PR).

## Step 2 (proposal, not built): an on-disk cache of patched images
After step 1 the scan is still 0.12-0.26 s of each run, and CI runs the same binaries many times. The shared cache is already patched
once, offline (`mkroot.py unpac`); this does the same for program images, at run time.

**What is cached.** For each image that dxrun patches from a file (the main executable in `dx_load_macho`; executable `mmap`s of
Mach-O files in bsd.c), the patched pages of its executable segment, page aligned, as one file. On a hit dxrun maps that file
`MAP_PRIVATE | MAP_FIXED` over the segment's pages instead of scanning: no scan, no copy, and the page cache shares the pages between
processes. On a miss dxrun scans as now, then writes the entry (temporary name, then `rename`, so a reader sees all of an entry or none).

**Key** (the entry's file name is the sha256 of these, and the entry's header holds them all again, compared on every hit):
- dxrun's build id: a sha256 of dxrun's sources, put in by `build.sh`, so a changed patch rule never reuses an entry;
- the patch flags: `dx.pac`, `dx.nopatch` and a patch-format version;
- the segment: file offset, size and vmaddr of the segment in the slice (a fat file has several);
- the file's identity: **dev + inode + size + mtime (ns) + ctime (ns)**, from `fstat` of the descriptor dxrun maps.

**Why identity, not a content hash.** A content hash would be read in qemu at every run: sha256 of 89-112 MB in emulated code costs
more than the scan it saves. The identity is one `fstat`. A changed file cannot keep it: writing the file changes mtime and ctime,
`touch -d` can set mtime back but not ctime (only the kernel sets ctime, to the current time, on every change of data or inode), and a
replaced file (new file, `rename` over) has a new inode and ctime. The remaining cases are a file system without ns timestamps (then
same-second changes could match; dxrun would not cache on such a file system: it checks that the ctime has a nanosecond part, or reads
`statx`'s `STATX_BTIME`), and root setting the clock back, which is out of scope. As a second guard, each entry also holds a sha256 of
the original segment bytes, computed once when the entry is written, and on a hit dxrun compares the first and last 16 KB of the
segment with the entry's copy of them.

**Location and size.** `DXRUN_CACHE_DIR`, default `$XDG_CACHE_HOME/dxrun/patched` or `$HOME/.cache/dxrun/patched` (the host's HOME,
which is under `.data/_host` on <ci-node> and the job's work tree in CI). Never `/tmp`: dxrun refuses a directory under `/tmp` or `/var/tmp`.
Bounded: `DXRUN_CACHE_MAX` (default 2 GiB). After a write, if the directory is over the limit, dxrun removes entries oldest first by
mtime; a hit sets its entry's mtime, so the order is least recently used. The directory is mode 0700 and entries are 0600.
`DXRUN_CACHE=0` turns the cache off.

**Expected gain.** The scan's 0.12-0.26 s goes to a `fstat`, an `open` and one `mmap` per image on every run after the first.

## Steps 3 and 4 (measure only, next)
- JS engine start in qemu: how much is JIT code written and translated again (Bun with its JIT off, for measurement only), and qemu's
  translation cache size.
- dyld and process start: counts of binds and fixups; whether a program's segments are mapped more than once.
