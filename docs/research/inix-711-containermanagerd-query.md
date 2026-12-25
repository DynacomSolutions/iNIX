# INIX-711: containermanagerd's container query for the Catalyst app under dxrun

Row 10.INIX-711 follows 10.INIX-708. There, with `DXRUN_TASKTOKENS=1`, secinitd passed coreservicesd's session check-in. It then
answered the Catalyst app's sandbox request with containermanagerd's failure:

```
container_query: Error Domain=MCMErrorDomain Code=149 "Container query {class: 2, persona: (null)} failed with 0 (149) INVALID_CONFIG_FILE; "
```

The app then called `exit(1)`. On the Mac, the app stays alive for 5 s and ends on SIGTERM (exit 143).

## Result

1. **The cause of INVALID_CONFIG_FILE was a broken file in our root, not a missing one.** containermanagerd reads its own
   configuration from `ContainerManagerCommon.framework/Versions/A/Resources`, following the plists' `#Include` chain:
   `LaunchAgent`, `SandboxAffordances.AppGroup`, `Platform`, `Base`, `Containers`, `Container.Class.daemon` and
   `Container.User.Data`. The syscall trace (`DXRUN_TRACE=1`) shows it stop after `Container.User.Data.plist` and go
   straight on to build an error. That file in the root was not a property list. It held 103 bytes: the byte `0xcc`, then
   `bplist00...` with the last byte missing.

   The fault is in our system-volume reader. `sysvol.py` decodes an inline decmpfs file of type 9 as `d[:size]`. On the image, the
   xattr of such a file holds one marker byte (`0xcc`) and then `size` raw bytes: its header says type 9 with size 103, and the
   value has 104 bytes. Every type-9 file fetched so far was wrong in the same way. In the shared roots that is 52 files: the
   MobileDevice `InfoPlist.strings`, several `CodeRequirements` and `PkgInfo`, `icutzformat.txt` and two `InfoPlist.loctable`.
   `sysvol.py` now drops the marker. The 52 files fetched again, and the fixed reader gives the same files with their first byte
   dropped and their last byte back. The root fix is to fetch those files again.
2. **After the fix, the app gets three steps further.** Each new error named the next gap:

   | containermanagerd's answer (class 2) | Cause, from the trace | Fix |
   | --- | --- | --- |
   | 149 INVALID_CONFIG_FILE | `Container.User.Data.plist` broken (above) | `sysvol.py` type 9; the root's type-9 files fetched again; `root/system.txt` lists the Resources folder |
   | 97 INVALID_CODE_SIGNATURE | `csops_audittoken` on secinitd's pid gave ESRCH. secinitd's main thread left through `dispatch_main`, which leaves a zombie thread-group leader, and Linux then gives an empty `/proc/PID/cmdline`. dxrun reads that file to find the peer's program | `cs_path_of` reads the command line from a live thread (`/proc/PID/task/TID/cmdline`) |
   | 34 WRITE_METADATA_DICTIONARY | `open_dprotected_np` (216) was not implemented. containermanagerd writes the container's metadata plist with it | dxrun opens the file with `open(2)` and drops the class, as a volume without content protection does. This is now 10.INIX-694's implementation, merged from inix-708; 694 also adds `openat_dprotected_np` |
   | secinitd: `failed to open "/System/Library/Sandbox/Profiles/frameworks.sb"` | the root held 155 of the 511 profiles | `root/system.txt` lists `/System/Library/Sandbox/Profiles` |
   | secinitd: `container_set_info_value()` | containermanagerd could not map secinitd's `SandboxProfileData`. That is an XPC data object in a `MAP_MEM_VM_COPY` memory entry, and libxpc frees its range once the entry exists. 708's shared mapping then read freed memory | under `DXRUN_TASKTOKENS`, a `MAP_MEM_VM_COPY` entry keeps no source address. The mapping task takes its copy from machbroker, as without the setting |

3. **Catalyst: still refused, with a new blocker after the container.** containermanagerd now creates
   `~/Library/Containers/uk.co.dynacom.inix.ioslab` with its metadata. secinitd stores the compiled profile and replies to the app
   with **success** (`artifacts/inix-711/secinitd-reply711.txt`): the container id, the container root path, the profile data
   (25,827 bytes in a memory entry) and failure code 0. One field is empty:
   `SECINITD_REPLY_MESSAGE_CONTAINER_ROOT_EXTENSION_KEY` is `""`. secinitd issues that extension with
   `__mac_syscall("Sandbox", 5)`. dxrun's Sandbox stand-in answers every Sandbox call with 0 and writes nothing. After mapping the
   profile, the app stops on a `brk` (SIGTRAP, wait status 0x85) 5.5 to 6 s in, with no system call between. Register x1 points at
   the container root path. Two clean runs gave the same result (`lifecycle-catalyst-tokens.json`).

   A sandbox extension is a token that Apple's Sandbox kernel extension issues and checks. Neither the call's argument layout nor
   the token's form is public. Making one up would mean guessing a private kernel interface, which this row's black-box rule bars.
   So the cell stays **refused**, and the blocker is now exact: the container root's sandbox extension.
4. **MacLab: still EQ with the Mac.** With the new dxrun, `mac688.py jobs maclab` (DXRUN_TASKTOKENS=1) is alive after 40 s and
   ends on SIGTERM (0xf), no job dies (`lifecycle-maclab-tokens.json`).

**Against the Mac** (lifecycle cells MacLab and Catalyst; MacLab reference run 41030117653, Catalyst reference runs 41030117653 and
42140592606): **1 EQ, 1 refused**, as after 708. The Catalyst refusal has moved from the container query to the container's
sandbox extension.

Black box throughout. Apple's daemons and the app run as shipped. Nothing was disassembled, decompiled, patched or symbolicated.
`mac688.py jobs` no longer maps crash addresses to Apple symbol names: it does so only with `MAC688_SYMBOLISE=1` set by hand, and
this row never set it. The sources are:
- the syscall trace (paths and errnos);
- the message bodies dxrun saw;
- containermanagerd's own error text;
- the plist files themselves;
- xnu's public `vfs_syscalls.c` (`open_dprotected_np`) and `memory_object_types.h` (`MAP_MEM_VM_COPY`);
- the decmpfs header on the image.

## The 708 leftovers

- **(a) MacLab ad hoc on the Mac.** `oracle688.sh` now re-signs MacLab with `codesign -f -s -` before it runs, which drops the
  entitlements as the dxrun cell's copy does, and prints the entitlements left. See "Mac oracle" below.
- **(b) The two 708 fixes are now the default.** These are gettid's ESRCH and reading `/proc/thread-self/maps` once the main thread
  has left. They no longer need `DXRUN_TASKTOKENS`. The regression lanes ran with this dxrun, which also has 711's
  `cs_path_of`, `open_dprotected_np` and memory-entry changes. Each lane ran one at a time in an IOWeight=10 scope with a timeout:

  | Lane | Result | Committed |
  | --- | --- | --- |
  | `darwinuser-mac678-xctest` (678 root) | pass | pass |
  | `pair675.sh` (`pair675_eq.py`) | 61 EQ, 4 refused, ok | 61 EQ, 4 refused |
  | `wv674.sh watchos` | 22 EQ, ok (same statuses step by step as `inix-695/eq-watchos.txt`) | 22 EQ |
  | `wv674.sh xros` | 22 EQ, ok (same as `inix-695/eq-xros.txt`) | 22 EQ |
  | `tvos673.sh` (699 root, `tvos673_eq.py`) | 19 EQ, ok | 19 EQ |
  | `live697.py run` | 15 EQ, 4 refused, 0 DIFF | 15 EQ, 4 refused, 0 DIFF |

## Mac oracle

`oracle688.sh` with the 711 captures ran in run 42146518206 (xcode27, ref inix-711). The excerpt is `artifacts/inix-711/mac-oracle711.txt`.

- **The configuration file.** The Mac's `Container.User.Data.plist` is 103 bytes and starts `bplist00`. `plutil` reads it as
  `{"#Include" => "Container.User", "containsUserGeneratedData" => true}`. That is exactly what the fixed `sysvol.py` gives.
  `/System/Library/Sandbox/Profiles/frameworks.sb` is 44,539 bytes, the same size as the copy now in the root.
- **Catalyst:** alive after 5 s and ends on SIGTERM (exit 143), as before. secinitd logs the AppSandbox request and the system
  profiles it compiles (`application.sb`, `frameworks.sb`, `system.sb`, `appsandbox-common.sb`, `contacts.sb`). containermanagerd
  then writes the container's metadata three times, which matches the profile and the owners going in with
  `container_set_info_value`. The data container holds `.com.apple.containermanagerd.metadata.plist`, with `MCMMetadataContentClass`
  2 and `SandboxProfileData` of 25,747 bytes. The capture does not show the extension token: no log line in the predicate names it.
- **MacLab:** now re-signed with `codesign -f -s -`, which leaves no entitlements. It is alive after 5 s and ends on SIGTERM
  (exit 143), the same as reference run 41030117653 and the dxrun cell. The kill with exit 137 in run 42140592606 came with the
  signed entitlements.

## Commands

The private root is a hard-link copy of 708's, at `/var/tmp/inix-711/root`. Its user database names `/var/tmp/inix-711/home`.
The 52 type-9 files were fetched again into it. Each old file was unlinked first, so 708's copies are unchanged.
`Sandbox/Profiles` was completed with `sysvol.py tree`.

```
sysvol.py many < LINES                       # get PATH OUT for each type-9 file (SYSVOL_NAME=Data for /Library/Apple)
DXRUN=.../dxrun DXROOT=/var/tmp/inix-711/root MACHBROKER=.../machbroker LSHOST=.../lshost DXRUN_TASKTOKENS=1 \
  python3 -I scripts/darwinuser/mac688.py jobs catalyst CatalystLab-maccatalyst-adhoc-min26.zip WORK --alive 40
... jobs maclab MacLab-macos-universal.zip WORK --alive 40
python3 -I scripts/darwinuser/mac688.py compare docs/research/artifacts/inix-711
```

To read containermanagerd's errors, add `DXRUN_TRACE=4 DXRUN_LOG=DIR/%p.log`. Each process then logs to its own file, and the
app's last received message holds secinitd's reply.

## Limits

- Catalyst stops at the container root's sandbox extension (result 3).
- The shared roots (`/var/tmp/inix-6xx/root`) held the broken type-9 files. 10.INIX-712 fetched them again into every lane root
  on <ci-node> with `scripts/darwinuser/type9check.py` (170 type-9 paths; see `inix-712-type9-reverify.md`).
- `open_dprotected_np` ignores the class, as xnu does on a volume without content protection, so files made this way carry no
  class.

## Files

- `scripts/darwinuser/sysvol.py`: decmpfs type 9 with its marker byte.
- `scripts/darwinuser/root/system.txt`: ContainerManagerCommon's Resources and `/System/Library/Sandbox/Profiles`.
- `scripts/darwinuser/dxrun/bsd.c`: `cs_path_of` for a zombie leader, and gettid's ESRCH by default. `open_dprotected_np` is 694's
  version, from the merge of inix-708.
- `scripts/darwinuser/dxrun/vm.c`: the maps path after the main thread leaves, by default.
- `scripts/darwinuser/dxrun/mach.c`: `MAP_MEM_VM_COPY` entries are not shared. `DXK_ENTRY` answers KERN_NOT_SUPPORTED for an
  entry whose pages are gone, and the mapping task then uses machbroker's copy.
- `scripts/darwinuser/mac688.py`: no symbolication unless `MAC688_SYMBOLISE=1`; `compare` of the 711 records.
- `scripts/darwinuser/oracle688.sh`: MacLab re-signed ad hoc; the 711 captures.
- `docs/research/artifacts/inix-711/`: `lifecycle-maclab-tokens.json`, `lifecycle-catalyst-tokens.json`, `secinitd-reply711.txt`,
  `mac-oracle711.txt`.
