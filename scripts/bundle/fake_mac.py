#!/usr/bin/env python3
"""Stand-ins for the Apple tools that scripts/ci/macos27_verify.sh and mac_oracle.py call, for the offline test test_mac_oracle.py (mo-hoxru0).

  fake_mac.py TOOL ARGUMENT...      INIX_FAKE is the folder with scenario.json (what goes wrong), the files the tools hand out, and `calls`, the log

They take the command lines that macOS takes, refuse other ones, and print what a Mac printed. ditto, pkgbuild, productbuild and xcodebuild -exportArchive are
iNIX's own writers. Imports stay inside the branches: one test starts some hundred of these.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "..", "signing")]
NAMES = ("uname", "sw_vers", "spctl", "codesign", "xcrun", "hdiutil", "ditto", "xattr", "open", "osascript", "plutil", "log", "tiffutil", "xcode-select", "security", "pkgbuild", "productbuild", "shasum", "xcodebuild", "git", "sleep", "ps")
ORIGIN = "origin=Developer ID Application: Example (EXAMPLE001)"


def install(folder):
    for n in NAMES:
        with open(os.path.join(folder, n), "w") as f: f.write(f'#!/bin/sh\nexec "{sys.executable}" -I -S "{os.path.abspath(__file__)}" {n} "$@"\n')
        os.chmod(os.path.join(folder, n), 0o755)


def processes():
    """[(process ID, command line)] of this Linux machine."""
    out = []
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{p}/cmdline", "rb") as f: out.append((p, f.read().replace(b"\0", b" ").decode("utf-8", "replace").rstrip()))
        except OSError: pass  # it ended
    return [x for x in out if x[1]]


def say(*lines): print(*lines, sep="\n")


def err(*lines): print(*lines, sep="\n", file=sys.stderr)


def tool(name, a, fake, how):
    at = lambda *p: os.path.join(fake, *p)
    if name == "uname": say({"-s": "Darwin", "-m": "arm64"}[a[0]])
    elif name == "sw_vers":
        facts = {"-productName": "macOS", "-productVersion": how.get("macos", "27.0"), "-buildVersion": "27A266"}
        say(*([facts[a[0]]] if a else [f"{k[1:2].upper()}{k[2:]}:\t\t{v}" for k, v in facts.items()]))
    elif name == "sleep":
        import time
        time.sleep(0.05 if float(a[0]) < 5 else 0.3)
    elif name == "ps": assert a == ["-axww", "-o", "pid=", "-o", "command="], a; say(*(f"{p:>5} {c}" for p, c in processes()))
    elif name == "xcode-select":
        if how.get("no_xcode"): err("xcode-select: error: unable to get active developer directory, use `sudo xcode-select --switch path/to/Xcode.app` to set one"); return 2
        say("/Applications/Xcode.app/Contents/Developer")
    elif name == "shasum":
        import hashlib
        assert a[:2] == ["-a", "256"], a
        with open(a[2], "rb") as f: say(hashlib.sha256(f.read()).hexdigest() + "  " + a[2])
    elif name == "git":
        if a[2:4] == ["cat-file", "blob"]:
            if how.get("shallow"): err("fatal: Not a valid object name " + a[4]); return 128
            with open(at("app.dmg"), "rb") as f: sys.stdout.buffer.write(f.read())
        else: say("0" * 39 + "1")
    elif name == "spctl":
        if a == ["--status"]: say("assessments enabled")
        elif a[:2] == ["-a", "-vvv"]:
            if how.get("rejected"): err(f"{a[-1]}: rejected", "source=Unnotarized Developer ID", ORIGIN); return 3
            err(f"{a[-1]}: accepted", "source=Notarized Developer ID", ORIGIN)
        else: return 64
    elif name == "codesign":
        if a[:2] == ["--force", "--sign"]: return 0
        assert os.path.exists(a[-1]), a
        if a[0] == "--verify": err(f"{a[-1]}: valid on disk", f"{a[-1]}: satisfies its Designated Requirement")
        else: err(f"Executable={a[-1]}", 'Authority=Developer ID Application: "Example" \\ (EXAMPLE001)', "TeamIdentifier=EXAMPLE001")
    elif name == "xattr": assert a[0] == "-w" and os.path.exists(a[-1]) and (len(a) == 4 or a[1] == "-r"), a
    elif name == "plutil":
        import plistlib
        assert a[:5] == ["-extract", "CFBundleExecutable", "raw", "-o", "-"], a
        with open(a[5], "rb") as f: say(plistlib.load(f)["CFBundleExecutable"])
    elif name == "tiffutil":
        import shutil
        assert a[0] == "-cathidpicheck" and a[-2] == "-out" and len(a) == 5, a; shutil.copy(a[1], a[-1])
    elif name == "log": say("syspolicyd[1:2] GK evaluateScanResult: " + how["app"] + ".app rejected")
    elif name == "osascript": assert a[:3] == ["-l", "JavaScript", "-"] and a[3].isdigit() and "CGWindowListCopyWindowInfo" in sys.stdin.read(), a; say(how.get("windows", "800x600"))
    elif name == "open":
        import shutil, subprocess, time
        assert a[:2] == ["-n", "-a"], a
        if how.get("open_error"): err("The application cannot be opened for an unexpected reason, error=Error Domain=NSOSStatusErrorDomain Code=-10826"); return 1
        time.sleep(how.get("question", 0))  # `open` can wait until somebody answers the question of macOS
        if how.get("no_start"): return 0
        moved = at("AppTranslocation", "6F1C", "d", os.path.basename(a[2])); shutil.copytree(a[2], moved, symlinks=True, dirs_exist_ok=True)  # as macOS starts a quarantined app
        subprocess.Popen([os.path.join(moved, "Contents/MacOS/demo")], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, LIFE=str(how.get("life", 60))))
    elif name == "hdiutil": return hdiutil(a, how)
    elif name == "ditto": ditto(a)
    elif name in ("pkgbuild", "productbuild"):
        import apple_pkg
        assert a[0] == "--component", a
        apple_pkg.write(a[1], a[-1], product=name == "productbuild")
    elif name == "security":
        with open(at("identities" if a[0] == "find-identity" else "certificates")) as f: say(f.read())
    elif name == "xcrun": return xcrun(a, fake, how)
    elif name == "xcodebuild": return xcodebuild(a, at, how)
    return 0


def hdiutil(a, how):
    if a[0] == "attach":  # the image of this test is a tar file
        import tarfile
        with tarfile.open(a[-1]) as t: t.extractall(a[a.index("-mountpoint") + 1])
    elif a[0] == "detach":
        import shutil
        if how.get("busy") and a[1] != "-force": err("hdiutil: couldn't unmount: Resource busy"); return 16
        for n in os.listdir(a[-1]): shutil.rmtree(os.path.join(a[-1], n))
    elif a[0] == "create":
        with open(a[-1], "wb") as f: f.write(b"koly" * 128)
    elif a[0] == "imageinfo": say("Format: UDZO")
    elif a[0] == "verify": err(f'hdiutil: verify: checksum of "{a[1]}" is VALID')
    else: return 1
    return 0


def ditto(a):
    if a[:2] == ["-x", "-k"]:
        import zipfile
        with zipfile.ZipFile(a[2]) as z:
            for i in z.infolist(): os.chmod(z.extract(i, a[3]), i.external_attr >> 16)
    elif a[:2] == ["-c", "-k"]:
        import ditto_zip as Z
        root, out = a[-2:]; keep = "--keepParent" in a; base = os.path.basename(root); st = os.stat(root); wrap = lambda t: (int(t) + 2 ** 31) % 2 ** 32 - 2 ** 31
        m = [Z.Member(base, st.st_mode, st.st_mtime, st.st_mtime)] * keep + Z.scan(root, (base + "/") * keep)
        aside = "--sequesterRsrc" in a  # the layout of the public archives in parity_oracles.json: the attributes of file.txt, and the folders above them
        if aside: m += [Z.Member("__MACOSX", 0o40775, st.st_mtime, st.st_mtime), Z.Member("__MACOSX/" + base, 0o40775, st.st_mtime, st.st_mtime), Z.Member(f"__MACOSX/{base}/._file.txt", 0o100644, st.st_mtime, st.st_mtime, b"\0\5\x16\7")]
        for x in m: x.atime, x.mtime = wrap(x.atime), wrap(x.mtime)
        with open(out, "wb") as f: Z.write(f, m, doubles=aside)
    else:
        import shutil
        shutil.copytree(*a, symlinks=True, dirs_exist_ok=True) if os.path.isdir(a[0]) else shutil.copy(*a)


def xcrun(a, fake, how):
    if a[0] == "stapler":
        if how.get("no_ticket") and a[1] == "validate": say(f"Processing: {a[2]}", f"{os.path.basename(a[2])} does not have a ticket stapled to it."); return 65
        say(f"Processing: {a[2]}", f"The {a[1]} action worked!")
    elif a[0] == "--find": say(how.get("python", sys.executable) if a[1] == "python3" else os.path.join(fake, "toolchain/usr/bin", a[1]))
    elif a[-1] == "--show-sdk-version": say("27.0")
    elif "clang" in a:
        import apple_codesign as C
        out = a[a.index("-o") + 1]
        with open(out, "wb") as f: f.write(C.linked_image(seed=os.path.basename(out).encode(), filetype=6 if "-dynamiclib" in a else 2, install_name="@rpath/x.dylib"))
        os.makedirs(out + ".dSYM/Contents", exist_ok=True)
    elif a[0] == "lipo":
        import shutil
        shutil.copy(a[1], a[-1])
    elif a[0] == "actool":
        with open(os.path.join(a[a.index("--compile") + 1], "Assets.car"), "wb") as f: f.write(b"BOMStore" + bytes(500))
    elif a[0] == "symbols":
        with open(os.path.join(a[a.index("-symbolsPackageDir") + 1], "A.symbols"), "wb") as f: f.write(b"\2\xff\1\xff")
    else: raise SystemExit(f"no stand-in for xcrun {a}")
    return 0


def xcodebuild(a, at, how):
    if a == ["-version"]: say("Xcode 27.0", "Build version 27A266a"); return 0
    import contextlib, glob, io, plistlib, shutil, tempfile
    import ditto_zip as Z, export681 as R, xcode_plist
    arg = lambda k: a[a.index(k) + 1]
    if a[-1] == "archive":
        with contextlib.redirect_stdout(io.StringIO()): arc = R.archive_from_fixture("27.0", at("archive"))
        shutil.move(arc, arg("-archivePath")); d = os.path.join(arg("-archivePath"), "dSYMs/Throwaway.app.dSYM/Contents/Resources/DWARF"); os.makedirs(d)
        shutil.copy(os.path.join(arg("-archivePath"), "Products/Applications/Throwaway.app/Throwaway"), d)
        with open(os.path.join(d, "../../Info.plist"), "wb") as f: f.write(xcode_plist.dsym("dev.inix.throwaway"))
        say("** ARCHIVE SUCCEEDED **"); return 0
    assert a[0] == "-exportArchive", a
    logs = os.path.join(tempfile.gettempdir(), "Throwaway_1.xcdistributionlogs"); os.makedirs(logs, exist_ok=True)
    with open(os.path.join(logs, "IDEDistribution.standard.log"), "w") as f: f.write("log")
    err(f'2026-01-01 xcodebuild[1:2] [MT] IDEDistribution: -[IDEDistributionLogging _createLoggingBundleAtPath:]: Created bundle at path "{logs}".', "\n" * 7000)
    if how.get("no_profiles") and "-allowProvisioningUpdates" not in a: say("error: exportArchive No profiles for 'dev.inix.throwaway' were found", "** EXPORT FAILED **"); return 70
    with open(at("signing.json")) as f: signing = json.load(f)
    with open(arg("-exportOptionsPlist"), "rb") as f: options = plistlib.load(f)
    if how.get("no_devices") and options["method"] != "app-store-connect":
        say("error: exportArchive Your team has no devices from which to generate a provisioning profile. Connect a device to use or manually add device IDs in Certificates, Identifiers & Profiles.", "error: exportArchive No profiles for 'dev.inix.throwaway' were found"); return 70
    out = arg("-exportPath"); thin = options.pop("thinning", "<none>") != "<none>"; given = at("options.plist")
    with open(given, "wb") as f: plistlib.dump(options, f)
    code = R.E.main(["-archivePath", arg("-archivePath"), "-exportPath", out, "-exportOptionsPlist", given, *signing])
    if code == 0 and thin:
        os.makedirs(os.path.join(out, "Apps"))
        for x in glob.glob(out + "/*.ipa"): shutil.move(x, os.path.join(out, "Apps"))
        with open(os.path.join(out, "App Thinning Size Report.txt"), "w") as f: f.write("report")
    if code == 0 and options.get("uploadSymbols"):  # what only Apple's symbols tool makes
        ipa = glob.glob(out + "/*.ipa")[0]
        with open(ipa, "rb") as f: members, _ = Z.read(f.read())
        t = members[0].mtime; members += [Z.Member("Symbols", 0o40755, t, t), Z.Member("Symbols/A.symbols", 0o100644, t, t, b"\2\xff\1\xff")]
        with open(ipa, "wb") as f: Z.write(f, members)
        p = os.path.join(out, "DistributionSummary.plist")
        with open(p, "rb") as f: d = plistlib.load(f)
        next(iter(d.values()))[0]["symbols"] = True
        with open(p, "wb") as f: plistlib.dump(d, f)
    return code


if __name__ == "__main__":
    home = os.environ["INIX_FAKE"]
    with open(os.path.join(home, "calls"), "a") as f: f.write(json.dumps(sys.argv[1:]) + "\n")
    with open(os.path.join(home, "scenario.json")) as f: scenario = json.load(f)
    sys.exit(tool(sys.argv[1], sys.argv[2:], home, scenario))
