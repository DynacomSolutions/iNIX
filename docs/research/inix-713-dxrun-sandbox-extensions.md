# INIX-713: dxrun's stand-in for the Sandbox policy's extension calls

Row 10.INIX-713 follows 10.INIX-711. There, with `DXRUN_TASKTOKENS=1`, secinitd answered the Catalyst app's sandbox request with
success, but `SECINITD_REPLY_MESSAGE_CONTAINER_ROOT_EXTENSION_KEY` was `""`. secinitd issues that extension with
`__mac_syscall("Sandbox", 5)`. dxrun's Sandbox stand-in answered every Sandbox call with 0 and wrote nothing, and the app stopped on
a `brk` (SIGTRAP, wait status 0x85) 5.5 to 6 s in. On the Mac the app stays alive for 5 s and ends on SIGTERM (exit 143).

## Result

1. **The argument blocks, as dxrun sees them.** `DXRUN_TRACE=2` now prints the first eight 64-bit words of each Sandbox call's
   argument block, the C strings they point at, and for call 5 the first 32 bytes at each other pointer. dxrun reads them through a
   pipe, so a word that is not a readable address gives EFAULT instead of a fault. `artifacts/inix-713/sandbox-calls713.txt` has the
   lines of one Catalyst run:

   | Call | Who | Words seen | Reading |
   | --- | --- | --- | --- |
   | 5 | secinitd | `class` ("com.apple.sandbox.container"), 0, `path` (the container root), 0x30020, `out` (zeroed), the app's pid, the app's pid version | issue: the token goes to `out` |
   | 5 | the app | `class` ("com.apple.app-sandbox.read"), 0, `path` (its own bundle), 0, `out` (zeroed), 0, 0 | issue, no target process |
   | 6 | the app | `token` (from secinitd's reply), its length with the NUL, a pointer to word 3 of the same block, 0, the container root | consume: the handle goes to word 3 |
   | 6 | launchservicesd | the app's bundle token, its length with the NUL, a pointer to word 3 | consume (with result 3's jobs) |

   dxrun's audit tokens carry the pid as the pid version, so words 5 and 6 of secinitd's block are equal under dxrun. On the Mac,
   a token issued to a process carries its pid and pid version as two fields (see "Mac oracle").

   The reading of word 4 as the output buffer was tested, not assumed. A one-off build wrote `DXPROBE713` there. secinitd's reply
   then carried `DXPROBE713` as the extension, and the app passed that string, with length 11, to call 6. With an empty buffer
   there is no call 6: the app stops on the `brk` first.
2. **The stand-in (dxrun, under `DXRUN_TASKTOKENS=1`).** dxrun is both the issuer and the consumer, so the token only has to be
   self-consistent. It is not Apple's token, and no Apple key or kernel secret is reproduced.
   - Issue (5): the path must exist, and a missing or relative path gives ENOENT, as on the Mac. dxrun writes
     `<sha1>;<flags>;<class>;<pid>;<pidversion>;<path>` and a NUL to `out`. The SHA-1 covers the rest under a fixed dxrun key.
     For the container root that is 164 characters. The Mac's outline for the same class and path is 244 characters (145 fixed,
     plus the class and the path; see "Mac oracle"), so a buffer that holds the Mac's token holds ours.
   - Consume (6): dxrun checks the shape and the digest and writes a handle (1, 2, ... per process) to the word that word 2 points
     at. A token that fails the check gives EINVAL, as on the Mac for an altered, cut, empty or made-up token. dxrun enforces no
     sandbox, so a consumed extension is bookkeeping only.
   - Every other Sandbox call still answers 0, and without `DXRUN_TASKTOKENS` nothing changes: dxrun's default behaviour is the
     same (the new trace lines appear only with `DXRUN_TRACE=2` or more), so the regression lanes need no new run.
3. **Catalyst: one step further, then LaunchServices.** With the stand-in, the app consumes secinitd's token, `chdir`s into its
   container and maps the profile. Then it looks up `com.apple.lsd.mapdb` and `com.apple.lsd.modifydb`, gets "no such service"
   (error 3) from lshost, and aborts (SIGABRT, wait status 0x86) 12.5 to 15 s in (`lifecycle-catalyst-no-lsd.json`). 711's Catalyst
   job list ran secinitd, containermanagerd, containermanagerd_system, coreservicesd and dirhelper. It lacked the two LaunchServices
   daemons that a Mac's launchd runs for every app and that 708's MacLab list already runs. `mac688.py jobs catalyst` now also runs
   `com.apple.coreservices.launchservicesd` and `com.apple.lsd`.
4. **Catalyst: EQ with the Mac.** With both, `mac688.py jobs catalyst` (DXRUN_TASKTOKENS=1) is alive after 40 s and ends on SIGTERM
   (0xf), with no job dying and every lsd name checked in, in all five runs with both (one of them traced; `lifecycle-catalyst-tokens.json` is the last, with the final build).
   launchservicesd now also consumes the app's own bundle token (`com.apple.app-sandbox.read`), which the app issues for itself;
   on the Mac, the app's next steps after its sandbox are lsd's modify client and its check-in with launchservicesd. Each part is
   needed:
   - 711's dxrun with the new job list still stops on the `brk` (0x85, 17.5 s; `lifecycle-catalyst-no-extension.json`);
   - the new dxrun with 711's job list aborts at LaunchServices (0x86, above).
5. **MacLab: still EQ with the Mac.** With the new dxrun, `mac688.py jobs maclab` is alive after 40 s and ends on SIGTERM
   (`lifecycle-maclab-tokens.json`).

**Against the Mac** (lifecycle cells MacLab and Catalyst; MacLab reference runs 41030117653 and 42146518206, Catalyst reference runs
41030117653, 42146518206 and 42156559555): **2 EQ, 0 refused**. After 711 it was 1 EQ, 1 refused. There is no next blocker in these
two cells: both apps live through the window and end on SIGTERM, as on the Mac.

Black box throughout. Apple's daemons and the app run as shipped. Nothing was disassembled, decompiled, patched or symbolicated, and
`MAC688_SYMBOLISE` stayed unset. The sources are:
- the argument words at the syscall and the reply bodies dxrun saw;
- the probe string's round trip described in result 1;
- WebKit's open-source `SandboxSPI.h`, for the names and C signatures of the extension calls that the Mac oracle program uses;
- the Mac oracle's output.

## Mac oracle

`oracle713.sh` ran in run 42156559555 (xcode27, ref inix-713, macOS 26.5). The excerpt is `artifacts/inix-713/mac-oracle713.txt`.
(Run 42153084029 before it did not build the program: `audit_token_to_pid` needs `-lbsm`.)

- **Token shape.** `sandbox_extension_issue_file` gives a printable token of 12 fields separated by `;`: a 64-character hex digest,
  `00`, three 8-digit hex fields (zero, or for `issue_file_to_process` `00030000`, the pid and the pid version), the class length
  as 16 hex digits, the class, `01`, `01000018`, a 16-digit hex field that differs between directories, `01`, and the path,
  resolved and in lower case (`/tmp/...` becomes `/private/tmp/...`). Its length is 145 plus the class and the path, for
  example 203 for `com.apple.app-sandbox.read` on a 32-character path.
- **Deterministic.** Issuing the same class for the same path twice gives the same token.
- **Errors.** A missing path and a relative path both give NULL with ENOENT. Flags 0x1 give the 7-character string `invalid`,
  0x2 EPERM and 0x4 ENOTSUP.
- **Consume.** In our unsandboxed program, every good token, including a second consume of the same one, returns handle 0, and
  release of 0 returns 0. A token with its first or last character changed, cut in half, empty, or `not-a-token` returns -1 with
  EINVAL. Release of an unknown handle returns 0.
- **Catalyst.** Alive after 5 s, then SIGTERM (exit 143), as before. secinitd logs the AppSandbox request, the compiled profile
  (25,747 bytes), "container updated" and "AppSandbox request successful". The app then logs
  `container_object_sandbox_extension_activate(container, true): no sandbox token in container` and goes on to LaunchServices: an
  error from `_LSDModifyClient registerItemInfo` (-10819), a connection to `com.apple.coreservices.launchservicesd`, and
  `LSApplicationCheckIn()`. No log line shows the token secinitd issues.

## Commands

The private root is a hard-link copy of 711's at `/var/tmp/inix-713/root`, with its own `etc/passwd` and `etc/master.passwd`. Both
files were unlinked first, so 711's copies are unchanged, and both name `/var/tmp/inix-713/home`, a plain copy of 711's home.

```
sh scripts/darwinuser/build.sh /var/tmp/inix-713/bin/dxrun
DXRUN=/var/tmp/inix-713/bin/dxrun DXROOT=/var/tmp/inix-713/root MACHBROKER=.../machbroker LSHOST=.../lshost DXRUN_TASKTOKENS=1 \
  python3 -I scripts/darwinuser/mac688.py jobs catalyst CatalystLab-maccatalyst-adhoc-min26.zip WORK --alive 40
... jobs maclab MacLab-macos-universal.zip WORK --alive 40
python3 -I scripts/darwinuser/mac688.py compare docs/research/artifacts/inix-713
gh workflow run xctest-oracle.yml --ref inix-713 -f ref=inix-713 -f script=scripts/darwinuser/oracle713.sh -f runner=xcode27
```

Add `DXRUN_TRACE=2 DXRUN_LOG=DIR/%p.log` to see the Sandbox calls and the tokens that dxrun issues and consumes.

## Limits

- dxrun's tokens are not Apple's: they keep the Mac's outline (digest first, `;` between fields, pid and pid version, class, path
  last) but not its fields. A token issued on a Mac fails dxrun's check, and the other way round. Neither side ever sees the
  other's tokens.
- The issue flags are carried in the token but not interpreted. On the Mac, user flags 0x1, 0x2 and 0x4 change the answer;
  secinitd's 0x30020 has not been seen through the public API.
- The Mac returns handle 0 in an unsandboxed process; dxrun counts from 1. Nothing seen depends on the value.
- dxrun enforces no sandbox, so a consumed extension grants nothing that was not already allowed. Release and the other Sandbox
  calls (1, 2, 4, 7, 22, 51) still answer 0 and write nothing.
- The consume block's words 4 to 7 and the issue block's word 1 are not read; their meaning is not observed.

## Files

- `scripts/darwinuser/dxrun/fs.c`: the Sandbox argument trace, and issue (5) and consume (6) under `DXRUN_TASKTOKENS`.
- `scripts/darwinuser/mac688.py`: the Catalyst jobs add launchservicesd and lsd; `compare` of the 713 records.
- `scripts/darwinuser/oracle713.sh`, `scripts/darwinuser/oracle713/sbext.c`: the Mac oracle and our own client program.
- `docs/research/artifacts/inix-713/`: `lifecycle-catalyst-tokens.json`, `lifecycle-maclab-tokens.json`,
  `lifecycle-catalyst-no-lsd.json`, `lifecycle-catalyst-no-extension.json`, `sandbox-calls713.txt`, `mac-oracle713.txt`.
