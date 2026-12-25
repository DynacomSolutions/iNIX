#!/bin/bash
# 10.INIX-688: Mac oracle for the coreservicesd session check-in that blocks the Linux launch (docs/research/inix-688-dxrun-bootstrap-standin.md,
# section 7). It records observed behaviour only: the unified log of coreservicesd, CarbonCore, secinitd, lsd and diskarbitrationd while the
# Catalyst and macOS lab apps start and are terminated, launchd's view of those jobs, the volume as DiskArbitration describes it, and (when
# passwordless sudo exists) the file-system calls coreservicesd makes. Nothing is disassembled; only Apple's command-line tools are run.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle688.sh. Output is between "=== INIX-688" markers.
# 10.INIX-711 adds: MacLab re-signed ad hoc without its entitlements (codesign -f -s -), as the lifecycle reference run 41030117653 and the
# dxrun cell use it; containermanagerd's configuration files as the Mac has them (ContainerManagerCommon's Resources: sizes, first bytes,
# plutil); containermanagerd, secinitd and sandbox lines in the log; the Catalyst app's data container afterwards; fs_usage of
# containermanagerd and secinitd. Output between "=== INIX-711" markers.
cd "$(dirname "$0")/../.." || exit 1
R=$PWD W=$(mktemp -d /tmp/inix-688.XXXXXX)
bound() { local s=$1; shift; perl -e 'alarm shift; exec @ARGV' "$s" "$@"; }  # macOS has no timeout(1)
sec() { echo "=== INIX-688 $1"; }
PRED='process == "coreservicesd" OR process == "secinitd" OR process == "lsd" OR process == "diskarbitrationd" OR process == "launchservicesd" OR subsystem == "com.apple.CarbonCore" OR subsystem == "com.apple.coreservices" OR subsystem == "com.apple.secinit" OR subsystem == "com.apple.launchservices"'
PRED711='process == "containermanagerd" OR process == "secinitd" OR subsystem == "com.apple.containermanager" OR subsystem == "com.apple.secinit" OR sender == "Sandbox" OR sender == "libsystem_secinit.dylib" OR sender == "libsandbox.1.dylib"'
CMC=/System/Library/PrivateFrameworks/ContainerManagerCommon.framework/Versions/A/Resources

sec HOST; sw_vers; uname -a; id; echo "session: $(launchctl managername 2>&1)"
sec JOBS
for j in system/com.apple.coreservicesd system/com.apple.coreservices.launchservicesd system/com.apple.diskarbitrationd system/com.apple.bsd.dirhelper \
         "gui/$(id -u)/com.apple.secinitd" "user/$(id -u)/com.apple.secinitd" "gui/$(id -u)/com.apple.lsd" "user/$(id -u)/com.apple.lsd" \
         "gui/$(id -u)/com.apple.containermanagerd" "user/$(id -u)/com.apple.containermanagerd"; do
  echo "--- launchctl print $j"; bound 20 launchctl print "$j" 2>&1 | grep -E '^\s*(state|pid|program|path|type|domain|endpoints|"com\.apple)|= ' | head -40
done
echo "=== INIX-711 CONTAINERMANAGER CONFIG"
ls -la "$CMC" 2>&1
for f in "$CMC"/*.plist; do echo "--- $(basename "$f") $(stat -f %z "$f") bytes, first bytes $(head -c 8 "$f" | xxd -p)"; plutil -p "$f" 2>&1 | head -40; done
ls -la /System/Library/Sandbox/Profiles/frameworks.sb /System/Library/Sandbox/Profiles/application.sb 2>&1
ls -la "$HOME/Library/Containers/uk.co.dynacom.inix.ioslab" 2>&1 | head
sec VOLUME
bound 30 diskutil info / 2>&1 | head -60
bound 30 mount 2>&1 | head -20
ls -la /dev/fsevents 2>&1
ls -ld /var/folders/zz/zyxvpxvq6csfxvn_n0000000000000 /var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/* 2>&1 | head

run_app() { # run_app NAME ZIP: start the app's executable for 5 s, then SIGTERM, with the log streamed meanwhile
  local n=$1 z=$2 d=$W/$1
  mkdir -p "$d" && ditto -x -k "$R/$z" "$d" || { echo "unzip failed"; return; }
  local app; app=$(ls -d "$d"/*.app | head -1); local exe; exe="$app/Contents/MacOS/$(defaults read "$app/Contents/Info" CFBundleExecutable)"
  sec "LOG $n"
  if [ "$n" = maclab ]; then bound 60 codesign -f -s - "$app" 2>&1; bound 30 codesign -d --entitlements - "$app" 2>&1 | head -5; fi  # 10.INIX-711
  log stream --style compact --level debug --predicate "$PRED" > "$W/$n.log" 2>&1 & local lp=$!
  log stream --style compact --level debug --predicate "$PRED711" > "$W/$n.711.log" 2>&1 & local lp7=$!
  local fp= fp7=
  if sudo -n true 2>/dev/null; then
    sudo -n fs_usage -w -f filesys coreservicesd > "$W/$n.fs" 2>&1 & fp=$!
    sudo -n fs_usage -w -f filesys containermanagerd secinitd > "$W/$n.711.fs" 2>&1 & fp7=$!
  fi
  sleep 2
  chmod +x "$exe"; "$exe" > "$W/$n.out" 2>&1 & local ap=$!
  sleep 5
  if kill -0 $ap 2>/dev/null; then echo "alive after 5 s"; kill -TERM $ap; fi
  wait $ap; echo "exit $?"
  sleep 2; kill $lp $lp7 2>/dev/null; wait $lp $lp7 2>/dev/null
  [ -n "$fp" ] && { sudo -n kill $fp 2>/dev/null; wait $fp 2>/dev/null; }
  [ -n "$fp7" ] && { sudo -n kill $fp7 2>/dev/null; wait $fp7 2>/dev/null; }
  echo "--- app output"; head -40 "$W/$n.out"
  echo "--- log ($(wc -l < "$W/$n.log") lines; coreservicesd, CarbonCore, secinitd, lsd, diskarbitrationd, launchservicesd)"
  grep -v '^Filtering' "$W/$n.log" | head -400
  if [ -n "$fp" ]; then echo "--- fs_usage coreservicesd"; grep -v '^ *$' "$W/$n.fs" | head -300; else echo "--- fs_usage: no passwordless sudo"; fi
  echo "=== INIX-711 LOG $n ($(wc -l < "$W/$n.711.log") lines; containermanagerd, secinitd, Sandbox)"
  grep -v '^Filtering' "$W/$n.711.log" | head -400
  if [ -n "$fp7" ]; then echo "--- fs_usage containermanagerd secinitd"; grep -v '^ *$' "$W/$n.711.fs" | grep -v 'fs_usage' | head -400; fi
  if [ "$n" = catalyst ]; then
    local c="$HOME/Library/Containers/uk.co.dynacom.inix.ioslab"
    echo "--- data container"; ls -la "$c" "$c/Data" 2>&1 | head -40
    plutil -p "$c/.com.apple.containermanagerd.metadata.plist" 2>&1 | cut -c1-200 | head -60
    ls -la "$HOME/Library/ContainerManager" 2>&1 | head
  fi
}
run_app catalyst examples/runtime-artefacts/CatalystLab-maccatalyst-adhoc-min26.zip
run_app maclab examples/runtime-artefacts/MacLab-macos-universal.zip
sec "LOG SHOW coreservicesd last 10m"
bound 120 log show --last 10m --style compact --info --debug --predicate 'process == "coreservicesd" OR subsystem == "com.apple.CarbonCore"' 2>&1 | tail -300
sec END
rm -rf "$W"
exit 0
