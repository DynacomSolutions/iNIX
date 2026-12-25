#!/bin/bash
# mo-734w4v: macOS UI tests on Linux. The desktop example app (examples/test-apps/macOS) runs under dxrun with the WindowServer stand-in (wshost). Xcode's
# libXCTestBundleInject loads the UI test bundle into the app, as for a hosted test on a Mac. The tests find each control by its accessibility identifier, post mouse
# events with CGEventPost, and check what the app shows. wshost finds the window under the pointer and hands the event to the app, and AppKit handles it as a click.
#   bash scripts/darwinuser/ws752/uitest734_linux.sh OUT_DIR      (the consumer entry's environment: env.sh of the setup action)
# Gate: uitest734_check.py. Each test of the source passed and none was skipped, each press and release reached the app's window, and the drawn window is a PNG.
# Control: the same tests in an app whose Increase button does nothing. The counter test must fail, and the others must pass.
# Not covered: XCUIApplication. It needs Apple's testmanagerd, which the Darwin root does not have.
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_SWIFT_BIN, INIX_SWIFT_SDKS_PATH, INIX_XCTEST, INIX_MACHBROKER, DXRUN and DXROOT (INIX_DARWIN_RUN, default scripts/darwinuser/run.sh).
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd); APP_SRC=$REPO/examples/test-apps/macOS
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_SWIFT_BIN:?}" "${INIX_SWIFT_SDKS_PATH:?}" "${INIX_XCTEST:?}" "${INIX_MACHBROKER:?}" "${DXRUN:?}" "${DXROOT:?}"
RUN=${INIX_DARWIN_RUN:-$HERE/../run.sh}
W=$OUT/work; rm -rf "$W" "$OUT/window.png"; mkdir -p "$W/src" "$W/control/src"
fail() { echo "uitest734: FAIL $*"; exit 1; }
# a Unix socket path is limited to 107 bytes: machbroker keeps its socket in $W
[ ${#W} -le 76 ] || fail "the out dir is too long for machbroker's socket (${#W} bytes of work dir, 76 at most)"
[ -d "$DXROOT/var" ] || fail "the root has no /var"
GUEST=$(dirname "$(dirname "$(dirname "$INIX_XCTEST")")")/Platforms/MacOSX.platform/Developer   # Xcode's macOS test runtime, as the app sees it
RUNTIME=$DXROOT$GUEST
[ -d "$RUNTIME/usr/lib/XCTest.swiftmodule" ] || fail "DXROOT has no macOS XCTest Swift overlay at $RUNTIME/usr/lib/XCTest.swiftmodule"

# 1. The app, its test bundle, the stand-ins and the test configuration tool. The compiles are independent, so they run at the same time.
cp "$APP_SRC"/App/*.swift "$APP_SRC"/Model/*.swift "$W/src/"
cp "$W"/src/*.swift "$W/control/src/"
sed -i 's/func increment() { count += 1 }/func increment() {}/' "$W/control/src/DesktopModel.swift"
! cmp -s "$W/src/DesktopModel.swift" "$W/control/src/DesktopModel.swift" || fail "the control app has a good Increase button"
TARGET=arm64-apple-macosx14.0
swift_c() {
  "$INIX_SWIFT_BIN/swiftc" -target "$TARGET" -sdk "$INIX_SDK_MACOSX" -resource-dir "$INIX_SWIFT_SDKS_PATH/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift" \
    -module-cache-path "$W/modules" -Xcc "-fmodules-cache-path=$W/clang-modules" -swift-version 6 -parse-as-library -wmo -c "$@"
}
cc() { "$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld "$@"; }
pids=()
swift_c -module-name DesktopTest "$W"/src/*.swift -o "$W/app.o" > "$W/app.log" 2>&1 & pids+=($!)
swift_c -module-name DesktopTest "$W"/control/src/*.swift -o "$W/control/app.o" > "$W/control.log" 2>&1 & pids+=($!)
swift_c -F "$RUNTIME/Library/Frameworks" -I "$RUNTIME/usr/lib" -module-name DesktopTestUITests "$APP_SRC"/UITests/*.swift -o "$W/tests.o" > "$W/tests.log" 2>&1 & pids+=($!)
cc -O1 -o "$W/lshost" "$HERE/../fixtures/lshost.c" > "$W/lshost.log" 2>&1 & pids+=($!)
cc -O1 -Wall -Wextra -Werror -Wno-deprecated-declarations -o "$W/wshost" "$HERE/wshost.c" > "$W/wshost.log" 2>&1 & pids+=($!)
cc -fobjc-arc -framework Foundation -o "$W/xcconfig" "$HERE/../fixtures/xcconfig.m" > "$W/xcconfig.log" 2>&1 & pids+=($!)
for p in "${pids[@]}"; do wait "$p" || { tail -n 40 "$W"/*.log; fail "a compile failed"; }; done

APP=$W/DesktopTest.app; TESTS=$APP/Contents/PlugIns/DesktopTestUITests.xctest
mkdir -p "$APP/Contents/MacOS" "$TESTS/Contents/MacOS"
link() { cc -mlinker-version=1000 -L"$INIX_SDK_MACOSX/usr/lib/swift" -Wl,-rpath,/usr/lib/swift -framework AppKit "$@"; }
link "$W/app.o" -framework SwiftUI -o "$APP/Contents/MacOS/DesktopTest" || fail "link of the app"
link "$W/control/app.o" -framework SwiftUI -o "$W/control/DesktopTest" || fail "link of the control app"
link -bundle "$W/tests.o" -F"$RUNTIME/Library/Frameworks" -L"$RUNTIME/usr/lib" -framework XCTest -lXCTestSwiftSupport -o "$TESTS/Contents/MacOS/DesktopTestUITests" || fail "link of the tests"
python3 -I - "$APP" "$TESTS" <<'PY' || fail "Info.plist"
import plistlib, sys
app, tests = sys.argv[1:]
common = {"CFBundleInfoDictionaryVersion": "6.0", "CFBundleSupportedPlatforms": ["MacOSX"], "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1"}
for path, name, kind, more in ((app, "DesktopTest", "APPL", {"NSPrincipalClass": "NSApplication", "LSMinimumSystemVersion": "14.0"}), (tests, "DesktopTestUITests", "BNDL", {})):
    with open(path + "/Contents/Info.plist", "wb") as f:
        plistlib.dump({**common, **more, "CFBundleExecutable": name, "CFBundleName": name, "CFBundlePackageType": kind, "CFBundleIdentifier": "solutions.dynacom.inix.test." + name}, f)
PY

# 2. The configuration that libXCTestBundleInject reads, then the app under both stand-ins
FRAMEWORKS=("DYLD_FRAMEWORK_PATH=$GUEST/Library/Frameworks:$GUEST/Library/PrivateFrameworks" "DYLD_LIBRARY_PATH=$GUEST/usr/lib")
env -u DXRUN_SESSION "${FRAMEWORKS[@]}" sh "$RUN" 120 "$W/xcconfig" make "$W/tests.xctestconfiguration" "$TESTS" DesktopTestUITests || fail "xcconfig"
eval "$(python3 -I "$HERE/lsjobs.py" "$DXROOT")" || exit 1
RF=$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000
LIMIT=${UITEST734_SECONDS:-240}
run_tests() { # run_tests LOG PICTURE: run the tests with a new home folder; the exit status of the app
  local d home rc=0
  home=$(mktemp -d "$W/home.XXXXXX") || exit 1
  for d in 0 T C; do rm -rf "${RF:?}/$d/com.apple.coreservicesd"; mkdir -p -m 0700 "$RF/$d/com.apple.coreservicesd" || exit 1; done
  DXRUN_SESSION= MACHBROKER=$INIX_MACHBROKER DXRUN_TASKTOKENS=1 DXRUN_LAUNCHD=$W/lshost,$W/wshost LSHOST_QUIET=1 HOME=$home TMPDIR=$W \
    timeout -k 5 $((LIMIT + 20)) sh "$HERE/../broker.sh" sh "$RUN" "$LIMIT" "$W/lshost" "${JARGV[@]}" -- "$W/wshost" \
    "${FRAMEWORKS[@]}" "DYLD_INSERT_LIBRARIES=$GUEST/usr/lib/libXCTestBundleInject.dylib" XCInjectBundleInto=unused "XCTestConfigurationFilePath=$W/tests.xctestconfiguration" \
    NSUnbufferedIO=YES INIX_DXRUN=1 "DESKTOP_TEST_SNAPSHOT=$2" "$APP/Contents/MacOS/DesktopTest" > "$1" 2>&1 || rc=$?
  grep -a -E "^Test Case .*(passed|failed|skipped) |: error: | Executed " "$1" | cut -c1-300
  return $rc
}
SOURCE=$APP_SRC/UITests/DesktopTestUITests.swift
rc=0; run_tests "$OUT/run.log" "$OUT/window.png" || rc=$?
python3 -I "$HERE/uitest734_check.py" "$rc" "$OUT/run.log" "$OUT/window.png" "$SOURCE" || exit 1
echo "uitest734: the control, with an Increase button that does nothing"
cp "$W/control/DesktopTest" "$APP/Contents/MacOS/DesktopTest" || exit 1
rc=0; run_tests "$OUT/control.log" "$W/control/window.png" || rc=$?
python3 -I "$HERE/uitest734_check.py" --control "$rc" "$OUT/control.log" "$SOURCE"
