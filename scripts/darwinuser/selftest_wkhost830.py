#!/usr/bin/env python3
"""10.INIX-830 offline selftest: the wkhost job set of coresim_catalogue.json holds the LaunchServices daemons, backboardd (no SpringBoard) and
WebKit XPCServices paths, starts the app after backboardd's display services, sinks diagnosticd only (never CoreTelephony, which hangs lsd), and
passes wkhost-dumpsym.py and simlaunch.jobset_xpc_paths checks."""
import json, os, shutil, struct, subprocess, sys, tempfile, zlib
from pathlib import Path


def check_png_failure(lane, tmp):
    """An invalid centre pixel must fail the lane after both diagnostic boots."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    blue_png = tmp / "blue.png"
    blue_png.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0\0\0\xff"))
        + chunk(b"IEND", b"")
    )
    launch = tmp / "sim-launch"
    launch.write_text(r"""#!/bin/sh
if [ "${SIMCTL_CHILD_WKHOST_PLAIN:-}" = 1 ]; then
    echo "wkhost: plain $1"
    exit 0
fi
cp "$WKHOST_TEST_PNG" "$SIMCTL_CHILD_WKHOST_PNG"
printf 'wkhost: %s\n' created start commit finish 'js iNIX page 42 320' 'snap 1x1' 'png written'
""")
    launch.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp), INIX_HOME=str(tmp), INIX_CLANG=shutil.which("true"),
               INIX_RCODESIGN=shutil.which("true"), INIX_SDK_IPHONESIMULATOR=str(tmp),
               INIX_SIM_LAUNCH=str(launch), WKHOST_TEST_PNG=str(blue_png), WKHOST_REQUIRE="1")
    result = subprocess.run(["bash", lane, str(tmp / "lane")], env=env, capture_output=True, text=True, timeout=15)
    expected = (
        "wkhost: png 1x1 centre 0 0 255",
        "wkhost-plain-untilexit  wkhost: plain --until-exit",
        "wkhost-plain-alive  wkhost: plain --alive",
    )
    if (result.returncode != 1 or any(line not in result.stdout for line in expected)
            or "wkhost: FAIL snapshot PNG is not red at the centre" not in result.stderr):
        return "invalid PNG did not fail after both diagnostic boots:\n" + result.stdout + result.stderr
    return None


here = os.path.dirname(os.path.abspath(__file__))
js = json.load(open(os.path.join(here, "coresim_catalogue.json")))["jobSets"]
w, ls = js["wkhost"], js["launchservices"]
bad = []
if not set(ls["launchDaemons"]) <= set(w["launchDaemons"]): bad.append("wkhost lacks a launchservices daemon")
if "com.apple.backboardd" not in w["launchDaemons"] or "com.apple.SpringBoard" in w["launchDaemons"]: bad.append("backboardd yes, SpringBoard no")
if w["launchAfter"] != "com.apple.backboard.display.services": bad.append("launchAfter")
sink = w["lshostEnv"]["LSHOST_SINK"].split(",")
if "com.apple.diagnosticd" not in sink: bad.append("sink lacks com.apple.diagnosticd")
if "com.apple.commcenter.coretelephony.xpc" in sink: bad.append("sink must not include CoreTelephony (hangs lsd)")
if w["lshostEnv"].get("LSHOST_EXTENSIONS") != "com.apple.WebKit.": bad.append("wkhost must gate LSHOST_EXTENSIONS to com.apple.WebKit.")
if "LSHOST_EXTENSIONS" in js["springboard"].get("lshostEnv", {}): bad.append("springboard must not enable LSHOST_EXTENSIONS")
if "wkhoststub" in js: bad.append("wkhoststub diagnostic must be removed")
if "/System/Library/Frameworks/WebKit.framework/XPCServices" not in w.get("xpcPaths", []):
    bad.append("wkhost xpcPaths lacks WebKit.framework/XPCServices")
sys.path.insert(0, here)
import simlaunch
tmp = tempfile.mkdtemp(prefix="wkhost830.")
try:
    wk_dir = os.path.join(tmp, "System", "Library", "Frameworks", "WebKit.framework", "XPCServices")
    os.makedirs(wk_dir)
    got = simlaunch.jobset_xpc_paths(tmp, w)
    if got != [wk_dir]: bad.append("jobset_xpc_paths=%r, want %r" % (got, [wk_dir]))
    no_rb = simlaunch.direct_app_job_words(tmp, "uk.co.dynacom.inix.wkhostprobe", "/app/WkHostProbe", "UIKitApplication:uk.co.dynacom.inix.wkhostprobe[1234][rb-legacy]", ["com.apple.backboardd"])
    if no_rb: bad.append("direct_app_job_words without runningboardd should be empty, got %r" % (no_rb,))
    with_rb = simlaunch.direct_app_job_words(tmp, "uk.co.dynacom.inix.wkhostprobe", "/app/WkHostProbe", "UIKitApplication:uk.co.dynacom.inix.wkhostprobe[1234][rb-legacy]", w["launchDaemons"])
    if (len(with_rb) != 2 or not with_rb[0].startswith("XPC_SERVICE_NAME=UIKitApplication:")
            or not with_rb[1].startswith("LSHOST_JOB=") or "|256|||4||" not in with_rb[1]
            or not with_rb[1].endswith("|uk.co.dynacom.inix.wkhostprobe")):
        bad.append("direct_app_job_words with runningboardd=%r" % (with_rb,))
    if not os.path.isfile(os.path.join(tmp, "app-uk.co.dynacom.inix.wkhostprobe.plist")):
        bad.append("direct_app_job_words did not write app plist")
    app_job = simlaunch.direct_app_job("UIKitApplication:uk.co.dynacom.inix.wkhostprobe[1234][rb-legacy]", "/app/WkHostProbe", "uk.co.dynacom.inix.wkhostprobe")
    if app_job.get("ServiceType") != 4 or app_job.get("CFBundleIdentifier") != "uk.co.dynacom.inix.wkhostprobe" or not app_job.get("_AdditionalProperties", {}).get("RunningBoard", {}).get("Managed"):
        bad.append("direct_app_job missing app ServiceType/CFBundleIdentifier/RunningBoard.Managed: %r" % (app_job,))
    png_failure = check_png_failure(os.path.join(here, "..", "render", "wkhost-lane.sh"), Path(tmp))
    if png_failure:
        bad.append(png_failure)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
r = subprocess.run([sys.executable, "-I", os.path.join(here, "..", "render", "wkhost-dumpsym.py"), "--selftest"], capture_output=True, text=True)
if r.returncode or "selftest: ok" not in r.stdout: bad.append("wkhost-dumpsym selftest: " + (r.stdout + r.stderr)[-200:])
probe_src = open(os.path.join(here, "fixtures", "wkhost-probe.m")).read()
if 'getenv("WKHOST_APP_TIMEOUT")' not in probe_src or ": 480;" not in probe_src or "webPid=" not in probe_src or "appState=" not in probe_src:
    bad.append("wkhost-probe.m must read WKHOST_APP_TIMEOUT (480 s default) and report appState/webPid on timeout")
if "width=device-width" not in probe_src:
    bad.append("wkhost-probe.m must set viewport width=device-width for 320px layout")
if "afterScreenUpdates = NO" not in probe_src or "self.window.hidden = YES" not in probe_src:
    bad.append("wkhost-probe.m must hide window with afterScreenUpdates=NO so WKWebView uses CPU takeSnapshot instead of GPU CARenderServerSnapshot")
simlaunch_src = open(os.path.join(here, "simlaunch.py")).read()
if 'env.setdefault("LSHOST_SUBMIT_INSERT", ":".join(surf))' not in simlaunch_src:
    bad.append("simlaunch.py must pass LSHOST_SUBMIT_INSERT for wkhost")
lane_src = open(os.path.join(here, "..", "render", "wkhost-lane.sh")).read()
for needle in ("WKHOST_LS_TIMEOUT:-600", "SIMCTL_CHILD_WKHOST_APP_TIMEOUT", "DXRUN_SHSEMA_SCALE", "INIX_SIM_EVIDENCE_DIR", "bundle search", "unhandled routine", "0x3f2"):
    if needle not in lane_src: bad.append("wkhost-lane.sh lacks " + needle)
lshost_src = open(os.path.join(here, "fixtures", "lshost.c")).read()
for needle in (
    "#define ROUTINE_SUBMIT_EXTENSION 0x400003ef",
    "#define ROUTINE_CREATE_INSTANCE  0x400003f2",
    "0x3ef submitExtension",
    "0x3f2 createInstance",
    "j->ext_inst",
    'wkey(w, "instance")',
    "j->ext ? 6 : 4",
    "XPCServiceEndpointPort",
    "rport_add(reg[r].port, MACH_MSG_TYPE_COPY_SEND)",
    "rport_add(mon, MACH_MSG_TYPE_MOVE_RECEIVE)",
    "xsvc_overlay_items",
    "ext_allowed",
):
    if needle not in lshost_src: bad.append("lshost.c lacks " + needle)
if bad: print("wkhost830 selftest: FAIL " + "; ".join(bad)); sys.exit(1)
print("wkhost830 selftest: ok")
