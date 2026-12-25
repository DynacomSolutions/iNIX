#!/bin/sh
# 10.INIX-741: what a consumer does after .github/actions/setup, checked. Run with the action's variables set (GITHUB_ENV, or `. "$INIX_HOME/env.sh"`).
#   sh examples/consumer-ci/check.sh [SCRATCH]     default SCRATCH: $INIX_HOME/consumer-ci
# 13.INIX-905: the workflow runs the steps as parallel jobs, one lane each (CONSUMER_CI_LANE=NAME). With no lane every step runs, as a local run does.
#   build        steps 1 (all three triples), 2, 3, 4, 5, 9 and macOS XCTest
#   darwinapps   WindowServer, AppKit, XPC service, system call and WebKit checks
#   simrun       steps 1 (iOS simulator only), 6 and 11
#   simsvc       steps 10, 12 and 14 (runningboardd and the launchd daemon; they build nothing and read no file of another lane)
#   simlaunch    steps 1 (iOS simulator only), 7
#   xcbuild      step 8 (the Xcode build and test)
#   springboard  step 13
#   siminput     step 14 (14.INIX-812: sim-ui input into TouchProbe under SpringBoard, compared with the Mac)
#   iosnap       step 17
#   projgen      step 15 (10.INIX-912: step 15d adds a cold SpringBoard boot, only when scripts/ci/pingshot-select.sh says INIX_PINGSHOT=run)
#   appshot      step 16
#   CI splits the local groups above into independent jobs. The matrix in consumer-setup-scope.py lists their names.
#   A lane builds what it reads: no lane uses a file another lane made. A lane stops when a variable of its component is missing (never a pass with nothing run).
# 1. swift build of ConsumerHost for arm64-apple-ios-simulator, arm64-apple-ios and arm64-apple-macosx (`--swift-sdk TRIPLE --swift-sdks-path $SDKS`;
#    10.INIX-888: $SDKS is $INIX_SWIFT_SDKS_PATH, never SwiftPM's default folder ~/.swiftpm/swift-sdks, which may hold a stale bundle); each binary's LC_BUILD_VERSION must name that platform (llvm-objdump names: iossimulator, ios, macos) and the package's minimum (iOS 16.0, macOS 13.0).
#    Also the static library product StaticKit of examples/consumer-ci/static (10.INIX-798: the bundle's librarian gets libtool's arguments): a Darwin archive
#    with a symbol table, the same platform and minimum, and the C symbol _static_kit_answer.
# 2. clang --target=arm64-apple-macos11 -isysroot $INIX_SDK_MACOSX -fuse-ld=lld of a CoreFoundation C program (the macOS C probe shape): platform macos, minos 11.0.
# 3. rcodesign ad hoc signature of that binary: a CodeDirectory blob with the ADHOC flag.
# 4. with DXRUN set: dxrun is an aarch64 ELF.
# 5. with DXROOT set (10.INIX-760): run Linux-built Darwin binaries under darwin-run (qemu-aarch64 + dxrun + the Darwin root): the C test binary c/selftest.c
#    (7 cases pass, exit 0; with --fail exit 1, so a failure reaches the caller) and the macOS ConsumerHost of step 1 (Swift, Foundation, AppKit).
#    10.INIX-827: also scripts/darwinuser/fixtures/forkrace.c: 100 forks (each child execs at once) while 10 threads keep every lock family of
#    dxrun busy; it prints "forkrace: ok 100 forks" and exits 0 (before the fix a child inherited a held dxrun lock and never reached exec,
#    usually within the first few forks: consumer secure-fs parallel tests hung).
#    10.INIX-931: a fork child could also wait before exec on qemu-user's own path-lookup lock (util/path.c; one hang in about 25000 forks, main CI run
#    45633033372). run.sh gives qemu QEMU_LD_PREFIX=/, so it takes no such lock; under qemu forkrace checks that setting in /proc/self/environ.
#    10.INIX-945: scripts/darwinuser/fixtures/portnames945.c: rounds of threads, ports, dispatch, fork and posix_spawn leave dxrun's Mach port table
#    where it was (a thread that ended used to keep its name for ever); it prints "portnames945: ok" and exits 0.
# 6. with SIMROOT set (10.INIX-761): the iOS-simulator ConsumerHost of step 1 under sim-run (UIKit), then `swift build --build-tests $INIX_SIM_TEST_FLAGS`
#    for arm64-apple-ios-simulator and the test bundle under sim-xctest: 2 XCTest cases and 2 Swift Testing cases pass, exit 0; with
#    CONSUMER_CI_FAIL=1 one XCTest case fails and the exit code is 1. 10.INIX-790: also scripts/darwinuser/fixtures/dtimer790.c (clang, iOS
#    simulator) under sim-run: dispatch timer sources on workloops, one of them with a scheduler priority (kqueue_workloop_ctl); it prints
#    "dtimer790 ok 40" and exits 0 (before the fix it crashed in __dispatch_source_invoke, as backboardd did after 60 s).
#    10.INIX-825/870: ConsumerHost asks Foundation for "Redo" (table Undo) with -AppleLanguages (fr) and gets the English "Redo" with Foundation's
#    preferred localisation "en", on either runtime, as on the Mac (docs/research/artifacts/inix-870/mac-oracle.txt).
#    14.INIX-807: with INIX_IOSURFACE set, scripts/darwinuser/fixtures/iosurf.c under sim-run with the IOSurface stand-in inserted: its 22 lines equal
#    the Mac's (docs/research/artifacts/inix-663/oracle-41581646533.txt); without the stand-in every IOSurfaceCreate returns NULL.
#    14.INIX-866: with INIX_SIM_FRAMEBUFFER set too, scripts/darwinuser/simfb/swapprobe.m under sim-run with both stand-ins: 12 frames of the swap
#    protocol answer as the Mac's plug-in does (R3 58a), and INIX_SFB_FRAME_DIR holds frames 1, 10 and the last submitted (R3 run 62).
#    14.INIX-867: the stand-in calls the completion block of each frame once (12 callbacks, queue com.apple.SimFramebuffer.2, as R3 58b).
#    14.INIX-868: a second SFBDisplayCreateSwapchain returns the same swapchain (one swapchain, as on the Mac).
# 7. with INIX_SIM_LAUNCH set (10.INIX-778): the SwiftUI app ConsumerApp built for arm64-apple-ios-simulator, packed into ConsumerApp.app (app/Info.plist)
#    with an ad hoc rcodesign signature, then sim-launch: it starts beside the runtime's backboardd, is still running 5 s later, is terminated,
#    exit 0; with SIMCTL_CHILD_CONSUMER_APP_EXIT=1 the app exits at once and sim-launch exits 1.
#    14.INIX-807: with INIX_SIM_FRAMEBUFFER set, scripts/darwinuser/fixtures/screenprobe.m as ScreenProbe.app under sim-launch: the app reads
#    CoreAnimation's main display from backboardd (iNIX SimFramebuffer and IOSurface stand-ins); scripts/darwinuser/cadisplay_eq.py compares it
#    with the Mac's (docs/research/artifacts/inix-807/oracle-43573033566.txt).
#    10.INIX-859: a new device has the Mac's logging filter (c/logfilter859.c): its bytes, debug messages off, info on.
#    10.INIX-871: ConsumerHost as an app with its own en.lproj and fr.lproj, and as one with en.lproj only, asks for "Redo" (Foundation, table Undo)
#    with -AppleLanguages (fr): "Rétablir" and "Redo" on the full runtime, as on the Mac; "Redo" for both on the default runtime (no fr.lproj).
# 8. with INIX_XCODEBUILD set (components: swift dxrun xcodeproj; 10.INIX-742, 10.INIX-743): the Xcode project ConsumerHostApp.xcodeproj, as a Mac job ran it
#    (scripts/xcodeproj-ingest/oracle742.sh, run 43195061378). `inix-xcodebuild ... test`: its app-hosted unit tests run inside ConsumerHostApp.app in the
#    iOS simulator runtime, 3 cases pass, ** TEST SUCCEEDED **, exit 0; with TEST_RUNNER_CONSUMER_CI_FAIL=1 one fails, ** TEST FAILED **, exit 65.
#    `inix-xcodebuild ... archive` (Release, generic/platform=iOS, CODE_SIGNING_ALLOWED=NO): the archive's files are ConsumerHostApp.xcarchive.txt, its
#    Info.plist names the app, arm64 and no signing identity, and the app binary is arm64, platform ios, minos 16.0, unsigned, with the dSYM's UUID.
#    10.INIX-797: ConsumerRenamedApp.xcodeproj is the same project with the app's PRODUCT_NAME = ConsumerRenamed (target and pbxproj file reference stay
#    ConsumerHostApp), as a Tauri iOS project has it. Xcode names the product $(FULL_PRODUCT_NAME): `build` (generic/platform=iOS Simulator) must give
#    ConsumerRenamed.app with executable ConsumerRenamed, and `archive` Products/Applications/ConsumerRenamed.app and dSYMs/ConsumerRenamed.app.dSYM.
# 9. with INIX_LAUNCHCTL set (components: launchd; 10.INIX-751): a launchd user agent, as a consumer's scripts/host-agent-service.sh installs one.
#    scripts/darwinuser/launchd751.sh with the probe job fixtures/agent751.c (clang, macOS): bootstrap into gui/<uid>, the job reaches a TCP
#    listener on 127.0.0.1 and logs "attested and ready", print and list, KeepAlive after kill -9, kickstart -k, kill TERM (the job's SIGTERM
#    handler runs), bootout, the error answers, load and unload, a job that exits 3. launchd751_eq.py compares it with the Mac's launchd
#    (docs/research/artifacts/inix-751/mac-oracle.txt): no DIFF.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
# 10. with sim-launch's inputs (INIX_LSHOST, SIMROOT; 10.INIX-738, 14.INIX-808, render plan R2): runningboardd launches an app through launchd's
#    job routines. scripts/darwinuser/rbs738_linux.sh: RBLaunch.app (fixtures/rblaunch.m, SpringBoard's launch and runningboard entitlements)
#    sends RBSLaunchRequest for RBSProbe.app; lshost answers runningboardd's submit-and-start (0x3e8, spawns the job) and attrs (0x2c8).
#    rbs738_eq.py compares with the Mac (docs/research/artifacts/inix-738/mac-oracle-43577666804.txt): runningboardd stays up, the app is
#    app<bundle id>, its LASSProperties4RB and the attrs reply's keys and types are the Mac's.
# 11. with sim-launch's inputs (INIX_LSHOST, SIMROOT; 10.INIX-862): a live preference change reaches another device process through the
#    runtime's cfprefsd, as on the Mac. scripts/darwinuser/prefs862_linux.sh: Prefs862.app (fixtures/prefs862.m) observes a key, starts itself
#    as the writer, and must get the change notification; prefs862_eq.py compares with the Mac (docs/research/artifacts/inix-862/).
# 12. with the same inputs (14.INIX-830): a launchd daemon lshost starts is osservice<label>. scripts/darwinuser/osservice830_linux.sh runs
#    fixtures/osprobe.m as two jobs (catalogue clientJobs: MachServices, one checking in first) beside backboardd and runningboardd; each asks
#    launchd (0x2c8) and RunningBoard about itself. osservice830_eq.py compares with the Mac (docs/research/artifacts/inix-830/).
# 13. with INIX_SIMBRIDGE and INIX_SIM_FRAMEBUFFER (14.INIX-865): `sim-launch --springboard` boots SpringBoard and opens ScreenProbe through it
#    (fixtures/screenprobe.m draws a test pattern). scripts/darwinuser/sb865_linux.sh: the app's scene is connected with one key window, and the
#    last frame equals the Mac's `simctl io screenshot` (99% within 8/255; docs/research/artifacts/inix-865/). It takes about 9 minutes and 3.5 GB (the 300 s alive window included).
#    14.INIX-809: the scene is foregroundActive; the key window frame, safe area, UIScreen bounds, scale and nativeBounds, the app's RunningBoard task state
#    and its accessibility tree equal the Mac's line by line (docs/research/artifacts/inix-809/).
# 14. with SIMROOT set (14.INIX-806, render plan R0): the CPU render lane, scripts/render/cpurender-lane.sh. AppKit's and UIKit's (screen scale 3) CPU
#    renders of one small view tree under dxrun are byte-equal to the Mac's (oracle runs 43565053599 and 43577443166), by scripts/darwinuser/imgcmp.py --exact.
#    The image-compare tool's unit tests (scripts/render/test_imgcmp.py) are the runner cell render-imgcmp806-tests.
# 16. with INIX_SIM_LAUNCH (14.INIX-921, render plan R4): the in-app window snapshot, scripts/render/appshot-lane.sh. `sim-launch --screenshot` of an app with no scene
#    (no SpringBoard: the library of scripts/darwinuser/appsnap draws the app's window on the CPU) is a 1206x2622 PNG that equals the Mac's `simctl io screenshot`
#    of the same test pattern (99% within 8/255; docs/research/artifacts/inix-865/). Its own lane, so that the springboard lane's time does not grow.
S=${1:-$INIX_HOME/consumer-ci}; mkdir -p "$S"
fail() { echo "FAIL $*" >&2; exit 1; }
# 10.INIX-888: SwiftPM finds ~/.swiftpm from the user database, not from $HOME, so every swift call names the bundle's folder
SDKS=${INIX_SWIFT_SDKS_PATH:-$INIX_HOME/swift-sdks}
[ -f "$SDKS/darwin.artifactbundle/swift-sdk.json" ] || fail "no $SDKS/darwin.artifactbundle/swift-sdk.json (set INIX_SWIFT_SDKS_PATH, as .github/actions/setup does)"
# 13.INIX-905: the lane (see the header)
LANE=${CONSUMER_CI_LANE:-all}
lane() {
  [ "$LANE" = all ] || [ "$LANE" = "$1" ] || [ "$LANE" = "${2:-$1}" ]
}
need() { for v in "$@"; do eval "x=\${$v:-}"; [ -n "$x" ] || fail "lane $LANE: $v is not set (the job's setup lacks the component)"; done; }
case $LANE in
all) ;;
build) need DXRUN DXROOT QEMU INIX_DARWIN_RUN INIX_XCTEST INIX_LAUNCHCTL ;;
darwinrun) need DXRUN DXROOT QEMU INIX_DARWIN_RUN INIX_XCTEST INIX_LAUNCHCTL ;;
darwinapps) need DXRUN DXROOT QEMU INIX_DARWIN_RUN INIX_MACHBROKER INIX_LSHOST_MACOS ;;
darwinservices) need DXRUN DXROOT QEMU INIX_DARWIN_RUN INIX_MACHBROKER INIX_LSHOST_MACOS ;;
simrun) need SIMROOT INIX_SIM_DEVELOPER INIX_SIM_TEST_FLAGS INIX_IOSURFACE INIX_SIM_FRAMEBUFFER INIX_LSHOST ;;
simsvc) need SIMROOT INIX_LSHOST ;;
simservices) need SIMROOT INIX_LSHOST ;;
simlaunch) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER ;;
simapp) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER ;;
xcbuild) need SIMROOT INIX_XCODEBUILD ;;
xctest) need SIMROOT INIX_XCODEBUILD ;;
springboard) need SIMROOT INIX_SIMBRIDGE INIX_SIM_FRAMEBUFFER ;;
siminput) need SIMROOT INIX_SIMBRIDGE INIX_SIM_FRAMEBUFFER ;;
projgen) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER INIX_XCODEBUILD INIX_PROTOBUF_DIR ;;
projgenrun) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER INIX_XCODEBUILD INIX_PROTOBUF_DIR ;;
pingshot) need SIMROOT INIX_SIM_LAUNCH INIX_SIMBRIDGE INIX_XCODEBUILD INIX_PROTOBUF_DIR ;;
simprefs) need SIMROOT INIX_LSHOST ;;
appshot) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN ;;
snapshot) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN ;;
iosnap) need SIMROOT INIX_SIMBRIDGE INIX_SIM_FRAMEBUFFER INIX_SIM_LAUNCH INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN ;;
sdks) need INIX_CLANG INIX_RCODESIGN ;;
darwinwebkit) need DXRUN DXROOT INIX_DARWIN_RUN INIX_MACHBROKER INIX_LSHOST_MACOS ;;
simrender) need SIMROOT ;;
simdevice) need SIMROOT INIX_SIM_LAUNCH INIX_SIM_FRAMEBUFFER ;;
xcarchive) need INIX_XCODEBUILD ;;
wkhost) need SIMROOT INIX_SIM_LAUNCH INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN ;;
*) fail "unknown CONSUMER_CI_LANE '$LANE'" ;;
esac
# 10.INIX-912: step 15d boots SpringBoard cold, so the lane projgen needs INIX_SIMBRIDGE only when that step runs (INIX_PINGSHOT=skip from scripts/ci/pingshot-select.sh turns it off)
pingshot_on() { [ "${INIX_PINGSHOT:-run}" != skip ]; }
[ "$LANE" != projgen ] || ! pingshot_on || need INIX_SIMBRIDGE
# platform number and minos of a Mach-O's LC_BUILD_VERSION
bv() { "$INIX_LLVM_BIN/llvm-objdump" --macho --private-headers "$1" | awk '/cmd LC_BUILD_VERSION/ {b=1} b && $1=="platform" {p=$2} b && $1=="minos" {print p, $2; exit}'; }

for t in "arm64-apple-ios-simulator iossimulator 16.0" "arm64-apple-ios ios 16.0" "arm64-apple-macosx macos 13.0"; do
  set -- $t
  case "$LANE:$1" in all:*|build:*|sdks:arm64-apple-ios*|darwinrun:arm64-apple-macosx|simrun:arm64-apple-ios-simulator|simlaunch:arm64-apple-ios-simulator|simdevice:arm64-apple-ios-simulator) ;; *) continue ;; esac
  swift build --package-path "$here" --swift-sdk "$1" --swift-sdks-path "$SDKS" --build-system native -c release --product ConsumerHost --scratch-path "$S/build" >"$S/$1.log" 2>&1 \
    || { tail -n 40 "$S/$1.log" >&2; fail "swift build --swift-sdk $1"; }
  b=$S/build/$1/release/ConsumerHost
  [ -f "$b" ] || fail "$1: no $b"
  got=$(bv "$b"); [ "$got" = "$2 $3" ] || fail "$1: LC_BUILD_VERSION '$got', want '$2 $3'"
  echo "ok swift build --swift-sdk $1: ConsumerHost platform $2 minos $3"
  swift build --package-path "$here/static" --swift-sdk "$1" --swift-sdks-path "$SDKS" --build-system native -c release --product StaticKit --scratch-path "$S/static-build" >"$S/static-$1.log" 2>&1 \
    || { tail -n 40 "$S/static-$1.log" >&2; fail "swift build --product StaticKit --swift-sdk $1"; }
  a=$S/static-build/$1/release/libStaticKit.a
  [ -f "$a" ] || fail "$1: no $a"
  [ "$(head -c 7 "$a")" = '!<arch>' ] && [ "$(head -c 11 "$a" | tail -c 3)" = '#1/' ] && [ "$(head -c 77 "$a" | tail -c 9)" = '__.SYMDEF' ] \
    || fail "$1: $a is not a Darwin archive with a symbol table, as libtool -static writes"
  got=$(bv "$a"); [ "$got" = "$2 $3" ] || fail "$1: libStaticKit.a LC_BUILD_VERSION '$got', want '$2 $3'"
  "$INIX_LLVM_BIN/llvm-nm" --defined-only "$a" | grep -q ' T _static_kit_answer$' || fail "$1: libStaticKit.a has no _static_kit_answer"
  echo "ok swift build --swift-sdk $1: static product libStaticKit.a, Darwin archive, platform $2 minos $3"
done

if lane build sdks; then
  sh "$here/check-darwin-clang.sh" "$S/darwin-clang"
  "$INIX_CLANG" --target=arm64-apple-macos11 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -framework CoreFoundation -o "$S/hello" "$here/c/hello.c"
  got=$(bv "$S/hello"); [ "$got" = "macos 11.0" ] || fail "clang hello: LC_BUILD_VERSION '$got', want 'macos 11.0'"
  echo "ok clang + ld64.lld arm64-apple-macos11: platform macos minos 11.0"

  rm -f "$S/hello.signed"
  "$INIX_RCODESIGN" sign "$S/hello" "$S/hello.signed" >"$S/sign.log" 2>&1 || { cat "$S/sign.log" >&2; fail "rcodesign sign"; }
  "$INIX_RCODESIGN" print-signature-info "$S/hello.signed" > "$S/siginfo.txt"
  grep -q "slot: CodeDirectory" "$S/siginfo.txt" && grep -q "CodeSignatureFlags(ADHOC)" "$S/siginfo.txt" || { cat "$S/siginfo.txt" >&2; fail "rcodesign: no ad hoc CodeDirectory"; }
  echo "ok rcodesign ad hoc signature"
fi

if lane build darwinrun && [ -n "${DXRUN:-}" ]; then
  # ELF magic, then e_machine (offset 18, little endian) 0xb7 = EM_AARCH64
  [ "$(od -An -tx1 -N4 "$DXRUN" | tr -d ' ')" = 7f454c46 ] && [ "$(od -An -tx1 -j18 -N2 "$DXRUN" | tr -d ' ')" = b700 ] || fail "dxrun is not an aarch64 ELF"
  echo "ok dxrun is an aarch64 ELF"
fi

if lane build darwinrun && [ -n "${DXROOT:-}" ]; then
  [ -f "$DXROOT/System/Library/dyld/dyld_shared_cache_arm64e" ] && [ -x "$QEMU" ] || fail "DXROOT has no shared cache or QEMU is missing"
  "$INIX_CLANG" --target=arm64-apple-macos11 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -framework CoreFoundation -o "$S/selftest" "$here/c/selftest.c"
  rc=0; darwin-run 600 "$S/selftest" "$S" > "$S/selftest.out" 2>&1 || rc=$?
  cat "$S/selftest.out"
  [ $rc -eq 0 ] && [ "$(grep -c ' \.\.\. ok$' "$S/selftest.out")" -eq 8 ] || fail "selftest under darwin-run: rc $rc, want 0 and 8 ok cases"
  # 10.INIX-835: the first program dxrun loads needs an execute bit, as a Mac shell's exec: a 0644 copy of selftest is refused with exit 126 and
  # "Permission denied" (EACCES), a missing one exits 127 (the Mac record in docs/research/artifacts/inix-835); the 0755 copy ran above
  cp "$S/selftest" "$S/selftest-0644"; chmod 0644 "$S/selftest-0644"
  rc=0; darwin-run 600 "$S/selftest-0644" "$S" > "$S/selftest-0644.out" 2>&1 || rc=$?
  [ $rc -eq 126 ] && grep -q "Permission denied" "$S/selftest-0644.out" && ! grep -q ' \.\.\. ok$' "$S/selftest-0644.out" \
    || { cat "$S/selftest-0644.out" >&2; fail "darwin-run of a 0644 program: rc $rc, want 126 and Permission denied"; }
  rc=0; darwin-run 600 "$S/selftest-missing" > "$S/selftest-missing.out" 2>&1 || rc=$?
  [ $rc -eq 127 ] || { cat "$S/selftest-missing.out" >&2; fail "darwin-run of a missing program: rc $rc, want 127"; }
  echo "ok darwin-run refuses a program without an execute bit (126, Permission denied) and a missing one (127)"
  echo "ok darwin-run selftest: 8 cases passed"
  rc=0; darwin-run 600 "$S/selftest" "$S" --fail > "$S/selftest-fail.out" 2>&1 || rc=$?
  [ $rc -eq 1 ] && grep -q '^test deliberate_failure \.\.\. FAILED$' "$S/selftest-fail.out" || { cat "$S/selftest-fail.out" >&2; fail "selftest --fail under darwin-run: rc $rc, want 1"; }
  echo "ok darwin-run passes a failing test's exit code through (1)"
  out=$(darwin-run 600 "$S/build/arm64-apple-macosx/release/ConsumerHost" dxrun 2>&1) || { echo "$out" >&2; fail "ConsumerHost under darwin-run"; }
  echo "$out" | grep -q '"name":"dxrun"' && echo "$out" | grep -q '"ui":"NSView"' || { echo "$out" >&2; fail "ConsumerHost under darwin-run printed '$out'"; }
  echo "ok darwin-run ConsumerHost (Swift, Foundation, AppKit): $out"
  developer_guest=$(dirname "$(dirname "$(dirname "$INIX_XCTEST")")")
  platform_developer_guest="$developer_guest/Platforms/MacOSX.platform/Developer"
  platform_developer_host="$DXROOT$platform_developer_guest"
  frameworks="$platform_developer_host/Library/Frameworks"
  developer_lib="$platform_developer_host/usr/lib"
  [ -d "$developer_lib/XCTest.swiftmodule" ] || fail "DXROOT has no macOS XCTest Swift overlay at $developer_lib/XCTest.swiftmodule"
  swift build --package-path "$here" --swift-sdk arm64-apple-macosx --swift-sdks-path "$SDKS" --build-system native --build-tests -c release --scratch-path "$S/build" \
    -Xswiftc -F -Xswiftc "$frameworks" -Xswiftc -I -Xswiftc "$developer_lib" \
    -Xlinker -F -Xlinker "$frameworks" -Xlinker -L -Xlinker "$developer_lib" \
    >"$S/macos-tests.log" 2>&1 || { tail -n 40 "$S/macos-tests.log" >&2; fail "swift build --build-tests --swift-sdk arm64-apple-macosx"; }
  xt="$S/build/arm64-apple-macosx/release/consumer-ciPackageTests.xctest"
  [ -f "$xt/Contents/MacOS/consumer-ciPackageTests" ] || fail "SwiftPM did not create a macOS XCTest bundle at $xt"
  got=$(bv "$xt/Contents/MacOS/consumer-ciPackageTests"); [ "$got" = "macos 13.0" ] || fail "macOS XCTest bundle: LC_BUILD_VERSION '$got', want 'macos 13.0'"
  rc=0
  env "DYLD_FRAMEWORK_PATH=$platform_developer_guest/Library/Frameworks:$platform_developer_guest/Library/PrivateFrameworks" \
    "DYLD_LIBRARY_PATH=$platform_developer_guest/usr/lib" darwin-run 600 "$INIX_XCTEST" "$xt" >"$S/macos-xctest.out" 2>&1 || rc=$?
  cat "$S/macos-xctest.out"
  [ "$rc" -eq 0 ] && grep -q "Executed 2 tests, with 0 failures" "$S/macos-xctest.out" && grep -q "Test run with 2 tests in 0 suites passed" "$S/macos-xctest.out" \
    || fail "macOS tests: rc $rc, want 0, 2 XCTest cases and 2 Swift Testing cases passed"
  echo "ok macOS tests: 2 XCTest cases and 2 Swift Testing cases passed on the Darwin target"
  rc=0
  env CONSUMER_CI_FAIL=1 \
    "DYLD_FRAMEWORK_PATH=$platform_developer_guest/Library/Frameworks:$platform_developer_guest/Library/PrivateFrameworks" \
    "DYLD_LIBRARY_PATH=$platform_developer_guest/usr/lib" darwin-run 600 "$INIX_XCTEST" "$xt" >"$S/macos-xctest-fail.out" 2>&1 || rc=$?
  [ "$rc" -eq 1 ] && grep -q "Executed 2 tests, with 1 failure" "$S/macos-xctest-fail.out" \
    || { cat "$S/macos-xctest-fail.out" >&2; fail "macOS XCTest failure control: rc $rc, want 1 and 1 failed XCTest case"; }
  echo "ok macOS XCTest returns exit code 1 for a failing assertion"
  # mo-734w4v: a failing @Test alone (both XCTest cases pass) must reach the exit code too
  rc=0
  env CONSUMER_CI_FAIL_ST=1 \
    "DYLD_FRAMEWORK_PATH=$platform_developer_guest/Library/Frameworks:$platform_developer_guest/Library/PrivateFrameworks" \
    "DYLD_LIBRARY_PATH=$platform_developer_guest/usr/lib" darwin-run 600 "$INIX_XCTEST" "$xt" >"$S/macos-swifttesting-fail.out" 2>&1 || rc=$?
  [ "$rc" -eq 1 ] && grep -q "Executed 2 tests, with 0 failures" "$S/macos-swifttesting-fail.out" && grep -q "Test run with 2 tests in 0 suites failed" "$S/macos-swifttesting-fail.out" \
    || { cat "$S/macos-swifttesting-fail.out" >&2; fail "macOS Swift Testing failure control: rc $rc, want 1 and 1 failed Swift Testing case"; }
  echo "ok macOS Swift Testing returns exit code 1 for a failing expectation"
  "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$S/forkrace" \
    "$here/../../scripts/darwinuser/fixtures/forkrace.c" || fail "clang forkrace"
  # 10.INIX-931: under qemu-user (any host but arm64) forkrace also checks that qemu runs with QEMU_LD_PREFIX=/ (run.sh), in itself and in each exec target
  fq=; [ "$(uname -m)" = aarch64 ] || fq=FORKRACE_QEMU=1
  rc=0; out=$(env "TMPDIR=$S" $fq darwin-run 300 "$S/forkrace" 100 2>&1) || rc=$?
  [ $rc -eq 0 ] && echo "$out" | grep -q '^forkrace: ok 100 forks' || { echo "$out" | tail -n 20 >&2; fail "forkrace under darwin-run: rc $rc, want 0 and 'forkrace: ok 100 forks'"; }
  echo "ok darwin-run forkrace: $(echo "$out" | tail -n 1)"
  # 10.INIX-945: dxrun keeps no Mach port name for a thread that ended (65536 per process: one forkrace run of an hour made the process die with
  # "out of Mach port names"). portnames945 reads the lowest free name before and after rounds of each kind of work (threads, detached threads,
  # ports, send rights, dispatch, fork, posix_spawn) and exits 1 when one kind grew the table by more than 8 names.
  "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$S/portnames945" \
    "$here/../../scripts/darwinuser/fixtures/portnames945.c" || fail "clang portnames945"
  rc=0; out=$(env "TMPDIR=$S" darwin-run 300 "$S/portnames945" 100 2>&1) || rc=$?
  [ $rc -eq 0 ] && echo "$out" | grep -q '^portnames945: ok$' || { echo "$out" | tail -n 20 >&2; fail "portnames945 under darwin-run: rc $rc, want 0 and 'portnames945: ok'"; }
  echo "ok darwin-run Mach port names: no growth over threads, ports, dispatch, fork and spawn ($(echo "$out" | grep -c ' rounds, ') kinds)"
  # 10.INIX-804: CGEventSourceCreate(HIDSystemState) and CGEventCreate* succeed through darwin-run's macOS session (wshost) without deadlocking on com.apple.windowserver.active
  "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -framework CoreGraphics -framework CoreFoundation -o "$S/cgevent804" \
    "$here/../../scripts/darwinuser/fixtures/cgevent804.c" || fail "clang cgevent804"
  rc=0; out=$(env "TMPDIR=$S" darwin-run 60 "$S/cgevent804" 2>&1) || rc=$?
  [ $rc -eq 0 ] && echo "$out" | grep -q '^cgevent804: ok$' || { echo "$out" | tail -n 20 >&2; fail "cgevent804 under darwin-run: rc $rc, want 0 and 'cgevent804: ok'"; }
  echo "ok darwin-run CGEventSourceCreate and CGEvent creation through WindowServer stand-in: $(echo "$out" | tail -n 1)"
fi
if lane simrun && [ -n "${SIMROOT:-}" ]; then
  [ -f "$SIMROOT/System/Library/CoreServices/SystemVersion.plist" ] && [ -x "$INIX_SIM_DEVELOPER/Library/Xcode/Agents/xctest" ] || fail "SIMROOT has no runtime or INIX_SIM_DEVELOPER no xctest agent"
  out=$(sim-run 600 "$S/build/arm64-apple-ios-simulator/release/ConsumerHost" sim 2>&1) || { echo "$out" >&2; fail "iOS-simulator ConsumerHost under sim-run"; }
  echo "$out" | grep -q '"name":"sim"' && echo "$out" | grep -q '"ui":"UIView"' || { echo "$out" >&2; fail "iOS-simulator ConsumerHost under sim-run printed '$out'"; }
  echo "ok sim-run ConsumerHost (Swift, Foundation, UIKit in the iOS simulator runtime): $out"
  # 10.INIX-825/870: a system string asked for in French. A process with no localisations of its own (a bare executable under sim-run, as
  # under `simctl spawn`) gets Foundation's English "Redo" with preferredLocalizations ["en"], whether fr.lproj is there (the full runtime,
  # sim-locales: all) or not (the default): the Mac gives that for simctl spawn, simctl launch and macOS (xctest-oracle run 44186005966,
  # docs/research/artifacts/inix-870/mac-oracle.txt). 825 wanted "Rétablir" on the full runtime, which the Mac does not give.
  out=$(sim-run 600 "$S/build/arm64-apple-ios-simulator/release/ConsumerHost" locale Redo Undo -AppleLanguages '(fr)' 2>&1) || { echo "$out" >&2; fail "ConsumerHost locale under sim-run"; }
  echo "$out" | grep -q '"preferredLanguages":\["fr' || { echo "$out" >&2; fail "ConsumerHost locale: -AppleLanguages (fr) did not take: $out"; }
  want='"preferredLocalizations":["en"],"value":["Redo"]'
  echo "$out" | grep -qF "$want" || { echo "$out" >&2; fail "ConsumerHost locale: want $want, got $out"; }
  echo "ok French system string under sim-run: $want, as on the Mac (fr.lproj $( [ -d "$SIMROOT/System/Library/Frameworks/Foundation.framework/fr.lproj" ] && echo present || echo absent))"
  # INIX_SIM_TEST_FLAGS is several words: left unquoted on purpose
  swift build --package-path "$here" --swift-sdk arm64-apple-ios-simulator --swift-sdks-path "$SDKS" --build-system native --build-tests --scratch-path "$S/build" $INIX_SIM_TEST_FLAGS \
    >"$S/sim-tests.log" 2>&1 || { tail -n 40 "$S/sim-tests.log" >&2; fail "swift build --build-tests --swift-sdk arm64-apple-ios-simulator"; }
  xt=$S/build/arm64-apple-ios-simulator/debug/consumer-ciPackageTests.xctest
  got=$(bv "$xt/Contents/MacOS/consumer-ciPackageTests"); [ "$got" = "iossimulator 16.0" ] || fail "test bundle: LC_BUILD_VERSION '$got', want 'iossimulator 16.0'"
  rc=0; sim-xctest 600 "$xt" > "$S/sim-xctest.out" 2>&1 || rc=$?
  cat "$S/sim-xctest.out"
  [ $rc -eq 0 ] && grep -q "Executed 2 tests, with 0 failures" "$S/sim-xctest.out" && grep -q "Test run with 2 tests in 0 suites passed" "$S/sim-xctest.out" \
    || fail "sim-xctest: rc $rc, want 0, 2 XCTest cases and 2 Swift Testing cases passed"
  echo "ok sim-xctest: 2 XCTest cases and 2 Swift Testing cases passed in the iOS simulator runtime"
  rc=0; SIM_EXTRA_ENV=CONSUMER_CI_FAIL=1 sim-xctest 600 "$xt" > "$S/sim-xctest-fail.out" 2>&1 || rc=$?
  [ $rc -eq 1 ] && grep -q "Executed 2 tests, with 1 failure" "$S/sim-xctest-fail.out" || { cat "$S/sim-xctest-fail.out" >&2; fail "sim-xctest with CONSUMER_CI_FAIL=1: rc $rc, want 1"; }
  echo "ok sim-xctest passes a failing test's exit code through (1)"
  "$INIX_CLANG" --target=arm64-apple-ios18.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -o "$S/dtimer790" \
    "$here/../../scripts/darwinuser/fixtures/dtimer790.c" || fail "clang dtimer790"
  rc=0; out=$(sim-run 600 "$S/dtimer790" 40 2>&1) || rc=$?
  [ $rc -eq 0 ] && echo "$out" | grep -q '^dtimer790 ok 40 ' || { echo "$out" | tail -n 40 >&2; fail "dtimer790 under sim-run: rc $rc, want 0 and 'dtimer790 ok 40'"; }
  echo "ok sim-run dtimer790: dispatch timer sources on workloops, one with a scheduler priority ($(echo "$out" | tail -n 1))"
  if [ -n "${INIX_IOSURFACE:-}" ]; then
    "$INIX_CLANG" --target=arm64-apple-ios18.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -framework IOKit -framework IOSurface \
      -framework CoreFoundation -o "$S/iosurf" "$here/../../scripts/darwinuser/fixtures/iosurf.c" || fail "clang iosurf"
    awk '/^--- iosurf$/{p=1;next} /^--- /{p=0} p && NF' "$here/../../docs/research/artifacts/inix-663/oracle-41581646533.txt" > "$S/iosurf.mac"
    rc=0; SIM_EXTRA_ENV="DYLD_INSERT_LIBRARIES=$INIX_IOSURFACE" sim-run 600 "$S/iosurf" > "$S/iosurf.out" 2> "$S/iosurf.err" || rc=$?
    [ $rc -eq 0 ] && [ "$(wc -l < "$S/iosurf.mac")" -eq 22 ] && grep -v '^$' "$S/iosurf.out" | diff "$S/iosurf.mac" - >&2 \
      || { tail -n 20 "$S/iosurf.err" >&2; fail "iosurf with the IOSurface stand-in: rc $rc, want 0 and the Mac's 22 lines (10.INIX-663 run 41581646533)"; }
    echo "ok sim-run iosurf with the IOSurface stand-in: create, lock, values, use count, lookup in process and child equal the Mac's 22 lines"
    if [ -n "${INIX_SIM_FRAMEBUFFER:-}" ]; then
      # 14.INIX-866: the swap protocol of the SimFramebuffer stand-in, as the Mac's plug-in answers it (R3 58a) and the frame dump (R3 run 62)
      "$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -fobjc-arc -framework Foundation \
        -framework IOSurface -o "$S/swapprobe" "$here/../../scripts/darwinuser/simfb/swapprobe.m" || fail "clang swapprobe"
      rm -rf "$S/sfbframes"; mkdir -p "$S/sfbframes"
      rc=0; SIM_EXTRA_ENV="DYLD_INSERT_LIBRARIES=$INIX_IOSURFACE SIMULATOR_FRAMEBUFFER_FRAMEWORK=$INIX_SIM_FRAMEBUFFER INIX_SFB_FRAME_DIR=$S/sfbframes" \
        sim-run 600 "$S/swapprobe" > "$S/swapprobe.out" 2> "$S/swapprobe.err" || rc=$?
      want='swapprobe: 12 frames: begin 1, add 1, callback queue com.apple.SimFramebuffer.2, submit 1'
      wantcb='swapprobe: 12 callbacks: error NULL, swapchain same, ctx in frame order, t_begin from SwapBegin, t_done not before t_begin, queue com.apple.SimFramebuffer.2'
      wantsc='swapprobe: second CreateSwapchain: the same swapchain'
      wantown='swapprobe: own queue, stack block: 3 of 3 callbacks'
      [ $rc -eq 0 ] && grep -qxF "$want" "$S/swapprobe.out" && grep -qxF "$wantcb" "$S/swapprobe.out" && grep -qxF "$wantsc" "$S/swapprobe.out" && grep -qxF "$wantown" "$S/swapprobe.out" && grep -q '^swapprobe: dump last: SFBF .* colour of frame 12$' "$S/swapprobe.out" \
        || { cat "$S/swapprobe.out" >&2; tail -n 20 "$S/swapprobe.err" >&2; fail "swapprobe with the SimFramebuffer stand-in: rc $rc, want 0, '$want', '$wantcb', '$wantsc', '$wantown' and frame 12 in the last dump"; }
      echo "ok sim-run swapprobe: the stand-in's swap protocol as the Mac's (begin 1, add 1, queue com.apple.SimFramebuffer.2, submit 1), 12 completion callbacks, 3 more on the queue of the caller, one swapchain, frames 1, 10 and the last dumped"
    fi
  fi
fi
if lane simlaunch simapp && [ -n "${INIX_SIM_LAUNCH:-}" ]; then
  swift build --package-path "$here" --swift-sdk arm64-apple-ios-simulator --swift-sdks-path "$SDKS" --build-system native -c release --product ConsumerApp --scratch-path "$S/build" \
    >"$S/app.log" 2>&1 || { tail -n 40 "$S/app.log" >&2; fail "swift build --product ConsumerApp --swift-sdk arm64-apple-ios-simulator"; }
  A=$S/ConsumerApp.app; rm -rf "$A"; mkdir -p "$A"
  cp "$here/app/Info.plist" "$A/Info.plist"; cp "$S/build/arm64-apple-ios-simulator/release/ConsumerApp" "$A/ConsumerApp"
  got=$(bv "$A/ConsumerApp"); [ "$got" = "iossimulator 16.0" ] || fail "ConsumerApp: LC_BUILD_VERSION '$got', want 'iossimulator 16.0'"
  "$INIX_RCODESIGN" sign "$A" >"$S/app-sign.log" 2>&1 || { cat "$S/app-sign.log" >&2; fail "rcodesign sign ConsumerApp.app"; }
  rc=0; sim-launch --alive 5 --wait-for "ConsumerApp: started" "$A" > "$S/sim-launch.out" 2>&1 || rc=$?
  cat "$S/sim-launch.out"
  [ $rc -eq 0 ] && grep -q '^uk\.co\.dynacom\.inix\.consumerapp: [0-9][0-9]*$' "$S/sim-launch.out" && grep -q '^ConsumerApp: started, .*"ui":"UIView"' "$S/sim-launch.out" \
    && grep -q '^alive after 5 s$' "$S/sim-launch.out" && grep -q '^terminated$' "$S/sim-launch.out" \
    || fail "sim-launch ConsumerApp.app: rc $rc, want 0, the app started, alive after 5 s, terminated"
  echo "ok sim-launch: the SwiftUI app started beside backboardd, was alive after 5 s and was terminated (exit 0)"
  rc=0; SIMCTL_CHILD_CONSUMER_APP_EXIT=1 sim-launch --alive 5 --wait-for "ConsumerApp: started" "$A" > "$S/sim-launch-exit.out" 2>&1 || rc=$?
  [ $rc -eq 1 ] && ! grep -q '^alive after' "$S/sim-launch-exit.out" || { cat "$S/sim-launch-exit.out" >&2; fail "sim-launch of an app that exits at once: rc $rc, want 1"; }
  echo "ok sim-launch reports an app that does not stay up (exit 1)"
  if [ -n "${INIX_SIM_FRAMEBUFFER:-}" ]; then
    P=$S/ScreenProbe.app; rm -rf "$P"; mkdir -p "$P"; cp "$here/../../scripts/darwinuser/fixtures/screenprobe-Info.plist" "$P/Info.plist"
    "$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -framework UIKit -framework Foundation \
      -framework CoreGraphics -o "$P/ScreenProbe" "$here/../../scripts/darwinuser/fixtures/screenprobe.m" || fail "clang ScreenProbe"
    "$INIX_RCODESIGN" sign "$P" >"$S/sp-sign.log" 2>&1 || { cat "$S/sp-sign.log" >&2; fail "rcodesign sign ScreenProbe.app"; }
    rc=0; SIMCTL_CHILD_SCREENPROBE_DIRECT=1 sim-launch --alive 5 --wait-for "screenprobe: direct cadisplay uniqueId" "$P" > "$S/screenprobe.out" 2>&1 || rc=$?
    [ $rc -eq 0 ] && python3 -I "$here/../../scripts/darwinuser/cadisplay_eq.py" "$here/../../docs/research/artifacts/inix-807/oracle-43573033566.txt" "$S/screenprobe.out" >&2 \
      || { tail -n 40 "$S/screenprobe.out" >&2; fail "ScreenProbe under sim-launch: rc $rc, want 0 and CoreAnimation's main display equal to the Mac's (14.INIX-807)"; }
    echo "ok sim-launch ScreenProbe: CoreAnimation's main display (iNIX SimFramebuffer and IOSurface stand-ins) equals the Mac's: LCD 1206x2622"
  fi
fi
if lane simlaunch simdevice && [ -n "${INIX_SIM_LAUNCH:-}" ]; then
  # 10.INIX-861: the device starts with dxrun task tokens on (no DXRUN_TASKTOKENS needed): mach_task_self() sent to another process of the
  # device arrives as a send right whose pid_for_task is the sender's pid (c/taskself861.c; the Mac record in docs/research/artifacts/inix-861)
  "$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -o "$S/taskself861" "$here/c/taskself861.c" \
    || fail "clang taskself861"
  T=$S/TaskSelf861.app; rm -rf "$T"; mkdir -p "$T"; cp "$S/taskself861" "$T/taskself861"
  sed -e 's#<string>ConsumerApp</string>#<string>taskself861</string>#' -e 's#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.taskself861#' "$here/app/Info.plist" > "$T/Info.plist"
  "$INIX_RCODESIGN" sign "$T" >"$S/taskself-sign.log" 2>&1 || { cat "$S/taskself-sign.log" >&2; fail "rcodesign sign TaskSelf861.app"; }
  rc=0; env -u DXRUN_TASKTOKENS -u SIMCTL_CHILD_DXRUN_TASKTOKENS sim-launch --until-exit --timeout 300 "$T" > "$S/taskself861.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] && grep -q '^taskself861 ok: ' "$S/taskself861.out" || { cat "$S/taskself861.out" >&2; fail "sim-launch taskself861: rc $rc, want 0 and 'taskself861 ok'"; }
  echo "ok sim-launch: a task port crosses to another process of the device ($(grep '^taskself861 ' "$S/taskself861.out"))"
  # 10.INIX-859: a new device's data has Library/Preferences/Logging/com.apple.diagnosticd.filter.plist with the Mac's 62 bytes, which the Mac's diagnosticd
  # writes at boot (lshost writes them here), and libtrace in an app turns debug messages off and leaves info on, as simctl launch gives on the Mac
  # (xctest-oracle runs 44193046982 and 44193957196, docs/research/artifacts/inix-859)
  "$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 -o "$S/logfilter859" "$here/c/logfilter859.c" \
    || fail "clang logfilter859"
  G=$S/LogFilter859.app; rm -rf "$G"; mkdir -p "$G"; cp "$S/logfilter859" "$G/logfilter859"
  sed -e 's#<string>ConsumerApp</string>#<string>logfilter859</string>#' -e 's#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.logfilter859#' "$here/app/Info.plist" > "$G/Info.plist"
  "$INIX_RCODESIGN" sign "$G" >"$S/logfilter-sign.log" 2>&1 || { cat "$S/logfilter-sign.log" >&2; fail "rcodesign sign LogFilter859.app"; }
  want='logfilter859 file 62706c6973743030d1010256676c6f62616c130000000900070000080b12000000000000010100000000000000030000000000000000000000000000001b debug 0 info 1'
  rc=0; sim-launch --until-exit --timeout 300 "$G" > "$S/logfilter859.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] && grep -qxF "$want" "$S/logfilter859.out" || { cat "$S/logfilter859.out" >&2; fail "sim-launch logfilter859: rc $rc, want 0 and the Mac's filter, debug 0, info 1"; }
  echo "ok sim-launch: the device has the Mac's logging filter (debug off, info on)"
  # 10.INIX-871: a localised app gets system strings in its language. ConsumerHost (step 1) packed as an app with en.lproj and fr.lproj of its own,
  # and as one with en.lproj only, `locale Redo Undo -AppleLanguages (fr)`: on the full runtime (fr.lproj in Foundation) the first gets "Rétablir"
  # with Foundation's preferred localisation "fr" and the second "Redo" with "en", as simctl launch gives on the Mac (xctest-oracle run 44189190724,
  # docs/research/artifacts/inix-871/mac-oracle.txt). The default runtime has no fr.lproj, so both get "Redo".
  fr=$([ -d "$SIMROOT/System/Library/Frameworks/Foundation.framework/fr.lproj" ] && echo present || echo absent)
  for v in lproj enonly; do
    L=$S/Locale871$v.app; rm -rf "$L"; mkdir -p "$L/en.lproj"; cp "$S/build/arm64-apple-ios-simulator/release/ConsumerHost" "$L/ConsumerHost"
    sed -e 's#<string>ConsumerApp</string>#<string>ConsumerHost</string>#' -e "s#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.locale871.$v#" "$here/app/Info.plist" > "$L/Info.plist"
    printf '"Greeting" = "en";\n' > "$L/en.lproj/Localizable.strings"
    [ $v = enonly ] || { mkdir -p "$L/fr.lproj"; printf '"Greeting" = "fr";\n' > "$L/fr.lproj/Localizable.strings"; }
    "$INIX_RCODESIGN" sign "$L" >"$S/locale871-sign.log" 2>&1 || { cat "$S/locale871-sign.log" >&2; fail "rcodesign sign Locale871$v.app"; }
    if [ $v = lproj ] && [ $fr = present ]; then want='"preferredLocalizations":["fr"],"value":["Rétablir"]'; else want='"preferredLocalizations":["en"],"value":["Redo"]'; fi
    rc=0; sim-launch --until-exit --timeout 600 "$L" locale Redo Undo -AppleLanguages '(fr)' > "$S/locale871-$v.out" 2>&1 || rc=$?
    [ $rc -eq 0 ] && grep -qF "$want" "$S/locale871-$v.out" || { cat "$S/locale871-$v.out" >&2; fail "sim-launch Locale871$v.app: rc $rc, want 0 and $want"; }
    echo "ok sim-launch: French system string in an app with $( [ $v = lproj ] && echo "en.lproj and fr.lproj" || echo "en.lproj only"): $want (runtime fr.lproj $fr)"
  done
  # 14.INIX-809 (UIKit text gap): the system button's title under a real UIScreen, no forcing. scripts/render/probes/btnprobe.m packed as an app and started
  # by sim-launch (backboardd serves the display, so UIScreen.mainScreen is 402x874 at scale 3 as on the Mac) draws its view tree on the CPU with no scale argument.
  # Its 12 lines equal the Mac's `simctl spawn` of the same program (xctest-oracle run 43577443166, docs/research/artifacts/inix-807/oracle-btn-43577443166.txt)
  # and its PNG is byte-equal to the Mac's (scripts/render/testdata/mac-43565053599-sim.png, imgcmp --exact).
  "$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -Wno-int-conversion -framework UIKit -framework Foundation \
    -framework CoreGraphics -framework QuartzCore -framework ImageIO -framework UniformTypeIdentifiers -o "$S/btnprobe809" "$here/../../scripts/render/probes/btnprobe.m" \
    || fail "clang btnprobe809"
  B=$S/BtnProbe809.app; rm -rf "$B" "$S/btnprobe809.png"; mkdir -p "$B"; cp "$S/btnprobe809" "$B/btnprobe809"
  sed -e 's#<string>ConsumerApp</string>#<string>btnprobe809</string>#' -e 's#uk\.co\.dynacom\.inix\.consumerapp#uk.co.dynacom.inix.btnprobe809#' "$here/app/Info.plist" > "$B/Info.plist"
  "$INIX_RCODESIGN" sign "$B" >"$S/btnprobe809-sign.log" 2>&1 || { cat "$S/btnprobe809-sign.log" >&2; fail "rcodesign sign BtnProbe809.app"; }
  rc=0; sim-launch --until-exit --timeout 600 "$B" "$S/btnprobe809.png" > "$S/btnprobe809.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] || { cat "$S/btnprobe809.out" >&2; fail "sim-launch btnprobe809: rc $rc, want 0"; }
  grep -a '^btnprobe: ' "$S/btnprobe809.out" > "$S/btnprobe809.lines"
  diff "$here/../../docs/research/artifacts/inix-809/mac-btnprobe-43577443166.txt" "$S/btnprobe809.lines" >&2 \
    || fail "btnprobe under a real UIScreen: its lines differ from the Mac's (scale 3 from the display, no forcing)"
  python3 -I "$here/../../scripts/darwinuser/imgcmp.py" --exact "$S/btnprobe809.png" "$here/../../scripts/render/testdata/mac-43565053599-sim.png" --diff "$S/btnprobe809-diff.png" \
    || fail "btnprobe under a real UIScreen: the PNG differs from the Mac's"
  echo "ok sim-launch: the system button under a real UIScreen (scale 3, no forcing) has the Mac's 12 layout lines and a byte-equal render"
fi
if lane xcbuild xctest && [ -n "${INIX_XCODEBUILD:-}" ]; then
  P=$here/ConsumerHostApp.xcodeproj; D=$S/xcodebuild
  rc=0; inix-xcodebuild -project "$P" -scheme ConsumerHostApp -configuration Debug -destination 'platform=iOS Simulator,name=iPhone 17' -derivedDataPath "$D" \
    CODE_SIGNING_ALLOWED=NO test > "$S/xcodebuild-test.out" 2>&1 || rc=$?
  cat "$S/xcodebuild-test.out"
  [ $rc -eq 0 ] && [ "$(grep -c "^Test Case '-\[ConsumerHostAppTests\.ConsumerHostAppTests test[A-Za-z]*\]' passed" "$S/xcodebuild-test.out")" -eq 3 ] \
    && grep -q '^\*\* TEST SUCCEEDED \*\*$' "$S/xcodebuild-test.out" || fail "inix-xcodebuild test: rc $rc, want 0 and 3 cases passed in the host app"
  echo "ok inix-xcodebuild test: 3 app-hosted XCTest cases passed inside ConsumerHostApp.app in the iOS simulator runtime"
  rc=0; TEST_RUNNER_CONSUMER_CI_FAIL=1 inix-xcodebuild -project "$P" -scheme ConsumerHostApp -configuration Debug -destination 'platform=iOS Simulator,name=iPhone 17' \
    -derivedDataPath "$D" CODE_SIGNING_ALLOWED=NO test > "$S/xcodebuild-test-fail.out" 2>&1 || rc=$?
  [ $rc -eq 65 ] && grep -q "Executed 3 tests, with 1 failure" "$S/xcodebuild-test-fail.out" && grep -q '^\*\* TEST FAILED \*\*$' "$S/xcodebuild-test-fail.out" \
    || { cat "$S/xcodebuild-test-fail.out" >&2; fail "inix-xcodebuild test with TEST_RUNNER_CONSUMER_CI_FAIL=1: rc $rc, want 65"; }
  echo "ok inix-xcodebuild test passes a failing test through (exit 65, as xcodebuild)"
fi
if lane xcbuild xcarchive && [ -n "${INIX_XCODEBUILD:-}" ]; then
  P=$here/ConsumerHostApp.xcodeproj; D=$S/xcodebuild
  A=$S/ConsumerHostApp.xcarchive
  rc=0; inix-xcodebuild -project "$P" -scheme ConsumerHostApp -configuration Release -destination generic/platform=iOS -archivePath "$A" -derivedDataPath "$D" \
    CODE_SIGNING_ALLOWED=NO archive > "$S/xcodebuild-archive.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] && grep -q '^\*\* ARCHIVE SUCCEEDED \*\*$' "$S/xcodebuild-archive.out" || { tail -n 40 "$S/xcodebuild-archive.out" >&2; fail "inix-xcodebuild archive: rc $rc"; }
  (cd "$A" && find . | LC_ALL=C sort) > "$S/xcarchive.txt"
  grep -v '^#' "$here/ConsumerHostApp.xcarchive.txt" | diff -u - "$S/xcarchive.txt" || fail "archive files differ from Xcode's (ConsumerHostApp.xcarchive.txt)"
  python3 -I - "$A/Info.plist" <<'PY' || fail "archive Info.plist"
import plistlib, sys
d = plistlib.load(open(sys.argv[1], "rb")); p = d["ApplicationProperties"]
want = {"ApplicationPath": "Applications/ConsumerHostApp.app", "Architectures": ["arm64"], "CFBundleIdentifier": "uk.co.dynacom.inix.consumerhostapp",
        "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "SigningIdentity": "", "Team": ""}
assert p == want, p
assert (d["ArchiveVersion"], d["Name"], d["SchemeName"]) == (2, "ConsumerHostApp", "ConsumerHostApp"), d
PY
  b=$A/Products/Applications/ConsumerHostApp.app/ConsumerHostApp
  got=$(bv "$b"); [ "$got" = "ios 16.0" ] || fail "archived app: LC_BUILD_VERSION '$got', want 'ios 16.0'"
  ! "$INIX_LLVM_BIN/llvm-objdump" --macho --private-headers "$b" | grep -q LC_CODE_SIGNATURE || fail "archived app has a code signature; Xcode leaves it unsigned"
  u1=$("$INIX_LLVM_BIN/llvm-dwarfdump" --uuid "$b" | cut -d' ' -f2); u2=$("$INIX_LLVM_BIN/llvm-dwarfdump" --uuid "$A/dSYMs/ConsumerHostApp.app.dSYM/Contents/Resources/DWARF/ConsumerHostApp" | cut -d' ' -f2)
  [ -n "$u1" ] && [ "$u1" = "$u2" ] || fail "archived app UUID '$u1' and dSYM UUID '$u2' differ"
  echo "ok inix-xcodebuild archive: Xcode's archive layout, arm64 ios 16.0, unsigned, dSYM UUID $u1"
  # 10.INIX-797: the product is $(PRODUCT_NAME).app, not the pbxproj file reference, for build and archive
  P=$here/ConsumerRenamedApp.xcodeproj; D=$S/xcodebuild-renamed; A=$S/ConsumerRenamed.xcarchive
  rc=0; inix-xcodebuild -project "$P" -scheme ConsumerRenamedApp -configuration Debug -destination 'generic/platform=iOS Simulator' -derivedDataPath "$D" \
    CODE_SIGNING_ALLOWED=NO build > "$S/xcodebuild-renamed-build.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] && grep -q '^\*\* BUILD SUCCEEDED \*\*$' "$S/xcodebuild-renamed-build.out" || { tail -n 40 "$S/xcodebuild-renamed-build.out" >&2; fail "inix-xcodebuild build, PRODUCT_NAME != target: rc $rc"; }
  app=$(find "$D" -type d -name ConsumerRenamed.app -path '*Debug-iphonesimulator*' | head -n 1)
  [ -n "$app" ] && [ -f "$app/ConsumerRenamed" ] && [ -z "$(find "$D" -type d -name ConsumerHostApp.app)" ] || fail "build: no ConsumerRenamed.app with executable ConsumerRenamed (or a ConsumerHostApp.app)"
  rc=0; inix-xcodebuild -project "$P" -scheme ConsumerRenamedApp -configuration Release -destination generic/platform=iOS -archivePath "$A" -derivedDataPath "$D-a" \
    CODE_SIGNING_ALLOWED=NO archive > "$S/xcodebuild-renamed-archive.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] && grep -q '^\*\* ARCHIVE SUCCEEDED \*\*$' "$S/xcodebuild-renamed-archive.out" || { tail -n 40 "$S/xcodebuild-renamed-archive.out" >&2; fail "inix-xcodebuild archive, PRODUCT_NAME != target: rc $rc"; }
  [ -f "$A/Products/Applications/ConsumerRenamed.app/ConsumerRenamed" ] && [ -d "$A/dSYMs/ConsumerRenamed.app.dSYM" ] || fail "archive: no Products/Applications/ConsumerRenamed.app/ConsumerRenamed or dSYMs/ConsumerRenamed.app.dSYM"
  python3 -I -c 'import plistlib, sys; d = plistlib.load(open(sys.argv[1], "rb")); e = plistlib.load(open(sys.argv[2], "rb"))
assert d["ApplicationProperties"]["ApplicationPath"] == "Applications/ConsumerRenamed.app" and e["CFBundleExecutable"] == "ConsumerRenamed", (d, e["CFBundleExecutable"])' \
    "$A/Info.plist" "$A/Products/Applications/ConsumerRenamed.app/Info.plist" || fail "archive Info.plist does not name ConsumerRenamed.app"
  echo "ok inix-xcodebuild names the product \$(PRODUCT_NAME).app (ConsumerRenamed.app, target ConsumerHostApp) in build and archive"
fi
if lane build darwinrun && [ -n "${INIX_LAUNCHCTL:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  "$INIX_CLANG" --target=arm64-apple-macos11 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$S/agent751" "$R/scripts/darwinuser/fixtures/agent751.c"
  [ "$(command -v launchctl)" = "$INIX_LAUNCHCTL" ] || fail "launchctl on PATH is '$(command -v launchctl)', not the stand-in $INIX_LAUNCHCTL"
  rm -rf "$S/launchd751"; rc=0
  AGENT=$S/agent751 DOMAINS=gui bash "$R/scripts/darwinuser/launchd751.sh" "$S/launchd751" > "$S/launchd751.txt" 2>&1 || rc=$?
  python3 -I "$R/scripts/darwinuser/launchd751_eq.py" "$R/docs/research/artifacts/inix-751/mac-oracle.txt" "$S/launchd751.txt" > "$S/launchd751.eq" 2>&1 \
    || { cat "$S/launchd751.eq" >&2; tail -n 60 "$S/launchd751.txt" >&2; fail "launchd user agent differs from the Mac (lane rc $rc)"; }
  echo "ok launchd user agent under dxrun equals the Mac: $(tail -n 1 "$S/launchd751.eq")"
fi
if lane simsvc simservices && [ -n "${INIX_LSHOST:-}" ] && [ -n "${SIMROOT:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/rbs738"; rc=0
  bash "$R/scripts/darwinuser/rbs738_linux.sh" "$S/rbs738" > "$S/rbs738.log" 2>&1 || rc=$?
  python3 -I "$R/scripts/darwinuser/rbs738_eq.py" "$R/docs/research/artifacts/inix-738/mac-oracle-43577666804.txt" "$S/rbs738/rbs738.txt" > "$S/rbs738.eq" 2>&1 \
    || { cat "$S/rbs738.eq" >&2; tail -n 60 "$S/rbs738.log" >&2; fail "runningboardd app launch differs from the Mac (lane rc $rc)"; }
  echo "ok runningboardd launches the app through launchd's job routines as on the Mac: $(tail -n 1 "$S/rbs738.eq")"
  rm -rf "$S/oss830"; rc=0
  bash "$R/scripts/darwinuser/osservice830_linux.sh" "$S/oss830" > "$S/oss830.log" 2>&1 || rc=$?
  A830=$R/docs/research/artifacts/inix-830
  python3 -I "$R/scripts/darwinuser/events838.py" --selftest || fail "events838 selftest failed"
  python3 -I "$R/scripts/darwinuser/osservice830_eq.py" "$A830/mac-oracle-43595112374.txt" "$A830/mac-oracle-43595689122.txt" "$S/oss830/oss830.txt" \
    > "$S/oss830.eq" 2>&1 || { cat "$S/oss830.eq" >&2; tail -n 60 "$S/oss830.log" >&2; fail "a launchd daemon's attrs differ from the Mac (lane rc $rc)"; }
  echo "ok a launchd daemon is osservice<label> with the Mac's attrs: $(tail -n 1 "$S/oss830.eq")"
fi
if lane springboard && [ -n "${INIX_SIMBRIDGE:-}" ] && [ -n "${INIX_SIM_FRAMEBUFFER:-}" ] && [ -n "${SIMROOT:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/sb865"; rc=0
  SB865_AX_PROBE=${SB865_AX_PROBE:-1} bash "$R/scripts/darwinuser/sb865_linux.sh" "$S/sb865" > "$S/sb865.log" 2>&1 || rc=$?
  # the lane's own timing and memory lines (10.INIX-887) and which boot ran, seeded or cold (13.INIX-905), shown on success and before the tail on failure
  # 10.INIX-908: also the cgroup's memory.stat and cpu.stat lines and the page cache evict, on pass and on failure
  # 14.INIX-923: also check 1e (translator describe-all) and simbridge accessibility lines so CI exposes the live reply
  sb865_stat() { grep -a '^sb865: sim-launch rc \|^sb865: phases \|^sb865: bridge to app \|^sb865: pid_suspend record: \|^sb865: ok sim-ui ui describe-all from the translator reply\|^sb865: INFO 14\.INIX-923 \|^simbridge: accessibility \|^sb865: ok the last frame equals\|^sb865_frames: \|^sb865: frames submitted \|^sb865: window \|^sb865: Mac window \|^sb865: DEVIATION \|^sb865: frametap \|^sb865-frametap: \|^springboard boot: \|^sb865: [a-z-]* \(memory\|cpu\)\.stat \|^sb865: page cache evict' "$S/sb865.log" | cut -c1-500 || true; }
  [ $rc -eq 0 ] || { sb865_stat >&2; grep -a '^sb865-gate: ' "$S/sb865.log" >&2 || true; tail -n 60 "$S/sb865.log" >&2; grep -a '^sb865-diag: ' "$S/sb865.log" >&2 || true; fail "sim-launch --springboard: ScreenProbe is not on screen as on the Mac (lane rc $rc)"; }
  echo "ok sim-launch --springboard opens the app through SpringBoard and its last frame equals the Mac's: $(grep -a '^imgcmp: ' "$S/sb865.log" | tail -n 1)"
  echo "ok sb865 run time and peak memory:"; sb865_stat | sed 's/^/  /'
fi
# 17. with INIX_SIMBRIDGE (14.INIX-920, render plan R4): `simctl.py io booted screenshot` of a device that `sim-launch --springboard --io-screenshots` runs: the Dynamic Island
#    is on, the screenshot writes SBSuppressDynamicIslandCompletely live through the bridge stand-in and cfprefsd, reads the next frame and clears the key; the frame equals
#    the Mac's screenshot (99% within 8/255), the frame before differs in the island's rows only, the island is back after. scripts/render/iosnap-lane.sh, lane iosnap
#    (a SpringBoard boot with the springboard lane's LaunchServices seed; its own job, so that the springboard lane gets no new step).
if lane iosnap && [ -n "${INIX_SIMBRIDGE:-}" ] && [ -n "${INIX_SIM_LAUNCH:-}" ] && [ -n "${SIMROOT:-}" ]; then
  # 14.INIX-920: `simctl io screenshot` with the live island preference write (render plan R4). Its own lane: the springboard lane gets no new step.
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/sb865"; rc=0   # the folder and device identifier of the springboard lane, so that its LaunchServices seed fits
  bash "$R/scripts/render/iosnap-lane.sh" "$S/sb865" > "$S/iosnap-lane.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] || { grep -a '^springboard boot: \|^iosnap: ' "$S/iosnap-lane.out" >&2; tail -n 60 "$S/iosnap-lane.out" >&2; fail "simctl io screenshot: not as the Mac's (island off for the frame, back after it; lane rc $rc)"; }
  grep -a '^springboard boot: \|^iosnap: ' "$S/iosnap-lane.out"
  echo "ok simctl io screenshot has no Dynamic Island as the Mac's, and the island is on before and back after the clear"
fi
# 14.INIX-812: sim-ui input into TouchProbe under SpringBoard, compared with the Mac (scripts/darwinuser/siminput_linux.sh). It uses the springboard lane's device folder, so that it restores the same seed.
if lane siminput && [ -n "${INIX_SIMBRIDGE:-}" ] && [ -n "${INIX_SIM_FRAMEBUFFER:-}" ] && [ -n "${SIMROOT:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/sb865"; rc=0
  SIMINPUT_GESTURES_PROBE=${SIMINPUT_GESTURES_PROBE:-1} bash "$R/scripts/darwinuser/siminput_linux.sh" "$S/sb865" > "$S/siminput.log" 2>&1 || rc=$?
  [ $rc -eq 0 ] || { tail -n 700 "$S/siminput.log" >&2; fail "sim-ui input: TouchProbe's touches and states differ from the Mac's (lane rc $rc)"; }
  echo "ok sim-ui input: backboardd's HID system gets every Indigo message:"; grep -a '^siminput: \(ok\|gesture\) ' "$S/siminput.log" | cut -c1-260 | sed 's/^/  /'
  grep -a '^siminput: ok [0-9]* s\|^springboard boot: ' "$S/siminput.log" | sed 's/^/  /'
fi
if lane simrun simprefs && [ -n "${INIX_LSHOST:-}" ] && [ -n "${SIMROOT:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/prefs862"; rc=0
  bash "$R/scripts/darwinuser/prefs862_linux.sh" "$S/prefs862" > "$S/prefs862.log" 2>&1 || rc=$?
  python3 -I "$R/scripts/darwinuser/prefs862_eq.py" "$R/docs/research/artifacts/inix-862/mac-oracle-44170298711.txt" "$S/prefs862/prefs862.txt" > "$S/prefs862.eq" 2>&1 \
    || { cat "$S/prefs862.eq" >&2; tail -n 60 "$S/prefs862.log" >&2; fail "live preference change differs from the Mac (lane rc $rc)"; }
  echo "ok a live preference change reaches another device process through cfprefsd as on the Mac: $(tail -n 1 "$S/prefs862.eq")"
fi
# 14.INIX-820 (W2 to W5) and 14.INIX-892 (10.INIX-752): `wsprobe display-all` (every phase of the Mac's default run: the displays and modes, the events and the virtual display) under dxrun with the WindowServer stand-in
# (wshost, the bootstrap server of the probe, as a client of lshost, which runs Apple's own lsd and coreservicesd from the Darwin root). The display and mode lines, the callbacks of the app-only and session
# mode changes and their reverts, the origin and rollback transactions, the session dictionary keys, the events phase (the LaunchServices check-in, then 30283), the Mach message ids and sizes and the
# out-of-line bytes equal the Mac capture (ws752_eq.py), and the virtual display (create, apply settings, release: com.apple.VirtualDisplay) is made and released as on the Mac. WS752_ARG=display-virtual still runs the lane without the events phase.
if lane darwinapps darwinservices && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/ws752"; rc=0
  bash "$R/scripts/darwinuser/ws752/ws752_linux.sh" "$S/ws752" > "$S/ws752.log" 2>&1 || rc=$?
  python3 -I "$R/scripts/darwinuser/ws752/ws752_eq.py" "$R/docs/research/artifacts/inix-752/mac-44984664586-wsprobe.txt" \
    "$R/docs/research/artifacts/inix-752/mac-44984664586-wsprobe-msglog.txt" "$S/ws752/ws752.txt" > "$S/ws752.eq" 2>&1 \
    || { cat "$S/ws752.eq" >&2; tail -n 40 "$S/ws752.log" >&2; fail "the WindowServer stand-in's answers differ from the Mac's (lane rc $rc)"; }
  echo "ok the WindowServer stand-in answers the display list, the mode changes, the events and the virtual display as on the Mac: $(tail -n 1 "$S/ws752.eq")"
  rm -rf "$S/ws752repeat"
  WS752_ARG=repeat-mode-changes bash "$R/scripts/darwinuser/ws752/ws752_linux.sh" "$S/ws752repeat" > "$S/ws752repeat.log" 2>&1 \
    || { tail -n 40 "$S/ws752repeat.log" >&2; fail "the WindowServer stand-in failed the repeated mode changes"; }
  echo "ok the WindowServer stand-in completed 260 mode changes in each run"
fi
# 10.INIX-899: `wsprobe virtual-join` (no display change before the virtual display, so it joins the online and active lists) under the same stand-in: the display record of two displays (the second block, its
# generation counters), the same display in the online list while it exists and gone after its release, the virtual-ops steps (an empty mode list, an origin change that moves nothing) and the HID dictionary
# equal the Mac captures of a Background session (run 45276799905) and, with the counters masked, of an Aqua session (run 45276270516).
if lane darwinapps darwinservices && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  A="$R/docs/research/artifacts/inix-752"
  rm -rf "$S/ws752join"; rc=0
  WS752_ARG=virtual-join bash "$R/scripts/darwinuser/ws752/ws752_linux.sh" "$S/ws752join" > "$S/ws752join.log" 2>&1 || rc=$?
  python3 -I "$R/scripts/darwinuser/ws752/ws752_eq.py" "$A/mac-45276799905-join-wsprobe.txt" "$A/mac-45276799905-join-msglog.txt" "$S/ws752join/ws752.txt" > "$S/ws752join.eq" 2>&1 \
    || { cat "$S/ws752join.eq" >&2; tail -n 40 "$S/ws752join.log" >&2; fail "the WindowServer stand-in's virtual display answers differ from the Mac's Background session (lane rc $rc)"; }
  python3 -I "$R/scripts/darwinuser/ws752/ws752_eq.py" --mask-gens "$A/mac-45276270516-join-aqua-wsprobe.txt" "$A/mac-45276270516-join-aqua-msglog.txt" "$S/ws752join/ws752.txt" > "$S/ws752join-aqua.eq" 2>&1 \
    || { cat "$S/ws752join-aqua.eq" >&2; fail "the WindowServer stand-in's virtual display answers differ from the Mac's Aqua session (lane rc $rc)"; }
  echo "ok the WindowServer stand-in lists a virtual display that joins the online list as the Mac does, in both session types: $(tail -n 1 "$S/ws752join.eq"), $(tail -n 1 "$S/ws752join-aqua.eq")"
fi
# 14.INIX-821 (windows slice of 10.INIX-752), Slice 2: a small AppKit app (winprobe.m) creates an NSWindow, orders it front, activates the app, and takes a CPU window snapshot under wshost.
if lane darwinapps darwinservices && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/ws821"
  bash "$R/scripts/darwinuser/ws752/ws821_linux.sh" "$S/ws821" > "$S/ws821.log" 2>&1 \
    || { tail -n 40 "$S/ws821.log" >&2; fail "AppKit window lifecycle, activation, or CPU snapshot failed under wshost (14.INIX-821 Slice 2)"; }
  echo "ok an AppKit app runs window lifecycle, activation, and CPU snapshot under wshost: $(grep -a -c "^winprobe: " "$S/ws821/run.log") winprobe lines"
  grep -a '^ws821: ok ' "$S/ws821.log" | sed 's/^ws821: //'
fi
# mo-734w4v: macOS UI tests: XCTest runs inside the desktop example app, posts mouse events through the WindowServer stand-in and checks the controls.
# Its control runs them again in an app whose Increase button does nothing: only the counter test may fail. The offline cell darwinuser-uitest734-selftest checks the
# verdict's rules on broken runs.
if lane darwinapps darwinservices && [ -n "${INIX_XCTEST:-}" ] && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/ui734"
  bash "$R/scripts/darwinuser/ws752/uitest734_linux.sh" "$S/ui734" > "$S/ui734.log" 2>&1 || { tail -n 60 "$S/ui734.log" >&2; fail "the macOS UI tests did not pass under wshost"; }
  sed -n 's/^uitest734: ok /ok macOS UI tests in the desktop example app: /p' "$S/ui734.log"
fi
# 14.INIX-814 (G3): a macOS app starts its bundled XPC services through launchd's look-up and routine 0x2c6 (lshost, under machbroker)
if lane darwinapps darwinservices && [ -n "${INIX_LSHOST_MACOS:-}" ] && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/xpcsvc814"
  bash "$R/scripts/darwinuser/xpcsvc814_linux.sh" "$S/xpcsvc814" > "$S/xpcsvc814.log" 2>&1 \
    || { tail -n 40 "$S/xpcsvc814.log" >&2; tail -n 30 "$S/xpcsvc814/run.txt" >&2; fail "a bundled XPC service did not answer under lshost"; }
  echo "ok bundled XPC services start through launchd's pid-domain look-up and answer: $(grep -c '^xpcsvc814: reply ok' "$S/xpcsvc814/run.txt") replies"
fi
# 14.INIX-814 (G9, G5a, G7): system-call answers that macOS WebKit's helpers depend on, under dxrun (scripts/darwinuser/sys814_linux.sh)
if lane darwinapps darwinservices && [ -n "${INIX_DARWIN_RUN:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/sys814"
  bash "$R/scripts/darwinuser/sys814_linux.sh" "$S/sys814" open-null qtn-apply tempdir madv-zero fsgetpath-root posix-sem vm-anywhere vm-read vm-remap rpc-limit ulock-shared coop-pool timebase boot-time token-path pair-names ${INIX_MACHBROKER:+broker} > "$S/sys814.log" 2>&1 \
    || { tail -n 40 "$S/sys814.log" >&2; fail "a system-call answer differs from xnu under dxrun"; }
  echo "ok dxrun answers as xnu: $(grep -c '^sys814: .* ok$' "$S/sys814.log") checks"
fi
# 10.INIX-927: macOS WebKit under dxrun, lshost and machbroker: wkprobe creates a WKWebView, loads a page and runs a script, as on the Mac (wk: finish, js iNIX 320).
# Bounded at 150 s; it takes about 60 s. It ran unwatched before and hung unseen: lshost served the com.apple.lsd. names by default (see wk927_linux.sh).
if lane darwinapps darwinwebkit && [ -n "${INIX_LSHOST_MACOS:-}" ] && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/wk927"
  bash "$R/scripts/darwinuser/wk927_linux.sh" "$S/wk927" > "$S/wk927.log" 2>&1 \
    || { tail -n 40 "$S/wk927.log" >&2; tail -n 30 "$S/wk927/run.err" >&2; fail "wkprobe does not reach the Mac's WebKit lines under dxrun"; }
  echo "ok macOS WebKit under dxrun prints the Mac's lines: $(grep -h '^wk: ' "$S/wk927/run.txt" "$S/wk927/run.err" | tr '\n' ';')"
fi
# 10.INIX-749, 10.INIX-951: a WKWebView loads a local HTML file under dxrun, reports didFinishNavigation and a script result (wk: finish, js iNIX page 42 320),
# and captures a 320x240 PNG snapshot (WK749_SNAP=require, verified by wk749_snap.py; compares against docs/research/artifacts/inix-render-plan/mac-wkpage-*.png when present). Bounded at 240 s.
if lane darwinapps darwinwebkit && [ -n "${INIX_LSHOST_MACOS:-}" ] && [ -n "${INIX_MACHBROKER:-}" ] && [ -n "${DXRUN:-}" ] && [ -n "${DXROOT:-}" ] && [ -n "${INIX_DARWIN_RUN:-}" ]; then
  R=$(cd "$here/../.." && pwd)
  python3 -I "$R/scripts/darwinuser/wk749_snap.py" --self-test || fail "wk749_snap.py self-test failed"
  python3 -I "$R/scripts/darwinuser/selftest_wk749.py" || fail "selftest_wk749.py failed"
  rm -rf "$S/wk749"
  WK749_SNAP=require bash "$R/scripts/darwinuser/wk749_linux.sh" "$S/wk749" > "$S/wk749.log" 2>&1 \
    || { tail -n 40 "$S/wk749.log" >&2; tail -n 30 "$S/wk749/run.err" >&2; fail "a WKWebView does not load a local page and capture its snapshot under dxrun (logs: $S/wk749.log, $S/wk749/run.err)"; }
  echo "ok macOS WKWebView loads a local page and captures a snapshot under dxrun: $(grep -h '^wk: ' "$S/wk749/run.txt" "$S/wk749/run.err" | tr '\n' ';')"
fi
# 15. with INIX_XCODEBUILD, INIX_SIM_LAUNCH and INIX_PROTOBUF_DIR (components: swift dxrun rust tauri xcodeproj; 10.INIX-754, 10.INIX-840): the consumer shape of a consumer's iOS app.
#    a. XcodeGen 2.46.0 (the setup's Linux build) generates examples/xcodegen-protobuf/generated/PingApp.xcodeproj; the project file, the scheme and the workspace
#       data have the SHA-256 of the Mac's XcodeGen output (Mac run 43615556212, scripts/darwinuser/oracle754.sh).
#    b. inix-xcodebuild builds the scheme PingApp for the iOS Simulator with a consumer's flags (oracle754.sh). SwiftProtobuf 1.28.2 and protoc 36.2 are the two inputs
#       of scripts/ci/protobuf-inputs.sh (the workflow pulls them, checks the commit and the SHA-256, and sets INIX_PROTOBUF_DIR): the checkout goes where
#       inix-xcodebuild looks for a pin (DERIVED/build-ios-simulator/pkgs/COMMIT/swift-protobuf), protoc is PROTOC_PATH. Nothing is fetched here: GIT_ALLOW_PROTOCOL=file makes a missed checkout fail the build.
#    c. sim-launch --device on the iPad Pro (12.9-inch) (4th generation) and on the iPhone 17 Pro (the default) starts that built app. PingApp prints UIKit's idiom,
#       model and system name as the Mac's iPad does (Mac run 43669985919, oracle754ipad.sh): 1, iPad, iPadOS 27.0. The iPhone's idiom 0 is in the Mac record of
#       14.INIX-807; its model and system name (iPhone, iOS 27.0) are not recorded on a Mac yet. Both devices also check the device type's SIMULATOR_MODEL_IDENTIFIER
#       and main screen size (Mac records of the device type list and of 14.INIX-807), and the 9 bytes of the protobuf message the app serialised.
#    d. (10.INIX-912) the drawn views: scripts/render/pingshot-lane.sh opens the built PingApp.app through SpringBoard (`sim-launch --springboard --screenshot`) and compares
#       the 1206x2622 PNG with the Mac's `simctl io screenshot` of the same app (docs/research/artifacts/inix-912/mac-pingapp-RUNID.png from scripts/darwinuser/oracle912.sh):
#       99% within 8/255, the status bar masked. No Mac reference yet: the gate is PENDING (the lane prints it, keeps the screenshot as evidence, and passes).
#       It runs only when scripts/ci/pingshot-select.sh sets INIX_PINGSHOT=run (release run, a Mac reference, or a changed input); INIX_PINGSHOT=skip skips it and INIX_SIMBRIDGE is then not needed.
if lane projgen && [ -z "${INIX_PROTOBUF_DIR:-}" ]; then echo "skip step 15: INIX_PROTOBUF_DIR is not set (the protobuf inputs of scripts/ci/protobuf-inputs.sh)"; fi
if { lane projgen projgenrun || lane pingshot; } && [ -n "${INIX_XCODEBUILD:-}" ] && [ -n "${INIX_SIM_LAUNCH:-}" ] && [ -n "${INIX_PROTOBUF_DIR:-}" ] && { [ "$LANE" != all ] || command -v xcodegen >/dev/null; }; then
  command -v xcodegen >/dev/null || fail "lane projgen: no xcodegen on PATH (the setup's xcodeproj component with tauri)"
  X=$S/xcodegen754; rm -rf "$X"; mkdir -p "$X"; cp -R "$here/../xcodegen-protobuf" "$X/fx"
  xcodegen generate --spec "$X/fx/generated/xcodegen.yml" --project "$X/fx/generated" > "$X/xcodegen.log" 2>&1 || { cat "$X/xcodegen.log" >&2; fail "xcodegen generate (examples/xcodegen-protobuf)"; }
  for f in "project.pbxproj 6023c7a7c65cf81807022829a8da5e633483aed9706b6a60f888c7d9d7b5f7eb PingApp.xcodeproj/project.pbxproj" \
           "contents.xcworkspacedata 7f3b00b5c3fdb45242d7b87e1e5c4e25d1fa8129a16c94295ecc4e8ea2235c5f PingApp.xcodeproj/project.xcworkspace/contents.xcworkspacedata" \
           "PingApp.xcscheme 7257d372c24fd12a9380a7ef5d79ee60c2134aeee758f0a2c3b80459262a1602 PingApp.xcodeproj/xcshareddata/xcschemes/PingApp.xcscheme"; do
    set -- $f
    got=$(sha256sum "$X/fx/generated/$3" | cut -d' ' -f1)
    [ "$got" = "$2" ] || { head -n 40 "$X/fx/generated/$3" >&2; fail "XcodeGen's $1: SHA-256 $got, the Mac's is $2"; }
  done
  echo "ok xcodegen generate: the project file, the scheme and the workspace data are byte-equal to the Mac's XcodeGen output"
  # b. the simulator build. The pin is the committed Package.resolved's revision; the checkout must be that commit (the recipe checked it too)
  PB=$INIX_PROTOBUF_DIR; DD=$X/dd
  rev=$(sed -n 's/.*"revision" : "\([0-9a-f]\{40\}\)".*/\1/p' "$X/fx/Package.resolved")
  [ "$rev" = ebc7251dd5b37f627c93698e4374084d98409633 ] || fail "examples/xcodegen-protobuf/Package.resolved pins '$rev', not SwiftProtobuf 1.28.2 (ebc7251d...)"
  [ "$(git -c core.hooksPath=/dev/null -C "$PB/swift-protobuf" rev-parse HEAD)" = "$rev" ] || fail "$PB/swift-protobuf is not at commit $rev"
  [ -z "$(git -c core.hooksPath=/dev/null -C "$PB/swift-protobuf" status --porcelain --ignored 2>&1)" ] || fail "$PB/swift-protobuf files differ from commit $rev"
  [ -x "$PB/protoc/bin/protoc" ] && [ "$("$PB/protoc/bin/protoc" --version)" = "libprotoc 36.2" ] || fail "$PB/protoc/bin/protoc is not libprotoc 36.2"
  mkdir -p "$DD/build-ios-simulator/pkgs/$rev" "$X/fx/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"
  cp -a "$PB/swift-protobuf" "$DD/build-ios-simulator/pkgs/$rev/swift-protobuf"
  cp "$X/fx/Package.resolved" "$X/fx/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"
  rc=0; GIT_ALLOW_PROTOCOL=file PROTOC_PATH=$PB/protoc/bin/protoc inix-xcodebuild -project "$X/fx/generated/PingApp.xcodeproj" -scheme PingApp -destination 'generic/platform=iOS Simulator' \
    -derivedDataPath "$DD" -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO build > "$X/xcodebuild.out" 2>&1 || rc=$?
  [ $rc -eq 0 ] && grep -q '^\*\* BUILD SUCCEEDED \*\*$' "$X/xcodebuild.out" || { tail -n 60 "$X/xcodebuild.out" >&2; fail "inix-xcodebuild build of examples/xcodegen-protobuf: rc $rc"; }
  app=$(find "$DD" -type d -name PingApp.app -path '*Debug-iphonesimulator*' | head -n 1)
  [ -n "$app" ] && [ -f "$app/PingApp" ] || fail "build: no PingApp.app with the executable PingApp under $DD"
  echo "ok inix-xcodebuild build: examples/xcodegen-protobuf (SwiftProtobuf 1.28.2 and its build plugin with protoc 36.2) for the iOS Simulator"
  # c. the idiom probes on the built app
  if [ "$LANE" != pingshot ]; then
    for d in "iPad Pro (12.9-inch) (4th generation)|idiom 1 model iPad localizedModel iPad systemName iPadOS systemVersion 27.0|env model iPad8,12 mainscreen 2048x2732|iPad" \
             "iPhone 17 Pro|idiom 0 model iPhone localizedModel iPhone systemName iOS systemVersion 27.0|env model iPhone18,1 mainscreen 1206x2622|iPhone"; do
      dev=${d%%|*}; r=${d#*|}; want1=${r%%|*}; r=${r#*|}; want2=${r%%|*}; tag=${r#*|}
      rc=0; sim-launch --device "$dev" --alive 5 --wait-for "PingApp: env model" "$app" > "$X/idiom-$tag.out" 2>&1 || rc=$?
      [ $rc -eq 0 ] && grep -qxF "PingApp: started 9 bytes" "$X/idiom-$tag.out" && grep -qxF "PingApp: $want1" "$X/idiom-$tag.out" && grep -qxF "PingApp: $want2" "$X/idiom-$tag.out" \
        || { cat "$X/idiom-$tag.out" >&2; fail "sim-launch --device '$dev' of the built PingApp.app: rc $rc, want 0, 'PingApp: started 9 bytes', 'PingApp: $want1' and 'PingApp: $want2'"; }
      echo "ok sim-launch --device $dev (built PingApp.app): $want1, $want2"
    done
  fi
  # d. the drawn views (10.INIX-912): the screenshot runs in its own CI job when pingshot-select.sh selects it.
  #    A local run of the lane `all` also needs INIX_SIMBRIDGE; the lane projgen stopped above when it is missing and the step is on. The step has its own time limit (PINGSHOT_LANE_TIMEOUT, 1200 s).
  if [ "$LANE" = projgenrun ]; then :
  elif ! pingshot_on; then echo "skip step 15d: INIX_PINGSHOT=skip (${INIX_PINGSHOT_REASON:-no reason given})"
  elif [ "$LANE" != projgen ] && [ -z "${INIX_SIMBRIDGE:-}" ]; then echo "skip step 15d: INIX_SIMBRIDGE is not set (the SpringBoard bridge of the consumer env.sh)"
  else
    echo "step 15d: the PingApp screen under SpringBoard (${INIX_PINGSHOT_REASON:-run asked})"
    rc=0; timeout "${PINGSHOT_LANE_TIMEOUT:-1200}" "$here/../../scripts/render/pingshot-lane.sh" "$app" "$X/pingshot" > "$X/pingshot-lane.out" 2>&1 || rc=$?
    [ $rc -eq 0 ] || { tail -n 40 "$X/pingshot-lane.out" >&2; fail "the PingApp screen under SpringBoard differs from the Mac's (lane rc $rc; 124 is the time limit)"; }
    grep -a '^pingshot: \|^imgcmp: \|^springboard boot: ' "$X/pingshot-lane.out"
    if grep -aq '^pingshot: PENDING' "$X/pingshot-lane.out"; then echo "pending the PingApp screen under SpringBoard: no Mac reference yet (10.INIX-912)"
    else echo "ok the PingApp screen under SpringBoard equals the Mac's screenshot (99% within 8/255)"; fi
  fi
fi
if lane simsvc simrender && [ -n "${SIMROOT:-}" ]; then
  # 14.INIX-806: the CPU render lane (render plan R0)
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/cpurender"
  "$R/scripts/render/cpurender-lane.sh" "$S/cpurender" > "$S/cpurender-lane.out" 2>&1 || { tail -n 30 "$S/cpurender-lane.out" >&2; fail "CPU render lane: a render differs from the Mac's"; }
  echo "ok render gate: AppKit's and UIKit's (scale 3) CPU renders under dxrun are byte-equal to the Mac's"
fi
if lane appshot snapshot && [ -n "${INIX_SIM_LAUNCH:-}" ] && [ -n "${SIMROOT:-}" ]; then
  # 14.INIX-921: the in-app window snapshot (render plan R4)
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/appshot"
  "$R/scripts/render/appshot-lane.sh" "$S/appshot" > "$S/appshot-lane.out" 2>&1 || { tail -n 40 "$S/appshot-lane.out" >&2; fail "in-app snapshot lane: sim-launch --screenshot differs from the Mac's screenshot"; }
  grep -a '^appshot: \|^imgcmp: ' "$S/appshot-lane.out"
  echo "ok sim-launch --screenshot of an app with no SpringBoard equals the Mac's screenshot"
fi
if lane appshot wkhost && [ -n "${INIX_SIM_LAUNCH:-}" ] && [ -n "${SIMROOT:-}" ]; then
  # 10.INIX-830: a UIWindow with a WKWebView in the iOS simulator writes its own snapshot PNG (iOS WKWebView host probe)
  R=$(cd "$here/../.." && pwd)
  rm -rf "$S/wkhost"; wkrc=0
  # Stream the lane output so that a hang still shows the probe's lines; the lane's own bound is WKHOST_TIMEOUT (default 300 s).
  WKHOST_TIMEOUT="${WKHOST_TIMEOUT:-300}" "$R/scripts/render/wkhost-lane.sh" "$S/wkhost" > "$S/wkhost-lane.out" 2>&1 || wkrc=$?
  cat "$S/wkhost-lane.out"
  [ "$wkrc" -eq 0 ] || fail "WKWebView lane: no rendered snapshot PNG in the iOS simulator"
fi
echo "consumer-ci: all checks passed$([ "$LANE" = all ] || echo " (lane $LANE)")"
