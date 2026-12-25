#!/bin/bash
# 14.INIX-830: launchd's attrs (0x2c8) for a launchd daemon's process and RunningBoard's osservice<label>, the Linux side; the counterpart of
# scripts/darwinuser/osservice830.sh (the Mac: the probe bootstrapped as a daemon of the device asks about itself). Here sim-launch starts the
# runtime's backboardd and runningboardd under lshost and the probe as a launchd job (catalogue clientJobs: its plist with MachServices and
# RootedSimulatorPath, as on the Mac), once as is, once checking in its Mach service first, and once with 49 MachServices (as many and as
# long as SpringBoard's 39: 14.INIX-830, the reply buffer), and on Linux only with 301 (more than lshost's 64 KB reply: it must answer
# {error: 12} and go on, not crash); then a small app so sim-launch has one.
#   bash scripts/darwinuser/osservice830_linux.sh OUT_DIR      (the consumer entry's sim-launch environment: env.sh of the setup action)
#   OSS830_JOBS="mach checkin many events huge" (default): the probe daemons to run
# Writes OUT_DIR/oss830.txt between "===== OSS830 BEGIN =====" and "===== OSS830 END ====="; osservice830_eq.py compares it with the Mac's.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_RCODESIGN:?}" "${SIMROOT:?}"
W=$OUT/work; rm -rf "$W"; mkdir -p "$W"
cc() { "$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fobjc-arc -framework Foundation -fuse-ld=lld -O1 "$@"; }
cc -o "$W/osprobe" "$HERE/fixtures/osprobe.m" || exit 1
"$INIX_RCODESIGN" sign "$W/osprobe" > "$W/osprobe.sign.log" 2>&1 || { cat "$W/osprobe.sign.log"; exit 1; }
# 14.INIX-830: the probe with launchd's job-manager entitlement (as runningboardd has it), to start an on-demand job as runningboardd does
cat > "$W/ent.plist" <<'XEOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>com.apple.private.xpc.launchd.job-manager</key><string>com.apple.runningboard</string></dict></plist>
XEOF
cc -Wl,-sectcreate,__TEXT,__entitlements,"$W/ent.plist" -o "$W/osprobe-ent" "$HERE/fixtures/osprobe.m" || exit 1
cc -o "$W/ms830" "$HERE/fixtures/ms830.c" || exit 1
"$INIX_RCODESIGN" sign "$W/ms830" > "$W/ms830.sign.log" 2>&1 || { cat "$W/ms830.sign.log"; exit 1; }
"$INIX_RCODESIGN" sign --entitlements-xml-file "$W/ent.plist" "$W/osprobe-ent" > "$W/osprobe-ent.sign.log" 2>&1 || { cat "$W/osprobe-ent.sign.log"; exit 1; }
A=$W/RBSProbe.app; mkdir -p "$A"
cc -o "$A/RBSProbe" "$HERE/fixtures/rbsprobe.m" || exit 1
python3 -I - "$A/Info.plist" <<'EOF'
import plistlib, sys
plistlib.dump({"CFBundleExecutable": "RBSProbe", "CFBundleIdentifier": "uk.co.dynacom.inix.rbsprobe", "CFBundleName": "RBSProbe",
               "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
               "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "MinimumOSVersion": "17.0"}, open(sys.argv[1], "wb"))
EOF
"$INIX_RCODESIGN" sign "$A" > "$W/app.sign.log" 2>&1 || { cat "$W/app.sign.log"; exit 1; }
# the probe's job plists, as osservice830.sh bootstraps them on the Mac
python3 -I - "$W" "${OSS830_JOBS:-mach checkin many events huge}" <<'EOF'
import plistlib, sys
w = sys.argv[1]
for v in sys.argv[2].split():
    l = "dev.inix.osprobe830." + v
    # 14.INIX-838: events: two LaunchEvents streams (notifyd.matching with a handler, distnoted.matching without) and a run-time one (xpc.activity)
    args = [w + "/osprobe"] + (["-l", l] if v == "checkin" else []) + (["-e", "com.apple.notifyd.matching,com.apple.xpc.activity"] if v == "events" else []) + ["self=" + l, "label=" + l]
    pl = {"Label": l, "ProgramArguments": args, "RunAtLoad": True, "RootedSimulatorPath": True, "MachServices": dict([(l, True)] + [("%s.endpoint-with-a-name-as-long-as-springboards-%02d" % (l, i), True)
                                                   for i in range(1, {"many": 49, "huge": 301}.get(v, 1))])}
    if v == "events":
        pl["LaunchEvents"] = {"com.apple.notifyd.matching": {"dev.inix.osprobe830.n": {"Notification": "dev.inix.osprobe830.note"}},
                              "com.apple.distnoted.matching": {"dev.inix.osprobe830.d": {"Notification": "dev.inix.osprobe830.dnote"}}}
    plistlib.dump(pl, open("%s/%s.plist" % (w, l), "wb"))
EOF
# the look-ups after the probe daemons have exited, as osservice830.sh makes them from a plain process (launchd's 0x2cf by label)
python3 -I - "$W" "${OSS830_JOBS:-mach checkin many events huge}" <<'EOF'
import plistlib, sys
w = sys.argv[1]
plistlib.dump({"Label": "dev.inix.osprobe830.lookup", "RootedSimulatorPath": True,
               "ProgramArguments": [w + "/osprobe"] + ["label=dev.inix.osprobe830." + v for v in sys.argv[2].split()] + ["label=dev.inix.none830"]},
              open(w + "/lookup.plist", "wb"))
EOF
# 14.INIX-830: an on-demand job (loaded, not started: catalogue loadedJobs) and an entitled starter that looks it up (0x3ed) and starts it
# (0x3ee), as runningboardd starts InputUI (Mac oracle 43675922611); and a label that is not loaded
python3 -I - "$W" <<'EOF'
import plistlib, sys
w = sys.argv[1]
plistlib.dump({"Label": "dev.inix.osprobe830.ondemand", "RootedSimulatorPath": True, "RunAtLoad": False,
               "ProgramArguments": [w + "/osprobe", "-l", "dev.inix.osprobe830.ondemand"], "MachServices": {"dev.inix.osprobe830.ondemand": True}},
              open(w + "/ondemand.plist", "wb"))
plistlib.dump({"Label": "dev.inix.osprobe830.starter", "RootedSimulatorPath": True,
               "ProgramArguments": [w + "/osprobe-ent", "start=dev.inix.osprobe830.ondemand", "start=dev.inix.none830"]},
              open(w + "/starter.plist", "wb"))
# a loaded job whose MachServices name a client looks up and sends to before the job runs: lshost starts it (demand launch), its check-in gets
# the receive right and the message; then it ignores SIGTERM, so lshost must SIGKILL it when it ends
plistlib.dump({"Label": "dev.inix.ms830.svc", "RootedSimulatorPath": True, "ProgramArguments": [w + "/ms830", "serve", "dev.inix.ms830.svc"],
               "MachServices": {"dev.inix.ms830.svc": True}}, open(w + "/ms830svc.plist", "wb"))
plistlib.dump({"Label": "dev.inix.ms830.client", "RootedSimulatorPath": True, "ProgramArguments": [w + "/ms830", "client", "dev.inix.ms830.svc"]},
              open(w + "/ms830client.plist", "wb"))
EOF
python3 -I - "${INIX_SIM_CATALOGUE:-$HERE/coresim_catalogue.json}" "$W/catalogue.json" "$W" "${OSS830_JOBS:-mach checkin many events huge}" <<'EOF'
import json, sys
c = json.load(open(sys.argv[1])); d = c.setdefault("launchDaemons", [])
if "com.apple.runningboardd" not in d: d.append("com.apple.runningboardd")
c["clientJobs"] = ["%s/dev.inix.osprobe830.%s.plist" % (sys.argv[3], v) for v in sys.argv[4].split()] + ["%s/lookup.plist" % sys.argv[3],
                                                                                                  "%s/starter.plist" % sys.argv[3],
                                                                                                  "%s/ms830client.plist" % sys.argv[3]]
c["loadedJobs"] = ["%s/ondemand.plist" % sys.argv[3], "%s/ms830svc.plist" % sys.argv[3]]
json.dump(c, open(sys.argv[2], "w"))
EOF
export SIM_LAUNCH_HOME=$W/devices
rc=0
# 13.INIX-895: the service job is demand-launched when its client sends, after the app's start; under load the app's 5 s window can end before
# the service's lines. --wait-log holds the window back until its last line ("lingering": after check-in and receive) is in the launch log;
# a service that never prints it still fails the lane (--timeout)
INIX_SIM_CATALOGUE=$W/catalogue.json timeout 1200 python3 -I "$HERE/simlaunch.py" --timeout 900 --alive 5 --wait-log "ms830: serve lingering" "$A" 10 \
  > "$W/sim-launch.out" 2> "$W/sim-launch.err" || rc=$?
log=$(ls -t "$W"/devices/*/Logs/launch-uk.co.dynacom.inix.rbsprobe.log 2>/dev/null | head -n 1)
sleep 2
left=$(pgrep -f "$W/(ms830|osprobe)" | wc -l)  # 14.INIX-830: lshost ends what it spawned
{
  echo "===== OSS830 BEGIN ====="
  echo "== linux sim-launch rc $rc"
  echo "== osprobe"
  grep -E '^osp: ' "$W/sim-launch.out" "$log" 2>/dev/null | sed 's/^[^:]*:osp: /osp: /' | sed "s#$W#WORK#g"
  echo "== ms830"
  grep -hE '^ms830: ' "$W/sim-launch.out" "$log" 2>/dev/null | sed 's/pid [0-9]*/pid N/'
  echo "== left after sim-launch: $left"
  echo "== lshost"
  grep -E '^lshost: (job |event-stream check-in |unhandled routine |routine 0x400002c8|routine 0x400002cf|routine 0x400003e[de]|loaded job |demand launch |check-in "dev.inix.ms830|ending [0-9]+ spawned|pid [0-9]+ still up after SIGTERM|[0-9]+ loaded jobs|service pid |reply to 0x400002c8 does not fit|LSHOST_JOB )' "$log" 2>/dev/null | sed "s#$W#WORK#g; s#$SIMROOT#SIMROOT#g"
  grep -c 'Darwin process got signal' "$log" 2>/dev/null | sed 's/^/crashes /'
  echo "===== OSS830 END ====="
} > "$OUT/oss830.txt"
cat "$OUT/oss830.txt"
