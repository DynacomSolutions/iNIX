#!/usr/bin/env python3
"""10.466: iOS Simulator acceptance harness and offline self-test.

Covers the five acceptance pillars of ticket 10.466:
  (a) UIKit + SpringBoard launch & screenshots (sb865_linux.sh, pingshot-lane.sh, iosnap-lane.sh)
  (b) WKWebView under iOS Simulator (wkhost-lane.sh, jobSets.wkhost, simlaunch --webkit)
  (c) HID input (sim_ui.py, sim_input.py, siminput_linux.sh, siminput_gestures.sh)
  (d) System share sheet (UIActivityViewController, com.apple.SharingUIService, vo_share815.py, simlaunch --sharesheet)
  (e) Mobile Safari (com.apple.mobilesafari) launch/render & XCUITest (simlaunch --springboard, xcuitest_run.py)

Usage:
  python3 -I scripts/darwinuser/sim_accept466.py --self-test
  python3 -I scripts/darwinuser/sim_accept466.py --inspect-simroot SIMROOT [--app APP.app]...
  python3 -I scripts/darwinuser/sim_accept466.py --audit
  python3 -I scripts/darwinuser/sim_accept466.py --find-safari SIMROOT
  python3 -I scripts/darwinuser/sim_accept466.py --check-png PATH [--expect-size 1206x2622]
  python3 -I scripts/darwinuser/sim_accept466.py --check-share-log LOG [--sim-launch-out OUT]
  python3 -I scripts/darwinuser/sim_accept466.py --check-safari-log LOG [--sim-launch-out OUT]
"""
import argparse
import contextlib
import io
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import imgcmp
import simlaunch
import vo_share815
import xcuitest_run

MOBILE_SAFARI_CANDIDATES = (
    "Applications/MobileSafari.app",
    "System/Applications/MobileSafari.app",
    "System/Cryptexes/App/System/Applications/MobileSafari.app",
)

PILLAR_FILES = {
    "uikit_screenshots": (
        "scripts/darwinuser/coresim_catalogue.json",
        "scripts/darwinuser/imgcmp.py",
        "scripts/darwinuser/simlaunch.py",
    ),
    "wkwebview": (
        "scripts/darwinuser/coresim_catalogue.json",
        "scripts/darwinuser/simlaunch.py",
    ),
    "input": (
        "scripts/darwinuser/sim_ui.py",
        "scripts/darwinuser/sim_input.py",
    ),
    "sharesheet": (
        "scripts/darwinuser/vo_share815.py",
        "scripts/darwinuser/simlaunch.py",
        "scripts/darwinuser/xcuitest_run.py",
        "scripts/darwinuser/fixtures/shareprobe.m",
        "scripts/darwinuser/fixtures/shareprobe-Info.plist",
        "scripts/darwinuser/sim_accept466_linux.sh",
    ),
    "mobile_safari": (
        "scripts/darwinuser/simlaunch.py",
        "scripts/darwinuser/xcuitest_run.py",
        "scripts/darwinuser/simbridge/simbridge.m",
        "scripts/darwinuser/fixtures/lshost.c",
        "scripts/darwinuser/sim_accept466_linux.sh",
    ),
}


def _load_plist(path):
    with open(path, "rb") as fh:
        return plistlib.load(fh)


def _write_plist(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        plistlib.dump(obj, fh, fmt=plistlib.FMT_BINARY)


def find_mobile_safari(simroot):
    """Locate MobileSafari.app inside an iOS Simulator RuntimeRoot."""
    simroot = os.path.abspath(simroot)
    for rel in MOBILE_SAFARI_CANDIDATES:
        candidate = os.path.join(simroot, rel)
        if not os.path.isdir(candidate):
            continue
        info_path = os.path.join(candidate, "Info.plist")
        info = {}
        if os.path.isfile(info_path):
            try:
                info = _load_plist(info_path)
            except Exception:
                info = {}
        exe_name = info.get("CFBundleExecutable")
        real_bundle = os.path.realpath(candidate)
        exe_path = os.path.join(real_bundle, exe_name) if exe_name else None
        sys_bundle, bridge_install = simlaunch.bridge_app_location(candidate, simroot)
        return {
            "candidate": "/" + rel,
            "realPath": real_bundle,
            "bundleId": info.get("CFBundleIdentifier"),
            "executableExists": bool(exe_path and os.path.isfile(exe_path)),
            "opensInPlace": sys_bundle is not None and bridge_install == [],
        }
    return None


def inspect_simroot(simroot, app_bundles=()):
    """Inspect a simulator RuntimeRoot for 10.466 readiness across all five pillars."""
    simroot = os.path.abspath(simroot)
    vo_ss = vo_share815.discover_simroot(simroot, app_bundles)
    cat = json.load(open(os.path.join(HERE, "coresim_catalogue.json"), encoding="utf-8"))
    flags = simlaunch.FeatureFlags(simroot)
    ld_dir = os.path.join(simroot, "System", "Library", "LaunchDaemons")

    sb_daemons = cat["jobSets"]["springboard"]["launchDaemons"]
    sb_present, sb_missing = [], []
    for label in sb_daemons:
        p = os.path.join(ld_dir, label + ".plist")
        if os.path.isfile(p) and simlaunch.load_job(p, flags).get("Disabled") is not True:
            sb_present.append(label)
        else:
            sb_missing.append(label)

    safari = find_mobile_safari(simroot)
    safari_apps = [os.path.join(simroot, safari["candidate"].lstrip("/"))] if safari else []
    webkit_paths = simlaunch.webkit_xpc_paths(simroot, safari_apps, include_safari=bool(safari))
    safari_env = {}
    if webkit_paths:
        safari_env["LSHOST_XPC_PATHS"] = ":".join(webkit_paths)
    simlaunch.merge_lshost_extensions(safari_env, simlaunch.webkit_extension_prefixes(simlaunch.MOBILE_SAFARI_BUNDLE_ID))

    tmd_tmp = tempfile.mkdtemp(prefix="accept466-tmd.")
    try:
        tmd_jobs = simlaunch.testmanagerd_jobs(simroot, tmd_tmp)
        tmd_labels = [os.path.splitext(os.path.basename(p))[0] for p in tmd_jobs]
    finally:
        shutil.rmtree(tmd_tmp, ignore_errors=True)

    return {
        "uikit_screenshots": {
            "springboardDaemonsPresent": sb_present,
            "springboardDaemonsMissing": sb_missing,
            "ready": not sb_missing,
        },
        "wkwebview": {
            "webkitXpcPaths": simlaunch.webkit_xpc_paths(simroot),
            "extensionPrefixes": list(simlaunch.webkit_extension_prefixes()),
            "ready": bool(simlaunch.webkit_xpc_paths(simroot)),
        },
        "input": {
            "backboarddPresent": "com.apple.backboardd" in sb_present,
            "springboardPresent": "com.apple.SpringBoard" in sb_present,
            "ready": "com.apple.backboardd" in sb_present and "com.apple.SpringBoard" in sb_present,
        },
        "sharesheet": {
            "daemons": sorted(vo_ss["sharesheet"]["daemons"].keys()),
            "missingDaemons": vo_ss["sharesheet"]["missingDaemons"],
            "sharingUIService": vo_ss["sharesheet"]["sharingUIService"],
            "xpcPaths": vo_ss["sharesheet"]["xpcPaths"],
            "extensionPrefixes": vo_ss["sharesheet"]["extensionPrefixes"],
            "extensions": vo_ss["sharesheet"]["extensions"],
            "ready": (
                not vo_ss["sharesheet"]["missingDaemons"]
                and vo_ss["sharesheet"]["sharingUIService"] is not None
                and bool(vo_ss["sharesheet"]["xpcPaths"])
            ),
        },
        "mobile_safari": {
            "bundle": safari,
            "xpcPaths": webkit_paths,
            "lshostEnv": safari_env,
            "xcuitestDaemons": tmd_labels,
            "ready": (
                safari is not None
                and safari["bundleId"] == simlaunch.MOBILE_SAFARI_BUNDLE_ID
                and safari["executableExists"]
                and safari["opensInPlace"]
                and bool(webkit_paths)
            ),
        },
    }


def audit_repo():
    """Return a repository-level presence audit of the five 10.466 pillars."""
    cat = json.load(open(os.path.join(HERE, "coresim_catalogue.json"), encoding="utf-8"))
    report = {}
    for pillar, rel_paths in PILLAR_FILES.items():
        missing = [p for p in rel_paths if not os.path.isfile(os.path.join(REPO, p))]
        report[pillar] = {"files": list(rel_paths), "missing": missing, "ok": not missing}
    report["jobSets"] = sorted((cat.get("jobSets") or {}).keys())
    return report


def parse_size(spec):
    m = re.fullmatch(r"(\d+)x(\d+)", spec.strip())
    if not m:
        raise ValueError("invalid size %r (want WxH)" % (spec,))
    return int(m.group(1)), int(m.group(2))


def check_png(path, expect_size=(1206, 2622)):
    """Verify path is a valid non-blank PNG of expect_size. Returns (ok, message)."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False, "%s: missing or empty PNG" % path
    try:
        w, h, rgba = imgcmp.read_png(path)
    except Exception as exc:
        return False, "%s: unreadable PNG (%s)" % (path, exc)
    if (w, h) != tuple(expect_size):
        return False, "%s: size %dx%d, want %dx%d" % (path, w, h, expect_size[0], expect_size[1])
    pixels = memoryview(rgba).cast("I")
    if not pixels:
        return False, "%s: empty pixel buffer" % path
    first = pixels[0]
    non_uniform = any(px != first for px in pixels)
    if not non_uniform:
        return False, "%s: blank uniform %dx%d PNG (single pixel value 0x%08x)" % (path, w, h, first)
    # Sample across the image to report approximate distinct colour count cheaply.
    step = max(1, len(pixels) // 4096)
    distinct = len(set(pixels[::step]))
    return True, "%s: ok %dx%d non-blank PNG (%d+ distinct colours)" % (path, w, h, distinct)


_SHARE_EXT_REFUSED = re.compile(
    r"submitExtension\s+[^\n]*(?:SharingUIService|ShareSheet)[^\n]*refused",
    re.IGNORECASE,
)
_SAFARI_EXT_REFUSED = re.compile(
    r"submitExtension\s+[^\n]*(?:WebKit|mobilesafari)[^\n]*refused",
    re.IGNORECASE,
)
_INSTALLD_COPY_ERR = re.compile(
    r"(?:simbridge:[^\n]*install[^\n]*fail|Failed to copy[^\n]*MobileSafari|installd[^\n]*(?:copy error|install failed))",
    re.IGNORECASE,
)


def _read_required_log(path, label):
    """Read a required non-empty log file. Returns (text, error_message)."""
    if not os.path.isfile(path):
        return None, "%s does not exist: %s" % (label, path)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if not text.strip():
        return None, "%s is empty: %s" % (label, path)
    return text, None


def check_share_log(launch_log_text, sim_launch_out_text=""):
    """Validate ShareProbe (Check A) launch log and sim-launch output. Returns (ok, errors)."""
    if not (launch_log_text or "").strip():
        return False, ["launch log is empty"]
    combined = launch_log_text + "\n" + (sim_launch_out_text or "")
    errors = []
    if not re.search(r"^shareprobe: window key=1\b", combined, re.MULTILINE):
        errors.append("missing 'shareprobe: window key=1' in ShareProbe log")
    if not re.search(r"^shareprobe: presented UIActivityViewController=1\b", combined, re.MULTILINE):
        errors.append("missing 'shareprobe: presented UIActivityViewController=1' in ShareProbe log")
    m = re.search(r"^shareprobe: presentedViewController=(\S+)", combined, re.MULTILINE)
    if not m or m.group(1) == "nil":
        errors.append("missing non-nil 'shareprobe: presentedViewController=...' in ShareProbe log")
    refused = _SHARE_EXT_REFUSED.findall(combined)
    if refused:
        errors.append("lshost ext_allowed() refused ShareSheet extension: %s" % refused[0])
    return not errors, errors


def check_safari_log(launch_log_text, sim_launch_out_text=""):
    """Validate Mobile Safari (Check B) launch log and sim-launch output. Returns (ok, errors)."""
    if not (launch_log_text or "").strip():
        return False, ["launch log is empty"]
    combined = launch_log_text + "\n" + (sim_launch_out_text or "")
    errors = []
    if not re.search(r"^com\.apple\.mobilesafari:\s+\d+\s*$", combined, re.MULTILINE):
        errors.append("missing 'com.apple.mobilesafari: <pid>' launch line")
    copy_err = _INSTALLD_COPY_ERR.findall(combined)
    if copy_err:
        errors.append("MobileSafari hit installd copy/install error: %s" % copy_err[0])
    refused = _SAFARI_EXT_REFUSED.findall(combined)
    if refused:
        errors.append("lshost ext_allowed() refused WebKit/Safari extension: %s" % refused[0])
    return not errors, errors


def _lshost_ext_allowed_c_test(base, safari_ext, sharesheet_ext, combined_ext):
    """Compile and run lshost.c's ext_allowed() against generated LSHOST_EXTENSIONS values."""
    cc = shutil.which("cc")
    if not cc:
        return
    src_path = os.path.join(HERE, "fixtures", "lshost.c")
    src = open(src_path, "r", encoding="utf-8").read()
    start = src.index("static int ext_allowed(")
    end = src.index("static void unserved_drop(")
    chunk = src[start:end]

    harness = """#define _GNU_SOURCE
#include <assert.h>
#include <stdlib.h>
#include <string.h>

""" + chunk + """
int main(int argc, char **argv)
{
    assert(argc == 4);
    const char *safari_ext = argv[1];
    const char *ss_ext = argv[2];
    const char *both_ext = argv[3];

    /* 1. Unset LSHOST_EXTENSIONS denies all extensions (prevents PosterBoard fan-out) */
    unsetenv("LSHOST_EXTENSIONS");
    assert(ext_allowed("com.apple.WebKit.WebContent") == 0);
    assert(ext_allowed("com.apple.SharingUIService") == 0);
    assert(ext_allowed("com.apple.PosterBoard.PosterExtension") == 0);

    /* 2. Mobile Safari extensions allow WebKit + mobilesafari, deny PosterBoard */
    setenv("LSHOST_EXTENSIONS", safari_ext, 1);
    assert(ext_allowed("com.apple.WebKit.WebContent") == 1);
    assert(ext_allowed("com.apple.WebKit.Networking") == 1);
    assert(ext_allowed("com.apple.WebKit.GPU") == 1);
    assert(ext_allowed("com.apple.mobilesafari.WebExtension") == 1);
    assert(ext_allowed("com.apple.PosterBoard.PosterExtension") == 0);

    /* 3. ShareSheet extensions allow SharingUIService, ShareSheet, and appex bundle IDs, deny PosterBoard */
    setenv("LSHOST_EXTENSIONS", ss_ext, 1);
    assert(ext_allowed("com.apple.SharingUIService") == 1);
    assert(ext_allowed("com.apple.ShareSheet.RemoteService") == 1);
    assert(ext_allowed("com.example.sample.share") == 1);
    assert(ext_allowed("com.apple.PosterBoard.PosterExtension") == 0);

    /* 4. Combined Mobile Safari + ShareSheet allows both sets, still denies PosterBoard */
    setenv("LSHOST_EXTENSIONS", both_ext, 1);
    assert(ext_allowed("com.apple.WebKit.WebContent") == 1);
    assert(ext_allowed("com.apple.mobilesafari.WebExtension") == 1);
    assert(ext_allowed("com.apple.SharingUIService") == 1);
    assert(ext_allowed("com.example.sample.share") == 1);
    assert(ext_allowed("com.apple.PosterBoard.PosterExtension") == 0);
    return 0;
}
"""
    c_file = os.path.join(base, "lshost_ext_test.c")
    bin_file = os.path.join(base, "lshost_ext_test")
    open(c_file, "w", encoding="utf-8").write(harness)
    subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror", c_file, "-o", bin_file], check=True)
    subprocess.run([bin_file, safari_ext, sharesheet_ext, combined_ext], check=True)


def self_test():
    """Offline deterministic self-test for all five pillars of 10.466."""
    # 1. Repository pillar presence checks.
    audit = audit_repo()
    for pillar in PILLAR_FILES:
        assert audit[pillar]["ok"], (pillar, audit[pillar])
    assert {"springboard", "launchservices", "wkhost"}.issubset(set(audit["jobSets"])), audit["jobSets"]

    # 2. Synthetic iOS Simulator RuntimeRoot with MobileSafari (Cryptex symlink), SharingUIService, WebKit, and third-party .appex.
    base = tempfile.mkdtemp(prefix="sim-accept466-selftest.")
    try:
        simroot = os.path.join(base, "RuntimeRoot")
        ld_dir = os.path.join(simroot, "System", "Library", "LaunchDaemons")
        dld_dir = os.path.join(simroot, "Developer", "Library", "LaunchDaemons")
        os.makedirs(ld_dir)
        os.makedirs(dld_dir)

        cat = json.load(open(os.path.join(HERE, "coresim_catalogue.json"), encoding="utf-8"))
        daemons = list(cat["jobSets"]["springboard"]["launchDaemons"]) + [
            simlaunch.CFPREFSD,
            "com.apple.pluginkit.pkd",
            "com.apple.sharingd",
            "com.apple.dt.automationmode-writer",
        ]
        for label in sorted(set(daemons)):
            _write_plist(
                os.path.join(ld_dir, label + ".plist"),
                {"Label": label, "Program": "/usr/libexec/" + label, "ProcessType": "Adaptive", "MachServices": {label: True}},
            )
        _write_plist(
            os.path.join(dld_dir, "com.apple.testmanagerd.plist"),
            {
                "Label": "com.apple.testmanagerd",
                "Program": "/usr/libexec/testmanagerd",
                "ProcessType": "Interactive",
                "MachServices": {"com.apple.testmanagerd": True},
                "Sockets": {"com.apple.testmanagerd.unix-domain.socket": {"SockFamily": "Unix"}},
            },
        )

        # WebKit + SafariServices + ShareSheet XPCServices.
        for rel_xpc in (
            "System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework/XPCServices/com.apple.WebKit.WebContent.xpc",
            "System/Library/Frameworks/SafariServices.framework/XPCServices/com.apple.SafariServices.Helper.xpc",
            "System/Library/PrivateFrameworks/ShareSheet.framework/XPCServices/com.apple.ShareSheet.RemoteService.xpc",
        ):
            xdir = os.path.join(simroot, rel_xpc)
            bid = os.path.basename(rel_xpc)[:-len(".xpc")]
            _write_plist(
                os.path.join(xdir, "Info.plist"),
                {"CFBundleIdentifier": bid, "CFBundleExecutable": bid, "XPCService": {"ServiceType": "Application", "RunLoopType": "NSRunLoop"}},
            )
            exe = os.path.join(xdir, bid)
            open(exe, "wb").write(b"\xcf\xfa\xed\xfe")
            os.chmod(exe, 0o755)

        # MobileSafari.app living in Cryptexes and symlinked from Applications/MobileSafari.app.
        safari_real = os.path.join(simroot, "System", "Cryptexes", "App", "System", "Applications", "MobileSafari.app")
        _write_plist(
            os.path.join(safari_real, "Info.plist"),
            {"CFBundleIdentifier": simlaunch.MOBILE_SAFARI_BUNDLE_ID, "CFBundleExecutable": "MobileSafari"},
        )
        safari_exe = os.path.join(safari_real, "MobileSafari")
        open(safari_exe, "wb").write(b"\xcf\xfa\xed\xfe")
        os.chmod(safari_exe, 0o755)
        apps_dir = os.path.join(simroot, "Applications")
        os.makedirs(apps_dir, exist_ok=True)
        safari_link = os.path.join(apps_dir, "MobileSafari.app")
        os.symlink(safari_real, safari_link)

        # SharingUIService.app in Applications/SharingUIService.app with its own shallow XPC service.
        su_app = os.path.join(apps_dir, "SharingUIService.app")
        _write_plist(
            os.path.join(su_app, "Info.plist"),
            {"CFBundleIdentifier": "com.apple.SharingUIService", "CFBundleExecutable": "SharingUIService"},
        )
        su_exe = os.path.join(su_app, "SharingUIService")
        open(su_exe, "wb").write(b"\xcf\xfa\xed\xfe")
        os.chmod(su_exe, 0o755)
        su_xpc = os.path.join(su_app, "XPCServices", "com.apple.SharingUIService.Helper.xpc")
        _write_plist(
            os.path.join(su_xpc, "Info.plist"),
            {"CFBundleIdentifier": "com.apple.SharingUIService.Helper", "CFBundleExecutable": "com.apple.SharingUIService.Helper", "XPCService": {"ServiceType": "Application"}},
        )
        open(os.path.join(su_xpc, "com.apple.SharingUIService.Helper"), "wb").write(b"\xcf\xfa\xed\xfe")

        # Synthetic third-party host app with a share extension (.appex).
        host_app = os.path.join(base, "SampleShareHost.app")
        _write_plist(
            os.path.join(host_app, "Info.plist"),
            {"CFBundleIdentifier": "com.example.sample.host", "CFBundleExecutable": "SampleShareHost"},
        )
        _write_plist(
            os.path.join(host_app, "PlugIns", "SampleShareExtension.appex", "Info.plist"),
            {
                "CFBundleIdentifier": "com.example.sample.share",
                "CFBundleExecutable": "SampleShareExtension",
                "NSExtension": {
                    "NSExtensionPointIdentifier": "com.apple.share-services",
                    "NSExtensionPrincipalClass": "ShareViewController",
                },
            },
        )

        # 3. Inspect synthetic RuntimeRoot and verify all 5 pillars report ready.
        report = inspect_simroot(simroot, [host_app])
        for pillar in ("uikit_screenshots", "wkwebview", "input", "sharesheet", "mobile_safari"):
            assert report[pillar]["ready"], (pillar, report[pillar])

        assert report["mobile_safari"]["bundle"]["opensInPlace"] is True
        assert report["mobile_safari"]["bundle"]["realPath"] == os.path.realpath(safari_real)
        assert any(p.endswith("WebKit.framework/XPCServices") for p in report["mobile_safari"]["xpcPaths"])
        assert any(p.endswith("SafariServices.framework/XPCServices") for p in report["mobile_safari"]["xpcPaths"])
        assert "com.apple.testmanagerd" in report["mobile_safari"]["xcuitestDaemons"]
        assert "com.apple.dt.automationmode-writer" in report["mobile_safari"]["xcuitestDaemons"]

        assert report["sharesheet"]["sharingUIService"]["bundleId"] == "com.apple.SharingUIService"
        assert any(p.endswith("SharingUIService.app/XPCServices") for p in report["sharesheet"]["xpcPaths"])
        assert "com.apple.SharingUIService" in report["sharesheet"]["extensionPrefixes"]
        assert "com.example.sample.share" in report["sharesheet"]["extensionPrefixes"]

        # 4. Verify XCUITest command wiring for Mobile Safari & ShareSheet.
        safari_cmd = xcuitest_run.build_simlaunch_cmd("sim-launch", "/w/Runner.app", safari_link, 300, springboard=True)
        assert "--xcuitest" in safari_cmd and "--springboard" in safari_cmd and safari_link in safari_cmd, safari_cmd
        share_cmd = xcuitest_run.build_simlaunch_cmd("sim-launch", "/w/Runner.app", host_app, 300, springboard=True, sharesheet=True)
        assert "--sharesheet" in share_cmd and "--springboard" in share_cmd, share_cmd

        # 5. Compile and execute lshost.c ext_allowed() against generated LSHOST_EXTENSIONS strings.
        safari_ext = report["mobile_safari"]["lshostEnv"]["LSHOST_EXTENSIONS"]
        ss_env = vo_share815.sharesheet_lshost_env(simroot, [host_app])
        ss_ext = ss_env["LSHOST_EXTENSIONS"]
        combined_env = dict(report["mobile_safari"]["lshostEnv"])
        simlaunch.merge_lshost_extensions(combined_env, simlaunch.sharesheet_extension_prefixes([host_app]))
        _lshost_ext_allowed_c_test(base, safari_ext, ss_ext, combined_env["LSHOST_EXTENSIONS"])

        # 6. Offline PNG checker self-tests (valid non-blank, uniform blank, wrong size, corrupt).
        good_png = os.path.join(base, "good.png")
        blank_png = os.path.join(base, "blank.png")
        bad_png = os.path.join(base, "bad.png")
        imgcmp.write_png(good_png, 4, 4, b"\x10\x20\x30\xff" * 8 + b"\xf0\xe0\xd0\xff" * 8)
        imgcmp.write_png(blank_png, 4, 4, b"\x00\x00\x00\xff" * 16)
        open(bad_png, "wb").write(b"not a png")
        assert check_png(good_png, (4, 4))[0] is True, check_png(good_png, (4, 4))
        assert check_png(blank_png, (4, 4))[0] is False, check_png(blank_png, (4, 4))
        assert check_png(good_png, (1206, 2622))[0] is False, check_png(good_png, (1206, 2622))
        assert check_png(bad_png, (4, 4))[0] is False, check_png(bad_png, (4, 4))

        # 7. Offline ShareProbe and Mobile Safari log verifier self-tests.
        good_share = (
            "shareprobe: started\n"
            "shareprobe: window key=1 frame={{0, 0}, {402, 874}}\n"
            "shareprobe: presented UIActivityViewController=1\n"
            "shareprobe: presentedViewController=UIActivityViewController\n"
        )
        assert check_share_log(good_share)[0] is True, check_share_log(good_share)
        assert check_share_log("", good_share) == (False, ["launch log is empty"])
        assert check_share_log("   \n\t", good_share) == (False, ["launch log is empty"])
        assert check_share_log("shareprobe: window key=1\n")[0] is False
        assert check_share_log(good_share + "lshost: 0x3ef submitExtension com.apple.SharingUIService refused (not in LSHOST_EXTENSIONS)\n")[0] is False
        assert check_share_log(good_share.replace("UIActivityViewController\n", "nil\n"))[0] is False

        good_safari_out = "com.apple.mobilesafari: 4242\nalive after 20 s\nscreenshot /tmp/safari.png 1206x2622\nterminated\n"
        assert check_safari_log("MobileSafari started\n", good_safari_out)[0] is True
        assert check_safari_log("", good_safari_out) == (False, ["launch log is empty"])
        assert check_safari_log(" \n\t ", good_safari_out) == (False, ["launch log is empty"])
        assert check_safari_log("MobileSafari started\n", "")[0] is False
        assert check_safari_log("simbridge: install failed for MobileSafari\n", good_safari_out)[0] is False
        assert check_safari_log("lshost: 0x3ef submitExtension com.apple.WebKit.WebContent refused (not in LSHOST_EXTENSIONS)\n", good_safari_out)[0] is False

        # 8. CLI log gate checks via main(): missing/empty launch logs and --sim-launch-out must fail.
        def _run_cli(argv):
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = main(argv)
            return rc, out_buf.getvalue(), err_buf.getvalue()

        missing_log = os.path.join(base, "does-not-exist.log")
        empty_log = os.path.join(base, "empty.log")
        open(empty_log, "w", encoding="utf-8").write("   \n")
        good_share_file = os.path.join(base, "good-share.log")
        open(good_share_file, "w", encoding="utf-8").write(good_share)
        good_safari_file = os.path.join(base, "good-safari.log")
        open(good_safari_file, "w", encoding="utf-8").write("MobileSafari started\n")
        good_safari_out_file = os.path.join(base, "good-safari.out")
        open(good_safari_out_file, "w", encoding="utf-8").write(good_safari_out)

        rc, _, err = _run_cli(["--check-share-log", missing_log])
        assert rc == 1 and "does not exist" in err, (rc, err)
        rc, _, err = _run_cli(["--check-share-log", empty_log])
        assert rc == 1 and "is empty" in err, (rc, err)
        rc, _, err = _run_cli(["--check-share-log", good_share_file, "--sim-launch-out", missing_log])
        assert rc == 1 and "does not exist" in err, (rc, err)
        rc, _, err = _run_cli(["--check-share-log", good_share_file, "--sim-launch-out", empty_log])
        assert rc == 1 and "is empty" in err, (rc, err)
        rc, _, err = _run_cli(["--check-share-log", good_share_file])
        assert rc == 0 and err == "", (rc, err)

        rc, _, err = _run_cli(["--check-safari-log", missing_log, "--sim-launch-out", good_safari_out_file])
        assert rc == 1 and "does not exist" in err, (rc, err)
        rc, _, err = _run_cli(["--check-safari-log", empty_log, "--sim-launch-out", good_safari_out_file])
        assert rc == 1 and "is empty" in err, (rc, err)
        rc, _, err = _run_cli(["--check-safari-log", good_safari_file, "--sim-launch-out", missing_log])
        assert rc == 1 and "does not exist" in err, (rc, err)
        rc, _, err = _run_cli(["--check-safari-log", good_safari_file, "--sim-launch-out", empty_log])
        assert rc == 1 and "is empty" in err, (rc, err)
        rc, _, err = _run_cli(["--check-safari-log", good_safari_file, "--sim-launch-out", good_safari_out_file])
        assert rc == 0 and err == "", (rc, err)

        print("sim_accept466 self-test: ok (5 pillars, MobileSafari cryptex/webkit, SharingUIService/sharesheet, lshost ext_allowed, PNG & log gates)")
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true", help="run offline deterministic 10.466 acceptance self-test")
    ap.add_argument("--audit", action="store_true", help="print repository-level 5-pillar readiness audit as JSON")
    ap.add_argument("--inspect-simroot", metavar="SIMROOT", help="inspect a simulator RuntimeRoot for 10.466 readiness")
    ap.add_argument("--app", action="append", default=[], metavar="APP", help="optional .app bundle for --inspect-simroot")
    ap.add_argument("--find-safari", metavar="SIMROOT", help="print the path to MobileSafari.app inside SIMROOT")
    ap.add_argument("--check-png", metavar="PNG", help="verify PNG is valid, non-blank, and matches --expect-size")
    ap.add_argument("--expect-size", default="1206x2622", help="expected WxH size for --check-png (default 1206x2622)")
    ap.add_argument("--check-share-log", metavar="LOG", help="verify ShareProbe launch log for Check A")
    ap.add_argument("--check-safari-log", metavar="LOG", help="verify Mobile Safari launch log for Check B")
    ap.add_argument("--sim-launch-out", metavar="OUT", default=None, help="optional sim-launch stdout/stderr log for --check-*-log")
    args = ap.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if args.audit:
        print(json.dumps(audit_repo(), indent=2, sort_keys=True))
        return 0
    if args.inspect_simroot:
        print(json.dumps(inspect_simroot(args.inspect_simroot, args.app), indent=2, sort_keys=True))
        return 0
    if args.find_safari:
        safari = find_mobile_safari(args.find_safari)
        if not safari or not safari["executableExists"] or not safari["opensInPlace"]:
            sys.stderr.write("sim_accept466: MobileSafari.app not found or not launchable in place under %s\n" % args.find_safari)
            return 1
        print(os.path.join(os.path.abspath(args.find_safari), safari["candidate"].lstrip("/")))
        return 0
    if args.check_png:
        ok, msg = check_png(args.check_png, parse_size(args.expect_size))
        print("sim_accept466: " + msg)
        return 0 if ok else 1
    if args.check_share_log:
        log_text, err = _read_required_log(args.check_share_log, "share launch log")
        if err:
            sys.stderr.write("sim_accept466: FAIL %s\n" % err)
            return 1
        out_text = ""
        if args.sim_launch_out is not None:
            out_text, err = _read_required_log(args.sim_launch_out, "sim-launch output")
            if err:
                sys.stderr.write("sim_accept466: FAIL %s\n" % err)
                return 1
        ok, errors = check_share_log(log_text, out_text)
        if ok:
            print("sim_accept466: share log ok")
            return 0
        for e in errors:
            sys.stderr.write("sim_accept466: FAIL %s\n" % e)
        return 1
    if args.check_safari_log:
        log_text, err = _read_required_log(args.check_safari_log, "safari launch log")
        if err:
            sys.stderr.write("sim_accept466: FAIL %s\n" % err)
            return 1
        out_text = ""
        if args.sim_launch_out is not None:
            out_text, err = _read_required_log(args.sim_launch_out, "sim-launch output")
            if err:
                sys.stderr.write("sim_accept466: FAIL %s\n" % err)
                return 1
        ok, errors = check_safari_log(log_text, out_text)
        if ok:
            print("sim_accept466: safari log ok")
            return 0
        for e in errors:
            sys.stderr.write("sim_accept466: FAIL %s\n" % e)
        return 1
    ap.error("pass --self-test, --audit, --inspect-simroot, --find-safari, --check-png, --check-share-log, or --check-safari-log")


if __name__ == "__main__":
    sys.exit(main())
