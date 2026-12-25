#!/bin/bash
# 10.INIX-694 Mac oracle (iOS simulator): the setattrlist call of MobileInstallationHelperService's staging (-[MIFileManager
# _bulkSetPropertiesForPath:...removeACL:]), replayed by fixtures/setattr694.c with the words, options and buffer seen under dxrun (run h2p):
# common 0x470000 (GRPID, ACCESSMASK, FLAGS, EXTENDED_SECURITY), FSOPT_NOFOLLOW, 64 bytes: group (the caller's own gid: 1000 under dxrun,
# here `id -g` of each caller), mode 0755, flags 0, then a kauth_filesec with KAUTH_FILESEC_NOACL (remove the ACL).
# On a directory in the device's data container: a plain one, and one with an ACL entry and the hidden flag. Callers: the probe spawned in
# the simulator (as the helper), the host build as the runner user, and the host build as root (sudo -n).
# Workflow xctest-oracle.yml, runner xcode27, script scripts/darwinuser/oracle694f.sh. Output between "=== INIX-694f" markers.
to() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }
step() { local n=$1 s=$2; shift 2; echo "--- $n"; to "$s" "$@" 2>&1; echo "--- $n exit $?"; }
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/oracle694f; rm -rf "$W"; mkdir -p "$W"
echo "=== INIX-694f begin"
sw_vers -productVersion; xcodebuild -version | head -1; id
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
step build-sim 120 xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -o "$W/setattr694-sim" "$HERE/fixtures/setattr694.c"
step build-host 120 xcrun -sdk macosx clang -o "$W/setattr694-host" "$HERE/fixtures/setattr694.c"
codesign -f -s - "$W/setattr694-sim" "$W/setattr694-host" >/dev/null 2>&1
U=$(xcrun simctl create inix-694f "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create inix-694f com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1' EXIT
step boot 600 xcrun simctl bootstatus "$U" -b
D=~/Library/Developer/CoreSimulator/Devices/$U/data/Library/Caches/inix-694f; mkdir -p "$D"
le32() { printf '%02x %02x %02x %02x' $(($1 & 255)) $(($1 >> 8 & 255)) $(($1 >> 16 & 255)) $(($1 >> 24 & 255)); }
buf() { echo "$(le32 $1) ed 01 00 00 00 00 00 00 08 00 00 00 2c 00 00 00 6d c1 2c 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 ff ff ff ff 00 00 00 00"; }
mk() { rm -rf "$1"; mkdir -p "$1/Info"; chmod 700 "$1"; if [ "$2" = acl ]; then chmod +a "everyone deny delete" "$1"; chflags hidden "$1"; fi; }
for kind in plain acl; do
  mk "$D/sim-$kind.app" $kind;  step "sim-$kind" 60 xcrun simctl spawn "$U" "$W/setattr694-sim" "$D/sim-$kind.app" 470000 1 "$(buf $(id -g))"
  mk "$D/host-$kind.app" $kind; step "host-$kind" 60 "$W/setattr694-host" "$D/host-$kind.app" 470000 1 "$(buf $(id -g))"
  mk "$D/root-$kind.app" $kind; step "root-$kind" 60 sudo -n "$W/setattr694-host" "$D/root-$kind.app" 470000 1 "$(buf 0)"
  # the helper's exact bytes (group 1000, a gid the runner user is not in)
  mk "$D/g1000-$kind.app" $kind; step "host-g1000-$kind" 60 "$W/setattr694-host" "$D/g1000-$kind.app" 470000 1 "$(buf 1000)"
done
echo "=== INIX-694f end"
exit 0
