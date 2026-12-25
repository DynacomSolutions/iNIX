# Darwin user space for arm64 Mach-O on Linux (4.INIX-596)

Goal: run Apple's arm64 Darwin binaries on Linux with no macOS and no Apple hardware. Xcode command-line tools come first; the simulator user space comes next. This row builds the foundation. It also covers INIX-588 of `inix-583-mac-retirement.md` (a Mach-O loader under qemu-user).

## Status

Apple's own Xcode 27.0 (27A266a) tools from the public Cirrus `macos-tahoe-xcode` image run on an x86_64 Linux host under stock `qemu-aarch64`. No Mac and no Apple hardware were used. Their output is byte-equal to the committed Mac oracles:

| tool | cases | byte-equal | notes |
|---|---|---|---|
| TextureConverter | 68 `.ktx2` encodes, 26 decodes (52 files) | 68/68, 52/52 | all formats of `examples/texture-fixtures`, including BC1-7 and ASTC LDR and HDR |
| metal (Metal toolchain asset) | 27 kernels × macOS and iOS | 54/54 `.air`, 54/54 `.metallib` | `.air` keeps the source directory; both sides are compared with that path masked |
| momc | 3 models | 2/3 | `Structure` is not repeatable on the Mac either (CFSet order; `inix-402-coredata-omo.md`) |
| mapc | 5 mapping models | 5/5 | |
| coremlc (`coremlcompiler`) | 8 `.mlmodel` | 8/8 | `MLProg.mlpackage` differs only in the MIL version string. The image runs macOS 26.6.2 and the oracle Mac ran 26.5. |
| actool, macOS and iOS | 78 probe catalogues of `inix-528` (39 × 2 platforms) | 78/78 log and partial plist; 54/54 cars equal except one string | The car string is `IR-120(sw)` here and `(hw)` on the Mac (see below). 24 catalogues write no car, as on the Mac. Repeatable since 4.INIX-616: batches 2 and 4 are 78/78, batches 1 and 3 had a 300 s timeout under load, no run exited 255. |
| ibtool, iOS and tvOS | 46 iOS and 1 tvOS storyboards and XIBs | 46/46, 1/1 | `--target-device iphone --target-device ipad` and `tv`, as in `ib-oracle.yml` |
| ibtool, macOS | 118 storyboards and XIBs | 118/118 since 4.INIX-616 | 61 and 63 byte-equal in two batches, the rest equal up to the order of the connections, which the Mac does not repeat either (4.INIX-642: one input gives both orders on the Mac); `TableView` is compared with the warm copy from its job. See 4.INIX-616 and 4.INIX-642 below |
| xcstringstool `generate-symbols` | 27 catalogues | 27/27 in the Xcode 27 form | The oracle is Xcode 26. 6 files are equal as they are. 21 differ only by the `nonisolated` keywords Xcode 27 adds (4.INIX-513). |

Also run, without an oracle to compare against: `clang` compiles a C file (7 s), `ld` links it (2 s) and the linked program runs. Also run: `xcodebuild -version`, `swift-frontend -version`, `lipo`, `llvm-otool`, `pngcrush`, `TextureAtlas`, `ictool`, `simctl` (no CoreSimulator service) and Foundation and SQLite test programs.

So gate 1 is met: momc, then TextureConverter, metal, mapc and coremlc, with ibtool for iOS and tvOS, and actool and ibtool for macOS partly met. Gate 2 status is in "Second gate" below.

## What was built

`scripts/darwinuser/`:

| file | what it does |
|---|---|
| `dxrun/` | `dxrun` is a static, freestanding aarch64 Linux ELF (450 KB, about 4,800 lines of C). It plays the XNU kernel for one Darwin process. `build.sh` builds it with clang and lld, with no aarch64 C library. |
| `mkroot.py` | Builds the Darwin root. It decompresses the arm64e dyld shared cache (13 files, 5.5 GB) from the cryptex `os.dmg` of the Cirrus image. It patches the cache once, offline, with `extract`, `patch` and `unpac`. |
| `sysvol.py` | Reads files, directory trees and the dependency closure of an executable from the sealed system volume (`Macintosh HD`) and from the `Data` volume (Xcode, asset downloads). It searches the APFS B-trees one key range at a time. |
| `fetchroot.sh`, `root/system.txt`, `root/data.txt` | The `sysvol.py many` lines this row used, in order: dyld, `SystemVersion.plist`, ICU data, FeatureFlags, fonts, SF Symbols, the Xcode frameworks and plug-ins, agents, platform AssetRuntime trees, and the Metal toolchain asset. |
| `run.sh` | Runs one Darwin program, bounded: a user scope with a run-time limit, `IOWeight=10`, no core file. It uses `qemu-aarch64 -cpu neoverse-n2,pauth-impdef=on` on x86_64 and runs natively on arm64. |
| `oracle_eq.py` | Compares with the Mac oracles. `ib` maps ibtool's per-run random UUIDs, `air` masks the runner's source directory in Metal `.air`, and `car` compares car files block by block. |

`scripts/sdk/dyldcache.py` got one fix. An LZBITMAP chunk that does not compress is stored after a single `0xff` byte; the 1.7 GB `.01` subcache has 113 such chunks.

### Execution model

- **Start-up.** `dxrun` maps the main executable and Apple's real `/usr/lib/dyld`, the image's own dyld. It builds the kernel's initial stack (`mach_header`, `argc`, `argv`, `envp`, `apple[]`), and a commpage at the XNU addresses, then jumps to dyld. Everything after that is Apple's code: dyld, libSystem, libdispatch, CoreFoundation, Foundation and the tool.
- **CPU.** On x86_64 hosts `dxrun` runs under stock `qemu-aarch64` (user mode, QEMU not patched) with `-cpu neoverse-n2`. The CPU model matters: Apple's cores and the N2 zero 64 bytes with `DC ZVA`. QEMU's `max` CPU zeroes 512 bytes, so libplatform's `bzero` overwrote dyld's memory.
- **Pointer authentication.** PAC is off. `mkroot.py unpac` rewrites every PAC instruction in the cache to what it does with the keys disabled: `pacibsp` and `autibsp` become `nop`, `retab` becomes `ret`, `braa` becomes `br`, and so on. `macho.c` does the same for the executable and dyld at load. Darwin code therefore runs on a host CPU with or without PAC. dyld's own signing instructions are rewritten too, so the pointers it writes into the cache are plain pointers.
- **System calls.** Every `svc #0x80` in mapped Darwin code becomes `brk #0x7dd`, which raises SIGTRAP. The handler runs on a per-thread alternate stack, because Darwin code may use a red zone. It reads `x16` and the arguments from the Linux signal frame. It returns with the Darwin convention: the carry flag for BSD errors, `kern_return_t` for Mach traps.
- **Thread pointer.** `mrs Xt, TPIDRRO_EL0` (Darwin's TSD base) becomes `mrs Xt, TPIDR_EL0`, which `dxrun` sets per thread. Darwin's own `mrs Xt, TPIDR_EL0` (the CPU number, which xzone malloc uses to pick a per-CPU cache) becomes `mov Xt, #0`.
- **Where the patching happens.** It happens at load for the executable, for dyld and for every `mmap` with `PROT_EXEC` of a Mach-O file. The 5.5 GB shared cache is patched once on disk: 704 `svc`, 17,359 `mrs TPIDRRO`, and CPU-number reads in 10,160 instruction sections of 3,649 images.
- **Shared cache.** With `DYLD_SHARED_REGION=private`, dyld maps the cache itself (at 0x180000000, slide 0) and applies the fixups in process. This needs AMFI's `ALLOW_CUSTOM_SHARED_CACHE`, which dxrun grants through `__mac_syscall("AMFI", 90)`. `__map_with_linking_np` returns ENOSYS, so dyld falls back to in-process fixups.
- **Address space.** XNU places a mapping without a fixed address at the first free range above the hint, from low memory up. Linux places it top-down near 128 TiB. xzone malloc keeps a page table for the first 64 GiB only. dxrun therefore places every mapping itself (`vm.c`): `MAP_FIXED_NOREPLACE` at the first gap of `/proc/self/maps` from 12 GiB up, with hints honoured. An earlier version doubled the hint instead of searching for the gap. That pushed thread stacks above 64 GiB, and the BC texture encoders hung.
- **Mach IPC.** Each process has one port name space in dxrun. Messages, port sets, rights, send-once replies, port descriptors and out-of-line data are copied between threads of the process. A port can be in up to 16 port sets at once. CFRunLoop puts its wake-up port in the sets of several modes; before this, actool and ibtoold sat idle for five minutes after writing their output. The kernel objects (task, host, thread, clock, semaphore, mk_timer) answer their MIG routines inside dxrun: `host_info`, `task_info`, `thread_info`, `mach_vm_*` including `mach_vm_copy`, semaphores, special ports, exception ports and restartable ranges.
- **Threads and dispatch.**
  - `bsdthread_create` is `clone`.
  - dxrun serves these with futexes and `ppoll`:
    - the pthread workqueue (`workq_kernreturn`), with pending requests kept per QoS;
    - the cooperative pool bit, which Swift concurrency needs (xcstringstool hung without it);
    - the `KEVENT` and `WORKLOOP` thread kinds of libdispatch;
    - `kevent_qos` and `kevent_id`, which carry workloops with thread requests, sync waiters and owner hand-off but no priority inheritance;
    - `__ulock_wait` and `__ulock_wake`;
    - the psynch mutex and condition variable calls.
  - The workloop owner that libdispatch asks the kernel to discover (`NOTE_WL_DISCOVER_OWNER`) is the lock word with its low two bits set. The word drops those bits of the thread port name. Before this was fixed, every `dispatch_sync` onto a busy queue waited forever.
- **Files.** A Darwin path is looked up in the Darwin root first (`-r ROOT`: the cache, dyld, Xcode, ICU data), then on the host. The tool therefore reads its inputs and writes its outputs in the host file system.
  - dxrun translates `stat64`, `getdirentries64`, `getattrlist`, `getattrlistbulk`, `fsgetpath`, `statfs64` and the related calls.
  - Directory listings come back in APFS order (name hash), because momc and ibtool write files in listing order.
  - `statfs` reports a local, journaled, writable volume. SQLite opens every database read-only when `MNT_RDONLY` is set, and CoreData then reported "you don't have permission".
  - `F_OFD_*` locks become Linux OFD locks. `F_SETCONFINED` succeeds.
- **Feature flags.** `/System/Library/FeatureFlags` comes from the system volume. CFStringROM and other code ask for flags that change their output.
- **Processes.** `posix_spawn`, `fork` and `execve` start a new dxrun for a Darwin program, under qemu when this one runs emulated. Host programs run as they are. The child gets this dxrun's `DXRUN_*` settings even when the parent builds the environment from scratch, as ibtoold does for its agents. `RLIMIT_NOFILE` reads at most 10240 (macOS's maximum). ibtoold probes every descriptor up to the limit before a spawn, and at Linux's 524288 that took minutes under emulation.
- **Signals.** Darwin signal numbers and frames are translated. A fatal signal prints the registers and a frame-pointer backtrace to `DXRUN_LOG`.
- **Tracing.** `DXRUN_TRACE=1` traces system calls, Mach traps, MIG routines and workloop changes. `DXRUN_STRICT=1` stops at the first unimplemented call. `DXRUN_BT=N` prints a backtrace at BSD call `N`.

### What the root holds

- The arm64e shared cache of the cryptex, extracted, patched and with PAC removed.
- From the system volume: `/usr/lib/dyld`, `SystemVersion.plist` (macOS 26.6.2, 25G83), ICU data, FeatureFlags, `/System/Library/Fonts`, `SFSymbols.framework` and CoreTypes.
  - `CoreGlyphs.bundle` and `CoreGlyphsPrivate.bundle` are empty directories on the sealed volume. Their content lives in `SFSymbols.framework/Versions/A/Resources/`, so the root links them there. Without it, NSMenu's check mark measured 12×12 instead of 18×16.
- From the Data volume: Xcode's `Frameworks`, `SharedFrameworks` and `PlugIns` as needed, the agents (`Developer/Library/Xcode/Agents`) and the platform `System/AssetRuntime` trees.
- Also from the Data volume: the Metal toolchain asset. Its path is `/System/Library/AssetsV2/com_apple_MobileAsset_MetalToolchain/389a215aea89fda945178f9fb8bcdc6aa0e20570.asset/AssetData/Restore/022-20184-410.dmg`. It is a UDIF image of 907 MB that `7zz` reads; it holds `Metal.xctoolchain` (3.16 GB, 470 files).
- The image also carries the simulator runtimes, listed in `/Library/Developer/CoreSimulator/Images/images.plist`: iOS 27.0 (24A434), tvOS (24J360), watchOS (24R362) and visionOS (24M362), each under `/System/Library/AssetsV2/com_apple_MobileAsset_*SimulatorRuntime/<hash>.asset/AssetData/Restore`. INIX-597 starts from these.
- The SDKs are the ones 6.INIX-006 extracted (`downloads/xcode-27.0-cirrus/sdks`), linked into each platform, with the versioned names (`MacOSX27.0.sdk` and the others).

## Licences

| component | licence | how it is used |
|---|---|---|
| dxrun, mkroot.py, sysvol.py, fetchroot.sh, run.sh, oracle_eq.py | the iNIX repository's (the repository `LICENSE` file is empty at the time of writing) | written for this row |
| XNU, dyld, libpthread, libplatform, Libsystem, libdispatch, libmalloc sources (apple-oss-distributions) | APSL 2.0 | Read as interface documentation: system call numbers (`syscalls.master`), structure layouts, MIG message layouts, and the workloop and workqueue protocols. No code is copied; the numbers and layouts are facts of the Darwin ABI. `sysnums.h` and `sysnames.h` are generated from `syscalls.master`. |
| Darling | GPL 3 | Design reference only: Darling shows that a user-space Mach server and a system call translation layer work. No code was copied. Darling does not run arm64 at all. |
| lzfse LZVN format | BSD 3-clause (reference decoder) | `sysvol.py` has its own LZVN decoder, written from the opcode description. |
| libzbitmap (Corellium) | MIT | format description, already used by `dyldcache.py` |
| QEMU | GPL 2 | run as a separate, unmodified host program (`qemu-aarch64`); not linked |
| Apple binaries (dyld, the dyld shared cache, Xcode tools and frameworks, the Metal toolchain asset) | Apple's licences (the macOS and Xcode licence agreements) | Read from the public Cirrus image at run time; nothing Apple-made is committed. Running them on non-Apple hardware is outside Apple's licence terms. **The owner has accepted this risk for the project, as for Metal Wine (4.INIX-288).** |

## What runs

Every run used Apple's binaries from the Cirrus image on the <ci-node> Linux host (x86_64, AMD Threadripper PRO 5995WX) under `qemu-aarch64` 11.0.3. The inputs sit at the Mac runner's paths (`<runner-workspace>/...` inside the root), because several tools write the input path into their output. The evidence is in `docs/research/artifacts/inix-596/`.

- **TextureConverter** (`results-texture.txt`): every case of `examples/texture-fixtures/cases.txt` is byte-equal to `inix-528/oracle-xcode27/tex`. That is 68 `.ktx2` files, including the ISPC BC7 and BC6H encoders and ASTC HDR, and 52 decoded files.
- **metal** (`results-metal.txt`): every kernel of `examples/appletools-wide-fixtures/metal` gives `.air` and `.metallib` files byte-equal to `inix-519` for `-target air64-apple-macos` and `air64-apple-ios`. The toolchain is the downloadable Metal toolchain asset, not part of Xcode.
- **momc, mapc, coremlc** (`results-regress.txt`): byte-equal to `inix-519/oracle-xcode27/appletools/wide`, except momc `Structure`. Its `.omo` is not repeatable from run to run on the Mac either.
- **actool** (`results-actool.txt`): the 39 probe catalogues of `inix-528/oracle-xcode27/probe/actool` (the 18 `y-*` cases need TextureConverter outputs that the probe did not commit) were each compiled for macOS and iOS. The log and the partial Info.plist are byte-equal in all 78. The car is byte-equal in all 54 that write one, except the `IR-120(sw)` string. In the full batch, 4 of 78 runs exited 255 with no output after 29–104 s; all 4 passed when run again alone. The cause is not known; it looks like a race in the reuse of the lingering ibtoold daemon.
- **ibtool, iOS and tvOS** (`results-ibtool-ios.txt`, `results-ibtool-tvos.txt`): all 46 iOS fixtures and the tvOS fixture of `inix-519/oracle-xcode27` compile byte-equal. tvOS needs the AppleTVOS and AppleTVSimulator `PrivatePlugIns` in the root; without them ibtool says "can’t determine the type of “Main.storyboard”".
- **ibtool, macOS** (`results-ibtool-macos.txt`): KeyTable01, KeyTable02, KeyTable03, MainMenu, MenuBar, Solved, Window and one TableView compile byte-equal to `inix-519/oracle-xcode27/macos`, after the per-run random UUIDs are mapped. ibtool writes new UUIDs on every run, on the Mac too. ibtool starts `ibtoold` as a daemon that later runs reuse; that also works.
- **xcstringstool** (`results-xcstringstool.txt`): `generate-symbols --language swift` gives the Xcode 27 form of all 27 oracle files that Xcode 26 wrote. 6 are equal as they are. The other 21 match once the `nonisolated` keywords that Xcode 27 adds are removed; 4.INIX-513 measured the same 21-of-27 difference on a Mac. `DupAfterSplit` exits 1 with its key-collision errors and still writes its file, as on the Mac.
- **Unicode file names.** Foundation hands the kernel NFD names (`E` + U+0301), and APFS finds a file whatever its normal form. Files written on Linux are usually NFC. dxrun tries a missing path once in NFC (`nfc.h`, 531 pairs generated from Python's `unicodedata`). Without that, `tables/ÉTable.xcstrings` was "no such file".

## What fails and why

- **actool for tvOS, watchOS and visionOS.** These platforms compile cars through `AssetCatalogSimulatorAgent`, which Xcode launches inside a booted simulator through CoreSimulator. ibtoold asserts in `-[IBPlatformToolDVTTaskExecutionContext launchAndConnectToToolWithLaunchContext:...]`. This needs the simulator user space of INIX-597.
- **actool `IR-120(sw)`.** The car's `EXTENDED_METADATA` names the image pipeline: `IR-120(sw)` here, `IR-120(hw)` on the Mac. The agent finds no Metal device (`IOMainPort failed`), so CoreImage reports software rendering. Pixels, names and every other block are byte-equal. To close this, give the agent a Metal device: an IOKit registry entry plus an `MTLDevice` backed by the Linux GPU work of INIX-598, or a minimal one that only answers the queries CoreUI makes.
- **actool through the remote agent.** On Xcode 27, ibtoold compiles car content in `AssetCatalogAgent-AssetRuntime`. It uses the platform's `System/AssetRuntime` frameworks (CoreUI 1010) over two FIFOs. The extension that registers that compiler (`+[IBICAbstractPlatformAdapter setRemoteLARCARCompiler:]`) lives in `AssetCatalogCocoaTouchKit`, `AssetCatalogAppleTVKit`, `AssetCatalogAppleWatchKit` and `AssetCatalogVisionExtensions`, and in their simulator-platform bundles. With all of them in the root, the agent starts, completes the handshake and writes the car. Without them, actool compiled in process with the cache's CoreUI 975 and the car header differed.
- **Intermittent silent failures** (fixed in 4.INIX-616, see below). 4 of 78 actool batch runs exited 255 with an empty log, and 3 of 118 ibtool runs wrote nothing. The lingering ibtoold daemon was killed by the time limit of the run that started it while it served a later run.
- **ibtool: 107 of 118 macOS cases differed in one flag** (fixed in 4.INIX-616, see below). `_NSCornerView`'s `NSvFlags` read 256 here and 0x80000100 (hidden) on the Mac.
- **ibtool for watchOS and visionOS** was not tried: `inix-519` has no oracle for them.
- **intentbuilderc** failed with "error: Could not load code generator" in this row. It runs since 4.INIX-616 (see below); there is no Mac oracle to compare its output with.
- **Case-insensitive lookup is not emulated.** The Mac's APFS volume ignores case; the Linux file system does not. A project that names a file in another case than on disk works on the Mac and fails here. Nothing in the fixtures does this, but real projects can.
- **Native arm64 hosts were not tested.** No arm64 Linux host was free. The design needs nothing special from the CPU: PAC is removed, and the Darwin 16 KiB pages are mapped as 4 KiB pages. The run is still unproven.

## 4.INIX-616: repeatable batches, the scroller style and intentbuilderc

The evidence is in `docs/research/artifacts/inix-616/`.

### Repeatable batches

- **The cause of the silent failures.** ibtool and actool start `ibtoold` as a daemon and register it in shared memory. Later runs find the daemon there and hand it their work over four FIFOs in `/var/tmp`. Under `run.sh` the daemon lives in the systemd scope of the run that started it. That scope's time limit kills it, sometimes while it serves a later run, and sometimes it leaves its registration behind. The later run then exits 255 or writes nothing.
- **The fix.** Both clients read `IBToolNeverDeque` (and `IBCLIServerNeverDequeue`). With it set, the client runs `ibtoold` itself with its full arguments, once per run, and no daemon outlives the run. `run.sh` now sets it; `DXRUN_IBTOOLD_REUSE=1` keeps the daemon.
- **Proof** (`ac-1.txt` to `ac-4.txt`, `ib-mac-1.txt`, `ib-mac-2.txt`, `ib-ios-1.txt`; `regress-*.txt` for mapc 5/5 and coremlc 8/8). Four actool batches of the 78 macOS and iOS runs: batches 2 and 4 are 78/78 (54 cars equal apart from `IR-120(sw)`, 24 write no car, every log and plist equal). Batches 1 and 3 had one 300 s timeout each, and batch 3 one log changed by the thread dump described in the next item. No run in any of the four exited 255 or wrote nothing without a timeout. Two ibtool macOS batches are 118/118 each, all exit 0, and the iOS regression is 46/46 equal.
- **Timeouts under load are not hangs.** The batch runs have `CPUWeight=20`, and <ci-node> ran at a load average of 60 to 80 throughout. The two timeouts were `t-mips iphoneos` (batch 1) and `x-pixel-prop-bc7 iphoneos` (batch 3). `t-mips iphoneos` then ran 25 times with exit 0 in 30 to 50 s. Two other runs took 282 s and 291 s of wall time for about 42 s of CPU; a SIGPWR thread dump of them showed the main thread computing in CoreFoundation, not waiting. That dump went to the tool's stderr and so into the log of `x-pixel-entry-RGBA8Unorm_sRGB macosx`, which is the one log difference in batch 3. So the timeouts are put down to CPU starvation; that is inferred, not shown for those two runs. Batch 4 used a 900 s limit and its longest run took 188 s. Use a long limit on a busy host. `trap.c` now installs the SIGPWR dump handler in every run, not only with `DXRUN_TRACE`.
- **A rare crash in `statfs`.** libsystem_kernel's `statfs` asks `getattrlist` for volume attributes and reads each one that the returned-attributes bitmap names at its fixed offset. dxrun's bitmap named every requested attribute, including `ATTR_VOL_FSTYPENAME`, `FSSUBTYPE`, `OWNER` and `MOUNTEXTFLAGS`, which it did not pack. `statfs` then read an attribute reference out of uninitialised heap. The one intentbuilderc crash seen (1 in about 20 runs) faulted in that copy, into `statfs`'s `f_fstypename`. `fs.c` now packs those four and `ATTR_VOL_SPACEUSED`, and reports only what it packs.

### Preferences without cfprefsd

- **No preference was ever read.** There is no cfprefsd under dxrun, so every CFPreferences lookup failed and returned nothing. That is why a `.GlobalPreferences.plist` in 4.INIX-596 changed nothing.
- **Direct mode.** With `__CFPREFERENCES_AVOID_DAEMON=1`, CoreFoundation reads and writes the plist files itself. It does that through an in-process XPC listener, and that hung under dxrun: the listener's dispatch mach channel never got the request.
- **The dxrun fix (`kevent.c`, `mach.c`, `thread.c`).** An `EVFILT_MACHPORT` knote with `MACH_RCV_MSG` asks the kernel to receive the message itself, as XNU's `filt_machportprocess` does. The message goes into the knote's buffer, the `kevent_qos` data area, or the 32 KB below a workqueue thread's event list. The event reports it in `ext[0]` (address), `ext[1]` (size) and `fflags` (the `mach_msg` return). dxrun used to report the event with no message, and libdispatch dropped it. `run.sh` now sets `__CFPREFERENCES_AVOID_DAEMON=1`.
- **Where the setting lives.** The any-user global domain, `$ROOT/Library/Preferences/.GlobalPreferences.plist`, which `fetchroot.sh` writes. The in-process server finds the user's home through `/etc/passwd`, not `CFFIXED_USER_HOME`, so a user-domain file would depend on the host account. A probe program (`NSUserDefaults objectForKey:`) reads the value with direct mode and `(nil)` without it.

### The scroller style and the corner view

- **What AppKit reads.** `-[_NSScrollerStyleRecommender init]` reads `AppleShowScrollBars` from NSUserDefaults: `Always` gives the legacy style (0), `WhenScrolling` the overlay style (1), and anything else means automatic. For automatic, it first sets overlay and then schedules an update from the pointing-device hardware.
- **What the Mac oracle shows.** The Mac runners answer legacy. In 4.INIX-519's `variants=cold` probe, the first table view of an ibtoold process is the only one laid out before the update: corner view shown (`NSvFlags` 256), table flags 39845888. Every later table view of the process has the corner view hidden (0x80000100). Of the 110 corner views in the oracle nibs, 109 are hidden and 1 is shown; the shown one is in `TableView`, the first table view of the oracle job.
- **What dxrun did.** The hardware update never arrives, so every table view stayed as the cold first one, and 107 of 118 differed.
- **The fix.** The root pins `AppleShowScrollBars` to `Always`, the value the runners' hardware gives. A run then always lays out like the Mac's second and later table views, which are the oracle for 117 of the 118 cases.
- **The one cold case.** The `TableView` oracle in `macos/compiled` is that job's cold first table view. It is compared with the warm copy of the same document from the same job (`cold/3-TableView`). With no preference, both dxrun runs of `TableView` matched the cold copy; with `Always`, they match the warm one.

### Connection order (EQ-ORDER)

- **What differs.** In 57 of the 118 cases in the first batch and 55 in the second, the storyboard's window-controller nib holds the same objects as the oracle but `NSIBObjectData`'s connections in another order. Which cases differ changes from batch to batch.
- **How it is compared.** `oracle_eq.py ib` now says `EQ-ORDER` when a nib that is not byte-equal has the same object graph. Each object is hashed from its class, its values and what it refers to, ten references deep, with the UUIDs masked and the connection tables unordered. A UUID shared by two objects must also be shared on the other side.
- **Checks on real Mac nibs.** Warm against warm of one document is EQ. Cold against warm of one document is DIFF. `TableViewA` against `TableViewB` is DIFF.
- **Files.** Cases with a different file set, or no output at all, are never EQ.

### intentbuilderc

- **It runs.** `intentbuilderc generate` and `compile` run on Apple's own `.intentdefinition` templates inside `IDEIntentBuilderCore.ideplugin`. `generate` writes Swift (`-language Swift`, 6 files for `Types`) and Objective-C (4 files for `Messages`). `compile` reports the templates' validation errors, as they are templates, and writes the compiled file for `Workouts`.
- **Why it works now.** The 4.INIX-596 error "Could not load code generator" is gone with the root of this row, with or without the preference changes. That root has `Contents/version.plist` and the other Xcode bundle files, and `/usr/share/firmlinks`; DVTFoundation crashed or failed without them.
- **Not proven.** There is no Mac oracle for intentbuilderc, so its output is unverified (follow-up row). Proven since 4.INIX-641: equal to a Mac capture on our own fixtures (docs/research/inix-641-intentbuilderc-appintents-codesign.md).

## 4.INIX-642: the connection order is not repeatable

The evidence is in `docs/research/artifacts/inix-642/`. `oracle_eq.py order` prints a nib's connections in archive order as source>destination tags.

### Only two orders exist

- **What moves.** Every macOS table-view storyboard's window-controller nib has five connections. The owner's `sceneController` outlet is always first and the user-defined runtime attributes connector always last. The three in between are the window controller's `storyboard` and `window` outlets and the view controller's `storyboard` outlet. Only the view controller's outlet moves. It comes either last (`OWN>WC WC>SB WC>WIN VC>SB`, order X) or first (`OWN>WC VC>SB WC>SB WC>WIN`, order Y). The window controller's two outlets stay together, so ibtool groups the connections by source and takes the two sources from an unordered collection.
- **In the oracle.** Of the 110 `TableView*` nibs in `inix-519/oracle-xcode27/macos/compiled`, 54 are X and 56 are Y, with documents that differ only in their IDs and a size.

### The Mac is not repeatable

The `ib-oracle.yml` variant `repeat` (run 41491713672, Xcode 27.0 27A266a, `apple-xcode27`) compiled `TableViewS105`, `TableViewS58` and `TableViewA` ten times each in a fresh `ibtoold` (`IBToolNeverDeque`, as dxrun runs it) and ten times through the shared daemon (`mac-orders.txt`, `mac-repeat/`):

| document | fresh `ibtoold`: X / Y | shared daemon: X / Y | 4.INIX-519 oracle |
|---|---|---|---|
| `TableViewS105` | 6 / 4 | 7 / 3 | X |
| `TableViewS58` | 5 / 5 | 9 / 1 | Y |
| `TableViewA` | 7 / 3 | 5 / 5 | Y |

The same input, on the same Mac, in the same job, gives both orders. The cold probe of this run wrote `1-S105-first` in order Y; the same step in 4.INIX-519 wrote X. Apart from the order, every daemon compile is EQ or EQ-ORDER against the 4.INIX-519 oracle. Every fresh compile is DIFF only because a fresh `ibtoold` lays out its first table view cold (4.INIX-519); the ten fresh `TableViewS105` compiles against 4.INIX-519's cold `1-S105-first` are 6 EQ and 4 EQ-ORDER.

### Under dxrun the order varies too

- **Unseeded.** Ten dxrun compiles of `TableViewS105` in a row gave X seven times and Y three times (`dxrun-repeat.txt`).
- **Seeded.** `DXRUN_SEED=N` (new in this row) replaces every random byte dxrun hands a process (the `malloc_entropy`, `ptr_munge` and `stack_guard` strings and `getentropy`) with a stream from the seed. It does not fix the order: seed 3 gave X in the sweep and then X once and Y three times in four more compiles, and seed 1 gave Y five times (`dxrun-seeded.txt`, 17 compiles over seeds 1 to 9: 14 Y, 3 X). The UUIDs also still differ between runs with one seed. So the order depends on more than the entropy a process is given: thread timing and the addresses the host's `mmap` returns are left, and neither is fixed on the Mac either.
- **The rule, as far as it can be found.** ibtool takes the two controllers from an unordered collection, whose order follows the process's state rather than the document. No rule over the document predicts it.

### Gate

ibtool macOS output cannot be made byte-equal to a single Mac capture in these cases, because the Mac itself writes either order for the same input. The gate stays `EQ-ORDER`: byte-equal, or the same object graph with the connections in another order. `oracle_eq.py ib` already says this; its docstring now points here.

### The actool control-image cases

`control-image` for `appletvos`, `watchos` and `xros` still exits 134 under dxrun (`inix-616/ac-*.txt`). Those platforms' AssetRuntime runs in the simulator, so the three cases wait for INIX-597 and stay refused here.

## 4.INIX-640: pre-bound shared cache

The evidence is in `docs/research/artifacts/inix-640/`.

### What dyld did on every start

- **The cost.** The 13 data mappings of the three `.dylddata` subcaches carry slide info version 5: 26,905,776 chained pointers in 23,263 pages of 16 KiB. dyld rebased all of them in each process before `main`. `strace` of `lipo -info` shows three windows, 0.60 s, 0.44 s and 0.05 s, between the `mprotect` calls that open and close the read-only mappings. Every rebased page became a private copy: 358 MB peak RSS and 100,000 page faults for `lipo` (`rss-<ci-node>.txt`).
- **Why it can be done once.** dyld maps the cache at its unslid address (0x180000000, slide 0) under dxrun. With the keys disabled (`unpac` and dxrun's patch of dyld), dyld stores an authenticated pointer unsigned. The rebased bytes are therefore the same in every process.

### What was built

- **`mkroot.py prebind ROOT`.** It applies the slide info for slide 0, offline, once: a plain pointer becomes `0x180000000 + runtimeOffset` with `high8` in the top byte, an authenticated one `0x180000000 + runtimeOffset`. Each page start is then set to NO_REBASE (0xffff), so dyld's rebase loop finds nothing. The headers and the slide info's place are unchanged, and dxrun is unchanged. A file is written as a copy and renamed over the old one, so a root that shares it through a hard link keeps the original. A second run changes nothing. Slide info other than version 5 is refused. It rewrites three files, 495 MB.
- **`prebind_check.py DXRUN ORIG_ROOT PREBOUND_ROOT`.** It starts `lipo -info FIFO` with the original root, waits until it blocks on the fifo, and reads dyld's own rebased mappings from `/proc/PID/mem`. It compares them word by word with the pre-bound files.
- **`startbench.sh OUT RUNS ROOT_A ROOT_B`.** It times four short programs, interleaving runs on the original and the pre-bound root.
- **`selftest.py`** (cell `darwinuser-prebind-selftest`). It checks prebind on a synthetic two-file cache: a plain and an authenticated pointer, NO_REBASE, idempotence, the hard link, and the refusal of version 3.

### Equal to what dyld writes

- **Memory** (`prebind-check-<ci-node>.txt`). All 6 read-only data mappings and 4 of the 7 writable ones are equal to dyld's rebased memory, word for word. Words differ only where the program writes at run time: 14 and 906 words in `__DATA` and `__DATA_DIRTY` of `.02`, and 7 in its TPRO mapping, which prebind does not touch (it has no rebased pages) and where dyld keeps its state. Two runs on the original root differ from each other in the same places: 2, 194 and 1 words (heap pointers, counters and libdispatch's cookie).
- **Outputs** (`eq-original.txt`, `eq-prebound.txt`). The same 20 runs with each root are byte-equal to the Mac oracles: coremlc 8/8, mapc 5/5, TextureConverter 4/4 (RGBA8, BC7 with ISPC, ASTC 4x4, ASTC 4x4 HDR), and ibtool iOS 3/3 (`oracle_eq.py ib`).

### Start-up time

On <ci-node> (x86_64, `qemu-aarch64`, host load about 175), 8 interleaved runs each (`startbench-<ci-node>.txt`):

| program | original root, median (min) | pre-bound root, median (min) | saved |
|---|---|---|---|
| `lipo -info` | 2.91 s (1.71 s) | 0.63 s (0.55 s) | 2.28 s |
| `xcstringstool --help` | 2.02 s (1.67 s) | 0.62 s (0.53 s) | 1.40 s |
| `xcodebuild -version` | 3.60 s (2.02 s) | 1.28 s (0.89 s) | 2.33 s |
| `swift-frontend -version` | 4.00 s (2.96 s) | 1.96 s (1.75 s) | 2.04 s |

- **Memory.** `lipo` peaks at 73 MB with 3,800 page faults, against 358 MB and 100,000. The cache's data pages stay clean and shared between processes.
- **Long tools.** Their totals hardly move: ibtool's 70 s and mapc's 10 to 23 s go to work after start-up.
- **Native arm64 Linux: not measured.** The cluster has no arm64 Linux host. Every Linux node (<ci-node>, <ci-node>, <ci-node>, <ci-node>, <ci-node>) and every ARC runner set is amd64, and the only arm64 node is the macOS virtual kubelet. 10.INIX-370 found the same. `startbench.sh` and `prebind_check.py` run unchanged on an arm64 host (run.sh runs dxrun natively there), with a root copied from <ci-node> and `prebind` applied.

## Performance

These are wall-clock times under `qemu-aarch64` on the x86_64 host, one run each, with nothing cached between runs except the page cache.

| run | time |
|---|---|
| hello (C, libSystem only) | 1.3 s |
| Foundation test program | 1.5 s |
| `xcodebuild -version` | 2 s |
| `xcstringstool --help`, `generate-symbols` | 2 s |
| coremlc, one `.mlmodel` | 1–3 s |
| `swift-frontend -version` | 4 s |
| TextureConverter, one image (BC7 with ISPC, ASTC HDR, RGBA8) | 2–7 s |
| metal, one kernel to `.air` and `.metallib` | 6–7 s (21 s for the largest) |
| clang, one C file | 7 s |
| mapc | 9 s |
| momc | 12 s |
| actool, one catalogue (ibtoold already running) | 8–40 s |
| ibtool, one storyboard | 40–50 s |

Most of the time goes to start-up. dyld applied the fixups of the 5.5 GB cache in process, because the shared region is private; 4.INIX-640 below pre-binds the cache and removes that cost. qemu translates the code on first use. ibtoold also maps 144 Xcode images from outside the cache on each start. Native arm64 would remove the translation cost.

## Second gate: intake tools

The intake components of `inix-521-xcode-intake.md` are actool, ibtool, momc, mapc, coremlc, App Intents, signing, Swift Build, LLVM and lld, `xcodebuild` and `xctest`.

| component | status on Linux under dxrun |
|---|---|
| actool | macOS and iOS: 78 of 78 runs byte-equal apart from the car's `IR-120(sw)` string, in every batch since 4.INIX-616. tvOS, watchOS and visionOS need the simulator (INIX-597). |
| ibtool | macOS: 118 of 118 since 4.INIX-616 (61 and 63 byte-equal in two batches, the rest equal up to the order of the nib's connections, which the Mac does not repeat, so no capture fixes it; 4.INIX-642). iOS 46 of 46 and tvOS 1 of 1 byte-equal. |
| momc | 2 of 3 byte-equal; the third is not repeatable on the Mac |
| mapc | 5 of 5 |
| coremlc | 8 of 8 `.mlmodel`; `.mlpackage` differs only in the OS version string |
| metal, metallib | 54 of 54 each |
| TextureConverter | 68 of 68 and 52 of 52 |
| xcstringstool | 27 of 27 in the Xcode 27 form |
| LLVM, lld (Xcode's clang and ld) | compile and link a C program that then runs; not compared with an oracle |
| xcodebuild, swift-frontend | start and report their versions. A build was not tried; Swift Build is Linux-native in iNIX already. |
| intentbuilderc | 8 of 8 since 4.INIX-641: `generate` (Swift and Objective-C) byte-equal, `compile` byte-equal apart from `INIntentDefinitionSystemVersion` (the build of the macOS that ran it), validation errors and exit codes equal |
| App Intents (`appintentsmetadataprocessor`) | 2 of 2 byte-equal since 4.INIX-641, on the scripts/appintents min fixture |
| signing (`codesign`) | ad-hoc signing, `-v --strict` and `-d -vvv`: 12 of 12 byte-equal since 4.INIX-641 (plain, `-i`, `--options runtime`, `--entitlements`) |
| xctest | not tried. xctest on macOS needs only the in-process pieces built here; xctest for iOS is INIX-597. |

## Plan for the simulator user space (INIX-597)

An iOS simulator process is a macOS process. The macOS kernel runs it, the macOS dyld loads it, and that dyld then loads the runtime's `dyld_sim` and the simulator's own shared cache. Everything here that serves a macOS process therefore carries over. What is new is the set of services a booted simulator gives its processes: `launchd_sim`, XPC services, notifyd, cfprefsd, IOSurface and the graphics stack.

1. **Runtime root.** Read the iOS 27.0 simulator runtime (24A434) from the Cirrus Data volume (`com_apple_MobileAsset_iOSSimulatorRuntime`). Read it the way the Metal toolchain asset is read: its `Restore` dmg, then the cryptex inside it. Extract the simulator shared cache (`dyld_sim_shared_cache_arm64*`) with `mkroot.py extract`, `patch` and `unpac`. The cache is arm64, so `unpac` has less to do. Serve the runtime as a second root at the path CoreSimulator uses (`DYLD_ROOT_PATH`, `SIMULATOR_ROOT`).
2. **`dyld_sim` start.** Start a simulator executable the way `simctl spawn` does: the host dyld with `DYLD_ROOT_PATH`, the simulator environment variables, and the `apple[]` strings that name the simulator. The first program is a C `hello` built for `arm64-apple-ios27.0-simulator` with the iPhoneSimulator SDK, then Foundation. The missing calls will show in `DXRUN_STRICT`, as they did for the macOS tools.
3. **Cross-process Mach IPC.** Today each dxrun holds the port name space of its own process. Simulator services talk across processes over Mach ports: XPC, bootstrap lookups, notifyd, cfprefsd and testmanagerd. This needs one Mach IPC broker per simulator: a small host daemon or a shared-memory port table, like Darling's darlingserver. It must carry port rights, send-once replies and out-of-line memory (memfd) between dxrun processes. Port sets, workloops and the `kevent` port filters must work across processes too. This is the largest piece.
4. **`launchd_sim` and XPC.** Run the runtime's own `launchd_sim` under dxrun with the host bootstrap port the broker gives it. Let it start the jobs of its plists that the tests need: `notifyd`, `cfprefsd`, `logd` (or `os_log` to the console), `testmanagerd`, and `installd` for hosted tests. libxpc in the simulator cache then works unchanged, because it only needs Mach and launchd.
5. **XCTest without a host app (logic tests).** Run the runtime's `xctest` agent on a test bundle built by the iNIX Linux toolchain. Results go to stdout, and the `.xcresult` follows from testmanagerd's protocol when that is wanted. CoreFoundation and Foundation run loops already work here (mk_timer, port sets, workloops). This is the INIX-597 gate for unit tests.
6. **IOSurface, IOKit and graphics (hosted and UI tests).** dxrun answers MIG on the host port today, but IOKit's matching and user clients are not there (`IOMainPort failed`).
   - Add an IOKit registry with `IOSurfaceRoot`: surfaces backed by memfd, with lookup by ID and global names across processes through the broker.
   - Add the Metal device that CoreAnimation and the simulator's renderer need, from INIX-598, or a software device.
   - Add `backboardd` and `SpringBoard` (or a stub host app launcher), so a hosted test bundle has an app to load into.
   - Once a Metal device exists, the actool `IR-120(sw)` difference and the tvOS, watchOS and visionOS actool paths may also close.

## Effort to the INIX-597 gate

These are agent working days. They are scaled from the comparable pieces of this row: the in-process Mach IPC, kevent and workqueue code of dxrun is about 2,200 lines of C.

| step | effort | risk |
|---|---|---|
| 1. runtime root and simulator cache extraction | 2–3 days | low: same readers |
| 2. `dyld_sim` start, `hello` and Foundation in the simulator | 3–5 days | medium: `dyld_sim` checks the host dyld's interface |
| 3. cross-process Mach IPC broker | 10–15 days | high: the core of Darling's server, written fresh |
| 4. `launchd_sim`, XPC, notifyd, cfprefsd | 5–8 days | medium |
| 5. logic-test XCTest bundles run and report | 3–5 days | medium |
| 6. IOSurface, IOKit, Metal device, hosted and UI tests | 15–25 days | high: depends on INIX-598 |

The ETA to XCTest logic tests in the iOS 27 simulator runtime on Linux (steps 1–5) is 4–6 weeks. Hosted-app and UI tests (step 6) add 3–5 weeks.

## Follow-up

- **INIX-597:** the simulator user space, as planned above. It also unblocks actool for tvOS, watchOS and visionOS.
- **INIX-598:** a Metal device for the agents. It closes the car's `IR-120(sw)` string.
- **4.INIX-640:** the pre-bound shared cache is done (above); the measurement on a native arm64 Linux host waits for such a host.
- **4.INIX-641 (done):** an intentbuilderc oracle on the Mac (`generate` and `compile` of a fixture `.intentdefinition`), then App Intents' metadata processor and `codesign` under dxrun.

## Reproduce

```sh
W=/var/tmp/inix-596; R=$W/root
export INIX_PYDEPS=$W/pydeps INIX_LAYER_CACHE=$W/layers
# 1. the arm64e shared cache: cryptex os.dmg, decompressed, patched, PAC removed
python3 -I scripts/sdk/dyldcache.py os-dmg $W/os.dmg
python3 -I scripts/darwinuser/mkroot.py extract $W/os.dmg $R
python3 -I scripts/darwinuser/mkroot.py patch $R
python3 -I scripts/darwinuser/mkroot.py unpac $R
python3 -I scripts/darwinuser/mkroot.py prebind $R   # 4.INIX-640: the rebase dyld did on every start, done once
# 2. dyld, system resources, Xcode frameworks and agents, the Metal toolchain asset (to $W/mt.dmg)
sh scripts/darwinuser/fetchroot.sh $R $W
# 3. by hand (done once in this row):
#    - Metal: 7zz x $W/mt.dmg -o$W/mt; ln -s $W/mt/Metal.xctoolchain $R/Library/Developer/Toolchains/Metal.xctoolchain
#    - SDKs: link Platforms/<P>.platform/Developer/SDKs/<P>.sdk and <P>27.0.sdk to downloads/xcode-27.0-cirrus/sdks/<P>.platform/...
#    - CoreGlyphs: ln -s ../PrivateFrameworks/SFSymbols.framework/Versions/A/Resources/CoreGlyphs.bundle $R/System/Library/CoreServices/ (and CoreGlyphsPrivate.bundle)
#    - inputs: copy the fixtures to $R<runner-workspace>/... (the oracle's paths); for the actool probe,
#      copy inix-528/oracle-xcode27/probe/actool/in there and run scripts/darwinuser/stage_actool.py on the copy (4.INIX-616)
# 4. build and run
sh scripts/darwinuser/build.sh $W/bin/dxrun
DXRUN=$W/bin/dxrun DXROOT=$R sh scripts/darwinuser/run.sh 240 /Applications/Xcode_27.app/Contents/Developer/usr/bin/momc IN.xcdatamodeld OUT.momd
```

`fetchroot.sh` reads only the files it names through the lazy layer reader. It does not reassemble a disk image. The root is 8.3 GB, the extracted Metal toolchain 3.2 GB.
