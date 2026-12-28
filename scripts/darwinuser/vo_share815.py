#!/usr/bin/env python3
"""14.INIX-815 (R9): VoiceOver UI test and system share sheet harness helpers.

Maps the iOS Simulator services, preferences, shallow XPC bundles, and app
extensions required for:
  (a) VoiceOver navigation tests (2.INIX-506): com.apple.VoiceOverTouch
      AXSVoiceOverNavigationStyle = 1 (Groups), AccessibilityUIServer, vot,
      cfprefsd, and notifyhost.
  (b) The iOS system share sheet (UIActivityViewController / ShareSheet
      remote view service / pluginkit / lsd extension discovery).

Usage:
  python3 -I scripts/darwinuser/vo_share815.py --self-test
  python3 -I scripts/darwinuser/vo_share815.py --inspect-simroot SIMROOT [--app APP.app]...
  python3 -I scripts/darwinuser/vo_share815.py --seed-voiceover DATA_DIR
  python3 -I scripts/darwinuser/vo_share815.py --check-voiceover LOG_FILE
  python3 -I scripts/darwinuser/vo_share815.py --check-sharesheet LOG_FILE
"""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import simlaunch
from xcuitest_run import passed_xctest_cases

# 2.INIX-506 / 14.INIX-815: VoiceOver Groups preference (int 1 = Groups, 0 = Flat).
VOICEOVER_DOMAIN = simlaunch.VOICEOVER_DOMAIN
VOICEOVER_KEY = "AXSVoiceOverNavigationStyle"
VOICEOVER_GROUPS_VALUE = 1

# LaunchDaemons and LaunchAngels relevant to VoiceOver on the iOS Simulator.
VOICEOVER_DAEMONS = (
    "com.apple.cfprefsd.xpc.daemon",
    "com.apple.backboardd",
    "com.apple.SpringBoard",
    *simlaunch.VOICEOVER_DAEMON_LABELS,
)
VOICEOVER_ANGELS = (
    "com.apple.AccessibilityUIServer",
)

# LaunchDaemons relevant to UIActivityViewController / ShareSheet extension discovery.
SHARESHEET_DAEMONS = (
    "com.apple.containermanagerd.system",
    "com.apple.containermanagerd",
    "com.apple.mobile.installd",
    "com.apple.runningboardd",
    "com.apple.installcoordinationd",
    "com.apple.lsd",
    *simlaunch.SHARESHEET_DAEMON_LABELS,
    "com.apple.backboardd",
    "com.apple.systemstatusd",
    "com.apple.SpringBoard",
)

# Framework roots inside a simulator RuntimeRoot that host ShareSheet / UIKit XPC services.
SHARESHEET_FRAMEWORK_DIRS = simlaunch.SHARESHEET_FRAMEWORK_DIRS


def voiceover_lshost_env():
    """Return the curated LSHOST_EXTENSIONS overlay for VoiceOver / TextToSpeech AUSP extensions."""
    env = {}
    simlaunch.merge_lshost_extensions(env, simlaunch.voiceover_extension_prefixes())
    return env


def sharesheet_lshost_env(simroot, app_bundles=()):
    """Return the curated LSHOST_XPC_PATHS and LSHOST_EXTENSIONS overlay for ShareSheet/SharingUIService and host app / .appex XPC services."""
    env = {}
    paths = simlaunch.sharesheet_xpc_paths(simroot, app_bundles)
    if paths:
        env["LSHOST_XPC_PATHS"] = ":".join(paths)
    simlaunch.merge_lshost_extensions(env, simlaunch.sharesheet_extension_prefixes(app_bundles))
    return env

# Extension point identifiers queried by UIActivityViewController via PlugInKit / lsd.
SHARE_EXTENSION_POINTS = frozenset((
    "com.apple.share-services",
    "com.apple.ui-services",
    "com.apple.services",
    "com.apple.fileprovider-ui",
))


def seed_voiceover_groups(data_dir):
    """Write com.apple.VoiceOverTouch.plist with AXSVoiceOverNavigationStyle = 1 (Groups)."""
    return simlaunch.write_voiceover_groups_prefs(data_dir)


def _load_plist(path):
    with open(path, "rb") as fh:
        return plistlib.load(fh)


def _scan_xpc_dir(xpc_dir, simroot=None):
    """Return metadata for shallow or deep .xpc bundles inside xpc_dir."""
    found = []
    if not os.path.isdir(xpc_dir):
        return found
    for entry in sorted(os.listdir(xpc_dir)):
        if not entry.endswith(".xpc"):
            continue
        bundle = os.path.join(xpc_dir, entry)
        if not os.path.isdir(bundle):
            continue
        deep_plist = os.path.join(bundle, "Contents", "Info.plist")
        shallow_plist = os.path.join(bundle, "Info.plist")
        if os.path.isfile(deep_plist):
            plist_path, layout = deep_plist, "deep"
        elif os.path.isfile(shallow_plist):
            plist_path, layout = shallow_plist, "shallow"
        else:
            continue
        try:
            info = _load_plist(plist_path)
        except Exception:
            continue
        bid = info.get("CFBundleIdentifier")
        exe_name = info.get("CFBundleExecutable")
        if not bid or not exe_name:
            continue
        exe_path = (
            os.path.join(bundle, "Contents", "MacOS", exe_name)
            if layout == "deep"
            else os.path.join(bundle, exe_name)
        )
        rel = "/" + os.path.relpath(bundle, simroot) if simroot and bundle.startswith(simroot) else bundle
        found.append({
            "bundleId": bid,
            "path": rel,
            "executable": exe_path,
            "executableExists": os.path.isfile(exe_path),
            "layout": layout,
            "xpcService": info.get("XPCService") or {},
        })
    return found


def _scan_plugins_dir(plugins_dir):
    """Return metadata for .appex extensions inside plugins_dir."""
    found = []
    if not os.path.isdir(plugins_dir):
        return found
    for entry in sorted(os.listdir(plugins_dir)):
        if not entry.endswith(".appex"):
            continue
        bundle = os.path.join(plugins_dir, entry)
        plist_path = os.path.join(bundle, "Info.plist")
        if not os.path.isfile(plist_path):
            continue
        try:
            info = _load_plist(plist_path)
        except Exception:
            continue
        ext = info.get("NSExtension") or {}
        point = ext.get("NSExtensionPointIdentifier")
        bid = info.get("CFBundleIdentifier")
        exe_name = info.get("CFBundleExecutable")
        if not bid or not point:
            continue
        found.append({
            "bundleId": bid,
            "extensionPoint": point,
            "isShareSheetPoint": point in SHARE_EXTENSION_POINTS,
            "executable": os.path.join(bundle, exe_name) if exe_name else None,
            "principalClass": ext.get("NSExtensionPrincipalClass"),
        })
    return found


def discover_simroot(simroot, app_bundles=()):
    """Inspect a simulator RuntimeRoot (and optional .app bundles) for 14.INIX-815 services.

    Evaluates FeatureFlags through simlaunch.FeatureFlags and simlaunch.load_job so
    disabled or feature-gated daemons and MachServices are excluded automatically.
    Returns a JSON-serialisable dictionary with discovered daemons, angels, XPC
    services, app extensions, and a safe jobSet overlay.
    """
    simroot = os.path.abspath(simroot)
    flags = simlaunch.FeatureFlags(simroot)
    ld_dir = os.path.join(simroot, "System", "Library", "LaunchDaemons")
    la_dir = os.path.join(simroot, "System", "Library", "LaunchAngels")

    def inspect_jobs(labels, base_dir):
        present, missing = {}, []
        for label in labels:
            p = os.path.join(base_dir, label + ".plist")
            if not os.path.isfile(p):
                missing.append(label)
                continue
            job = simlaunch.load_job(p, flags)
            if job.get("Disabled") is True:
                missing.append(label + " (disabled)")
                continue
            present[label] = {
                "plist": "/" + os.path.relpath(p, simroot),
                "machServices": sorted((job.get("MachServices") or {}).keys()),
                "serviceType": simlaunch.service_type(p),
            }
        return present, missing

    vo_daemons, vo_missing = inspect_jobs(VOICEOVER_DAEMONS, ld_dir)
    vo_angels, vo_angels_missing = inspect_jobs(VOICEOVER_ANGELS, la_dir)
    ss_daemons, ss_missing = inspect_jobs(SHARESHEET_DAEMONS, ld_dir)

    xpc_services = []
    for rel_fw in SHARESHEET_FRAMEWORK_DIRS:
        fw = os.path.join(simroot, rel_fw)
        xpc_services += _scan_xpc_dir(os.path.join(fw, "XPCServices"), simroot)
        xpc_services += _scan_xpc_dir(os.path.join(fw, "Versions", "A", "XPCServices"), simroot)

    extensions = []
    for rel_fw in SHARESHEET_FRAMEWORK_DIRS:
        extensions += _scan_plugins_dir(os.path.join(simroot, rel_fw, "PlugIns"))
    sharing_ui_service = None
    for rel_app in simlaunch.SHARESHEET_SYSTEM_APP_DIRS:
        app_dir = os.path.join(simroot, rel_app)
        if not os.path.isdir(app_dir):
            continue
        xpc_services += _scan_xpc_dir(os.path.join(app_dir, "XPCServices"), simroot)
        extensions += _scan_plugins_dir(os.path.join(app_dir, "PlugIns"))
        info_path = os.path.join(app_dir, "Info.plist")
        info = {}
        if os.path.isfile(info_path):
            try:
                info = _load_plist(info_path)
            except Exception:
                info = {}
        exe_name = info.get("CFBundleExecutable")
        exe_path = os.path.join(app_dir, exe_name) if exe_name else None
        if sharing_ui_service is None:
            sharing_ui_service = {
                "path": "/" + rel_app,
                "bundleId": info.get("CFBundleIdentifier"),
                "executableExists": bool(exe_path and os.path.isfile(exe_path)),
            }

    for app in app_bundles:
        app_abs = os.path.abspath(app)
        xpc_services += _scan_xpc_dir(os.path.join(app_abs, "XPCServices"))
        plugins_dir = os.path.join(app_abs, "PlugIns")
        extensions += _scan_plugins_dir(plugins_dir)
        if os.path.isdir(plugins_dir):
            for entry in sorted(os.listdir(plugins_dir)):
                if entry.endswith(".appex"):
                    xpc_services += _scan_xpc_dir(os.path.join(plugins_dir, entry, "XPCServices"))

    # Build a safe jobSet overlay containing only daemons and XPC services present in this RuntimeRoot.
    ordered_daemons = []
    for label in list(SHARESHEET_DAEMONS) + list(VOICEOVER_DAEMONS):
        if label in ss_daemons or label in vo_daemons:
            if label not in ordered_daemons:
                ordered_daemons.append(label)

    overlay_xpc = [
        "/System/Library/PrivateFrameworks/MobileInstallation.framework/XPCServices/com.apple.MobileInstallationHelperService.xpc"
    ]
    for svc in xpc_services:
        if svc["path"].startswith("/System/") and svc["path"] not in overlay_xpc:
            overlay_xpc.append(svc["path"])

    curated_xpc_paths = simlaunch.sharesheet_xpc_paths(simroot, app_bundles)
    ext_prefixes = simlaunch.sharesheet_extension_prefixes(app_bundles)
    vo_ext_prefixes = list(simlaunch.voiceover_extension_prefixes())
    lshost_env = {"LSHOST_SINK": "com.apple.diagnosticd", "LSHOST_ROUTINE_ERR": "0x388=0"}
    if curated_xpc_paths:
        lshost_env["LSHOST_XPC_PATHS"] = ":".join(curated_xpc_paths)
    simlaunch.merge_lshost_extensions(lshost_env, ext_prefixes)
    simlaunch.merge_lshost_extensions(lshost_env, vo_ext_prefixes)

    return {
        "voiceover": {
            "preference": {"domain": VOICEOVER_DOMAIN, "key": VOICEOVER_KEY, "value": VOICEOVER_GROUPS_VALUE},
            "daemons": vo_daemons,
            "missingDaemons": vo_missing,
            "angels": vo_angels,
            "missingAngels": vo_angels_missing,
            "extensionPrefixes": vo_ext_prefixes,
        },
        "sharesheet": {
            "daemons": ss_daemons,
            "missingDaemons": ss_missing,
            "sharingUIService": sharing_ui_service,
            "xpcServices": xpc_services,
            "xpcPaths": curated_xpc_paths,
            "extensionPrefixes": ext_prefixes,
            "extensions": extensions,
        },
        "jobSetOverlay": {
            "launchDaemons": ordered_daemons,
            "launchOnDemand": ["com.apple.GameController.gamecontrollerd"],
            "launchAfter": "com.apple.frontboard.systemappservices",
            "xpcServices": overlay_xpc,
            "lshostEnv": lshost_env,
        },
    }


# A live VoiceOver check represents a single navigation and audit in UIProbe.
_VO_OUT = re.compile(r"\bINIX506 (moveForward|currentSpeech|moveBackward|moveIn|moveOut):[ \t]+<XCUIVoiceOverOutput:[ \t]*([^>\n]+)>")

_SHARE_FLOW_METHODS = {
    "testShareOneFileToSample",
    "testShareTwoFilesToSample",
    "testZZShareFileThenUploadFromFilesToCore",
}


def check_voiceover_log(text):
    """Validate 2.INIX-506 VoiceOver test output. Returns (ok, errors)."""
    errors = []
    if "requires VoiceOver Navigation Style to be set to Groups" in text:
        errors.append("VoiceOver Navigation Style was not set to Groups (AXSVoiceOverNavigationStyle=1)")
    if re.search(r"\bINIX506 .*(?:\battempts?\b|\bfailed:)", text):
        errors.append("VoiceOver command failed or was retried")
    events = _VO_OUT.findall(text)
    if [name for name, _ in events] != ["moveForward", "currentSpeech", "moveBackward", "moveIn", "moveOut"]:
        errors.append("expected one complete VoiceOver navigation sequence")
    for name, utterance in events:
        if "Back button" not in utterance:
            errors.append(f"{name} did not read the app's Back button")
    if len(re.findall(r"\bINIX506 audit default ok\s*$", text, re.MULTILINE)) != 1:
        errors.append("expected one successful accessibility audit")
    return not errors, errors


def check_sharesheet_log(text):
    """Require a passing ShareSheet flow and check for service errors."""
    errors = []
    lines = text.splitlines()
    if any("pluginkit" in l.lower() and "error" in l.lower() for l in lines):
        errors.append("PlugInKit reported an error")
    if any("view service" in l.lower() and ("terminated" in l.lower() or "failed" in l.lower()) for l in lines):
        errors.append("remote view service failed or terminated")
    passed = any(
        case.rsplit(".", 1)[-1] == "ShareSheetUITests" and method in _SHARE_FLOW_METHODS
        for case, method in passed_xctest_cases(text)
    )
    if not passed:
        errors.append("missing passed ShareSheetUITests share-flow test")
    return not errors, errors


def _write_plist(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        plistlib.dump(obj, fh, fmt=plistlib.FMT_BINARY)


def _lshost_xsvc_c_test(base, simroot, app):
    """Compile and run lshost.c's xsvc_find and xsvc_plist_items against shallow iOS bundles."""
    cc = shutil.which("cc")
    if not cc:
        return
    src_path = os.path.join(HERE, "fixtures", "lshost.c")
    src = open(src_path, "r", encoding="utf-8").read()
    start = src.index("/* the executable of the bundle DIR/NAME.xpc:")
    end = src.index("static int xsvc_register(")
    chunk = src[start:end]

    # Add an app-local and an appex-local shallow XPC service to verify requester-bundle and curated LSHOST_XPC_PATHS discovery.
    app_xpc = os.path.join(app, "XPCServices", "uk.co.dynacom.app.helper.xpc")
    _write_plist(
        os.path.join(app_xpc, "Info.plist"),
        {"CFBundleIdentifier": "uk.co.dynacom.app.helper", "XPCService": {"ServiceType": "Application", "_MultipleInstances": True}},
    )
    app_xpc_exe = os.path.join(app_xpc, "uk.co.dynacom.app.helper")
    open(app_xpc_exe, "wb").write(b"\xcf\xfa\xed\xfe")
    os.chmod(app_xpc_exe, 0o755)
    appex_xpc = os.path.join(app, "PlugIns", "SampleShareExtension.appex", "XPCServices", "uk.co.dynacom.share.worker.xpc")
    _write_plist(
        os.path.join(appex_xpc, "Info.plist"),
        {"CFBundleIdentifier": "uk.co.dynacom.share.worker", "CFBundleExecutable": "uk.co.dynacom.share.worker", "XPCService": {"ServiceType": "Application"}},
    )
    appex_xpc_exe = os.path.join(appex_xpc, "uk.co.dynacom.share.worker")
    open(appex_xpc_exe, "wb").write(b"\xcf\xfa\xed\xfe")
    os.chmod(appex_xpc_exe, 0o755)
    app_exe = os.path.join(app, "SampleShareHost")
    open(app_exe, "wb").write(b"\xcf\xfa\xed\xfe")
    os.chmod(app_exe, 0o755)
    curated_paths = ":".join(simlaunch.sharesheet_xpc_paths(simroot, [app]))

    harness = """#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static const char *mock_pidpath = "";
static int proc_pidpath(int pid, void *buf, unsigned sz)
{
    (void)pid;
    size_t n = strlen(mock_pidpath);
    if (n >= sz) return 0;
    memcpy(buf, mock_pidpath, n + 1);
    return (int)n;
}
""" + chunk + """
int main(int argc, char **argv)
{
    assert(argc == 4);
    const char *simroot = argv[1];
    mock_pidpath = argv[2];
    const char *curated = argv[3];
    setenv("SIMULATOR_ROOT", simroot, 1);
    unsetenv("LSHOST_XPC_PATHS");

    char exe[2048], items[1024], xpcd[2048];
    /* 1. SIMULATOR_ROOT alone must NOT auto-scan simulator frameworks (prevents SpringBoard boot stalls and uncurated XPC spawns) */
    assert(xsvc_find("com.apple.ShareSheet.RemoteService", 100, exe, sizeof exe) == 0);
    assert(xsvc_find("uk.co.dynacom.share.worker", 100, exe, sizeof exe) == 0);

    /* 2. Curated LSHOST_XPC_PATHS from simlaunch.sharesheet_xpc_paths discovers both ShareSheet framework and .appex XPC services */
    setenv("LSHOST_XPC_PATHS", curated, 1);
    assert(xsvc_find("com.apple.ShareSheet.RemoteService", 100, exe, sizeof exe) == 1);
    assert(strstr(exe, "ShareSheet.framework/XPCServices/com.apple.ShareSheet.RemoteService.xpc/com.apple.ShareSheet.RemoteService") != NULL);
    assert(xsvc_plist_items(exe, items, sizeof items) >= 2);
    assert(strstr(items, "RunLoopType=s:NSRunLoop") != NULL);
    assert(strstr(items, "ServiceType=s:Application") != NULL);
    assert(xsvc_find("uk.co.dynacom.share.worker", 100, exe, sizeof exe) == 1);
    assert(strstr(exe, "SampleShareExtension.appex/XPCServices/uk.co.dynacom.share.worker.xpc/uk.co.dynacom.share.worker") != NULL);

    /* 3. Explicit LSHOST_XPC_PATHS also accepts a frameworks directory */
    snprintf(xpcd, sizeof xpcd, "%s/System/Library/PrivateFrameworks", simroot);
    setenv("LSHOST_XPC_PATHS", xpcd, 1);
    assert(xsvc_find("com.apple.ShareSheet.RemoteService", 100, exe, sizeof exe) == 1);
    assert(strstr(exe, "ShareSheet.framework/XPCServices/com.apple.ShareSheet.RemoteService.xpc/com.apple.ShareSheet.RemoteService") != NULL);

    /* 4. Shallow app-local XPC service inside App.app/XPCServices works without LSHOST_XPC_PATHS */
    unsetenv("LSHOST_XPC_PATHS");
    assert(xsvc_find("uk.co.dynacom.app.helper", 100, exe, sizeof exe) == 1);
    assert(strstr(exe, "SampleShareHost.app/XPCServices/uk.co.dynacom.app.helper.xpc/uk.co.dynacom.app.helper") != NULL);
    assert(xsvc_plist_items(exe, items, sizeof items) >= 2);
    assert(strstr(items, "_MultipleInstances=b:1") != NULL);

    /* 5. Missing service returns 0 */
    assert(xsvc_find("com.apple.DoesNotExist", 100, exe, sizeof exe) == 0);

    /* 6. Zero-capacity and truncated output buffers fail safely */
    assert(xsvc_plist_items(exe, items, 0) == 0);
    char tiny[8];
    setenv("LSHOST_XPC_PATHS", curated, 1);
    assert(xsvc_find("com.apple.ShareSheet.RemoteService", 100, tiny, sizeof tiny) == 0);
    return 0;
}
"""
    c_file = os.path.join(base, "lshost_xsvc_test.c")
    bin_file = os.path.join(base, "lshost_xsvc_test")
    open(c_file, "w", encoding="utf-8").write(harness)
    subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror", c_file, "-o", bin_file], check=True)
    subprocess.run([bin_file, simroot, app_exe, curated_paths], check=True)


def self_test():
    """Offline self-test for 14.INIX-815 (no simulator runtime or Mac required)."""
    base = tempfile.mkdtemp(prefix="vo-share815-selftest.")
    try:
        # 1. VoiceOver Groups preference seeding.
        data = os.path.join(base, "device-data")
        pref_path = seed_voiceover_groups(data)
        raw = open(pref_path, "rb").read()
        loaded = plistlib.loads(raw)
        assert raw.startswith(b"bplist00"), "VoiceOver preference must be binary plist"
        assert type(loaded.get(VOICEOVER_KEY)) is int and loaded[VOICEOVER_KEY] == 1, loaded

        # 2. Synthetic RuntimeRoot with FeatureFlags, LaunchDaemons, LaunchAngels, shallow XPCServices, and .appex.
        simroot = os.path.join(base, "RuntimeRoot")
        _write_plist(
            os.path.join(simroot, "System/Library/FeatureFlags/Domain/ShareSheet.plist"),
            {"RemoteViewService": {"DevelopmentPhase": "FeatureComplete"}},
        )
        for label, services in (
            ("com.apple.cfprefsd.xpc.daemon", {"com.apple.cfprefsd.daemon": True}),
            ("com.apple.backboardd", {"com.apple.backboard.display.services": True}),
            ("com.apple.SpringBoard", {"com.apple.frontboard.systemappservices": True}),
            ("com.apple.lsd", {"com.apple.lsd.mapdb": True}),
            ("com.apple.pluginkit.pkd", {"com.apple.pluginkit.pkd": True}),
            ("com.apple.sharingd", {"com.apple.sharing.sharesheet": True}),
            ("com.apple.VoiceOverTouch", {"com.apple.VoiceOverTouch": True}),
        ):
            _write_plist(
                os.path.join(simroot, "System/Library/LaunchDaemons", label + ".plist"),
                {"Label": label, "Program": "/usr/libexec/" + label, "MachServices": services},
            )
        _write_plist(
            os.path.join(simroot, "System/Library/LaunchAngels/com.apple.AccessibilityUIServer.plist"),
            {
                "Label": "com.apple.AccessibilityUIServer",
                "Program": "/System/Library/CoreServices/AccessibilityUIServer.app/AccessibilityUIServer",
                "ProcessType": "App",
                "MachServices": {"com.apple.AccessibilityUIServer": True},
            },
        )
        # Shallow iOS XPC service inside ShareSheet.framework.
        xpc_dir = os.path.join(
            simroot,
            "System/Library/PrivateFrameworks/ShareSheet.framework/XPCServices/com.apple.ShareSheet.RemoteService.xpc",
        )
        _write_plist(
            os.path.join(xpc_dir, "Info.plist"),
            {
                "CFBundleIdentifier": "com.apple.ShareSheet.RemoteService",
                "CFBundleExecutable": "com.apple.ShareSheet.RemoteService",
                "XPCService": {"ServiceType": "Application", "RunLoopType": "NSRunLoop"},
            },
        )
        exe_file = os.path.join(xpc_dir, "com.apple.ShareSheet.RemoteService")
        open(exe_file, "wb").write(b"\xcf\xfa\xed\xfe")
        os.chmod(exe_file, 0o755)

        # Synthetic host app with a share extension (.appex).
        app = os.path.join(base, "SampleShareHost.app")
        _write_plist(
            os.path.join(app, "PlugIns/SampleShareExtension.appex/Info.plist"),
            {
                "CFBundleIdentifier": "com.example.sample.share",
                "CFBundleExecutable": "SampleShareExtension",
                "NSExtension": {
                    "NSExtensionPointIdentifier": "com.apple.share-services",
                    "NSExtensionPrincipalClass": "ShareViewController",
                },
            },
        )

        report = discover_simroot(simroot, [app])
        assert "com.apple.VoiceOverTouch" in report["voiceover"]["daemons"], report
        assert "com.apple.pluginkit.pkd" in report["voiceover"]["daemons"], report
        assert "com.apple.speech." in report["voiceover"]["extensionPrefixes"], report
        assert "com.apple.texttospeech." in report["voiceover"]["extensionPrefixes"], report
        assert "com.apple.AccessibilityUIServer" in report["voiceover"]["angels"], report
        assert report["voiceover"]["angels"]["com.apple.AccessibilityUIServer"]["serviceType"] == 3
        assert "com.apple.pluginkit.pkd" in report["sharesheet"]["daemons"], report
        assert report["sharesheet"]["daemons"]["com.apple.sharingd"]["machServices"] == ["com.apple.sharing.sharesheet"]
        assert "com.apple.lsd" in report["sharesheet"]["daemons"], report
        assert len(report["sharesheet"]["xpcServices"]) == 1, report["sharesheet"]["xpcServices"]
        svc = report["sharesheet"]["xpcServices"][0]
        assert svc["bundleId"] == "com.apple.ShareSheet.RemoteService" and svc["layout"] == "shallow" and svc["executableExists"]
        assert svc["xpcService"].get("RunLoopType") == "NSRunLoop"
        assert len(report["sharesheet"]["extensions"]) == 1
        ext = report["sharesheet"]["extensions"][0]
        assert ext["bundleId"] == "com.example.sample.share" and ext["isShareSheetPoint"]
        assert "com.apple.pluginkit.pkd" in report["jobSetOverlay"]["launchDaemons"]
        assert "com.apple.VoiceOverTouch" in report["jobSetOverlay"]["launchDaemons"]
        assert any(p.endswith("com.apple.ShareSheet.RemoteService.xpc") for p in report["jobSetOverlay"]["xpcServices"])

        # 3. VoiceOver 2.INIX-506 output verifier (positive + negative + real fixture if present).
        good_vo = "\n".join([
            "INIX506 moveForward: <XCUIVoiceOverOutput: Back button>",
            "INIX506 currentSpeech: <XCUIVoiceOverOutput: Back button>",
            "INIX506 moveBackward: <XCUIVoiceOverOutput: Back button>",
            "INIX506 moveIn: <XCUIVoiceOverOutput: Back button>",
            "INIX506 moveOut: <XCUIVoiceOverOutput: Back button>",
            "INIX506 audit default ok",
        ])
        ok, errs = check_voiceover_log(good_vo)
        assert ok and not errs, (ok, errs)

        bad_vo = good_vo.replace(
            "INIX506 moveIn: <XCUIVoiceOverOutput: Back button>",
            "INIX506 moveIn failed: moveIn() requires VoiceOver Navigation Style to be set to Groups.",
        )
        ok, errs = check_voiceover_log(bad_vo)
        assert not ok and any("Groups" in e for e in errs), (ok, errs)
        for bad_line in (
            "INIX506 moveForward attempt 2 failed: <XCUIVoiceOverOutput: Back button>",
            "INIX506 moveForward: <XCUIVoiceOverOutput:   >",
            "INIX506 moveForward: <XCUIVoiceOverOutput: Home Screen>",
            "INIX506 moveForward attempt 1 failed: Code=3\nINIX506 moveForward: <XCUIVoiceOverOutput: Back button>",
        ):
            bad_vo = good_vo.replace("INIX506 moveForward: <XCUIVoiceOverOutput: Back button>", bad_line)
            assert not check_voiceover_log(bad_vo)[0], bad_vo

        final_log = os.path.join(HERE, "..", "..", "docs", "research", "artifacts", "inix-506-final.txt")
        if os.path.isfile(final_log):
            ok, errs = check_voiceover_log(open(final_log, errors="replace").read())
            # This historical measurement contains retries and must not satisfy the live check.
            assert not ok and any("retried" in e for e in errs), (final_log, errs)

        # 4. ShareSheet output verifier (positive + negative).
        for method in ("testShareOneFileToSample", "testShareTwoFilesToSample", "testZZShareFileThenUploadFromFilesToCore"):
            assert check_sharesheet_log(f"Test Case '-[ShareHostUITests.ShareSheetUITests {method}]' passed")[0], method
        share_pass = "Test Case '-[ShareSheetUITests testShareOneFileToSample]' passed"
        ok, errs = check_sharesheet_log(share_pass + "\nremote view service terminated unexpectedly")
        assert not ok and any("remote view service" in e for e in errs), (ok, errs)
        ok, errs = check_sharesheet_log("pluginkit error: connection invalidated")
        assert not ok and any("PlugInKit" in e for e in errs), (ok, errs)
        navigation_only = (
            "Test Case '-[ShareHostUITests.ShareSheetUITests testZZNavigationMenuOpensFiles]' passed\n"
            "Executed 1 test, with 0 failures (0 unexpected)"
        )
        for line in (
            "Test Suite 'ShareSheetUITests' passed",
            share_pass.replace("[ShareSheetUITests", "[FakeShareSheetUITests"),
            share_pass.replace("passed", "failed"),
            "SHARESHEET presented extensions=2",
            navigation_only,
            "SHARESHEET presented extensions=2\n" + navigation_only,
        ):
            assert not check_sharesheet_log(line)[0], line

        # 5. Compile and execute lshost.c shallow XPC bundle discovery and Info.plist parsing (incl. curated LSHOST_XPC_PATHS + .appex).
        _lshost_xsvc_c_test(base, simroot, app)

        # 6. Slice 2 integration: curated LSHOST_XPC_PATHS + LSHOST_EXTENSIONS + SharingUIService + .appex XPC discovery + xcuitest_run wiring.
        su_app = os.path.join(simroot, "Applications", "SharingUIService.app")
        _write_plist(
            os.path.join(su_app, "Info.plist"),
            {"CFBundleIdentifier": "com.apple.SharingUIService", "CFBundleExecutable": "SharingUIService"},
        )
        su_exe = os.path.join(su_app, "SharingUIService")
        open(su_exe, "wb").write(b"\xcf\xfa\xed\xfe")
        os.chmod(su_exe, 0o755)
        report2 = discover_simroot(simroot, [app])
        assert report2["sharesheet"]["sharingUIService"] == {
            "path": "/Applications/SharingUIService.app",
            "bundleId": "com.apple.SharingUIService",
            "executableExists": True,
        }, report2["sharesheet"]["sharingUIService"]
        assert any(s["bundleId"] == "uk.co.dynacom.share.worker" for s in report2["sharesheet"]["xpcServices"]), report2["sharesheet"]["xpcServices"]
        assert len(report2["sharesheet"]["xpcPaths"]) == 3, report2["sharesheet"]["xpcPaths"]
        assert "com.apple.SharingUIService" in report2["sharesheet"]["extensionPrefixes"]
        assert "com.example.sample.share" in report2["sharesheet"]["extensionPrefixes"]
        lsh_env = sharesheet_lshost_env(simroot, [app])
        assert "LSHOST_XPC_PATHS" in lsh_env and "SampleShareExtension.appex/XPCServices" in lsh_env["LSHOST_XPC_PATHS"], lsh_env
        assert "LSHOST_EXTENSIONS" in lsh_env and "com.example.sample.share" in lsh_env["LSHOST_EXTENSIONS"], lsh_env
        vo_env = voiceover_lshost_env()
        assert "com.apple.speech." in vo_env.get("LSHOST_EXTENSIONS", ""), vo_env
        assert "com.apple.ax." in vo_env.get("LSHOST_EXTENSIONS", ""), vo_env
        assert "com.apple.texttospeech." in vo_env.get("LSHOST_EXTENSIONS", ""), vo_env
        expected_overlay_ext = dict(lsh_env)
        simlaunch.merge_lshost_extensions(expected_overlay_ext, simlaunch.voiceover_extension_prefixes())
        assert report2["jobSetOverlay"]["lshostEnv"].get("LSHOST_XPC_PATHS") == lsh_env["LSHOST_XPC_PATHS"]
        assert report2["jobSetOverlay"]["lshostEnv"].get("LSHOST_EXTENSIONS") == expected_overlay_ext["LSHOST_EXTENSIONS"]

        import xcuitest_run
        cmd = xcuitest_run.build_simlaunch_cmd("sim-launch", "/w/Runner.app", app, 300, springboard=True, voiceover_groups=True, sharesheet=True)
        assert "--voiceover-groups" in cmd and "--sharesheet" in cmd and "--springboard" in cmd and "--install-app" in cmd, cmd
        ok, _ = xcuitest_run.verify_output(good_vo + "\nExecuted 1 test, with 0 failures (0 unexpected)\n", check_voiceover=True)
        assert ok
        ok, _ = xcuitest_run.verify_output(share_pass + "\nExecuted 1 test, with 0 failures (0 unexpected)\n", check_sharesheet=True)
        assert ok

        print("vo_share815 self-test: ok (prefs, discovery, shallow xpc, appex, 506 voiceover, sharesheet, lshost.c, xcuitest_run)")
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main(argv):
    if argv == ["--self-test"]:
        self_test()
        return 0
    if len(argv) >= 2 and argv[0] == "--seed-voiceover":
        p = seed_voiceover_groups(argv[1])
        print(p)
        return 0
    if len(argv) >= 2 and argv[0] == "--inspect-simroot":
        simroot = argv[1]
        apps = []
        i = 2
        while i < len(argv):
            if argv[i] == "--app" and i + 1 < len(argv):
                apps.append(argv[i + 1])
                i += 2
            else:
                sys.stderr.write("vo_share815: unknown argument %s\n" % argv[i])
                return 2
        print(json.dumps(discover_simroot(simroot, apps), indent=2, sort_keys=True))
        return 0
    if len(argv) == 2 and argv[0] == "--check-voiceover":
        ok, errs = check_voiceover_log(open(argv[1], errors="replace").read())
        for e in errs:
            sys.stderr.write("vo_share815: %s\n" % e)
        return 0 if ok else 1
    if len(argv) == 2 and argv[0] == "--check-sharesheet":
        ok, errs = check_sharesheet_log(open(argv[1], errors="replace").read())
        for e in errs:
            sys.stderr.write("vo_share815: %s\n" % e)
        return 0 if ok else 1
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
