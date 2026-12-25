#!/usr/bin/env python3
"""Apple's bytes from a Mac with Xcode 27, and iNIX's bytes against them (mo-hoxru0, mo-ogshjc).

  python3 -I mac_oracle.py capture --out DIR [--team ID] [--bundle-id ID] [--allow-provisioning-updates]    on the Mac (scripts/ci/macos27_verify.sh runs it)
  python3 -I mac_oracle.py check DIR|RESULTS.tar.gz                                                         on any machine

capture runs Apple's tools on inputs that it makes itself, and keeps what they write:
  order      the order in which the file system returns names (ditto and pkgbuild write their members in it)
  ditto      `ditto -c -k` on the cases that no public archive showed: empty files, names outside ASCII, links, modes, times before 1980 and after 2038
  packages   `pkgbuild --component` and `productbuild --component`, also with hard links, extended attributes and 600 files
  images     `hdiutil create`, and `tiffutil -cathidpicheck` for the background of an image
  signatures `codesign --sign -` and `lipo -remove arm64e`
  watch      `codesign --sign -` of a watch executable with a 32-bit slice
  archive    the property lists of an .xcarchive, its app and its .dSYM
  symbols    the `symbols` command of an App Store export: Symbols/ in the .ipa
  exports    `xcodebuild -exportArchive` of a small app, with the team's own signing identity: App Store, and with a registered device development, thinned and ad hoc
  parity     the suite of scripts/ci/mac_parity_regression.py
Each step stands alone: a failure is recorded in oracle.json and the next step runs. The archive needs no identity, the exports do. Keys stay in the keychain.

check builds every captured file again with iNIX's writers and prints one line for each:
  same, differs    iNIX makes this file, compared byte for byte
  not covered      iNIX refuses this form today, with the reason
  reference        Apple's bytes for something that iNIX has no writer for yet
  missing          the Mac did not make it, with the reason
Exit status of check: 1 when a file differs. Python 3.9 (Xcode's own), standard library.
"""
import argparse, base64, datetime, hashlib, json, os, plistlib, re, shutil, struct, subprocess, sys, tarfile, tempfile, time, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "ci")); sys.path.insert(0, os.path.join(HERE, "..", "signing")); sys.path.insert(0, HERE); sys.path.append(os.path.join(HERE, "..", "lib"))
import apple_codesign as C, apple_pkg as P, ditto_zip as Z, safe_extract, xcode_plist as L

SCHEMA = "inix-mac-oracle-1"
T0 = 1750000001  # June 2025, an odd second: DOS times have even seconds only
SUMMER, WINTER = 1751328000, 1735689600


class Failed(Exception): pass


class Skipped(Exception): pass


# ---------- inputs ----------
# case: [(path, content, link target or None for a directory, mode, modification time)]
DITTO = {
    "empty": [("empty.txt", b"", 0o644, T0), ("empty-dir", None, 0o755, T0), ("dir/empty.txt", b"", 0o644, T0)],
    "names": [(n, n.encode(), 0o644, T0) for n in ("caf\u00e9.txt", "cafe\u0301-2.txt", "\u540d\u524d.txt", "\U0001F389.txt", "with space.txt", "Stra\u00dfe.txt", "-dash", "l" * 180 + ".txt")],
    "links": [("file.txt", b"file", 0o644, T0), ("dir/a.txt", b"a", 0o644, T0), ("link", "file.txt", 0o755, T0), ("dir-link", "dir", 0o755, T0), ("dangling", "not-here", 0o755, T0), ("caf\u00e9-link", "caf\u00e9", 0o755, T0)],
    "modes": [(f"m{m:o}", b"%o" % m, m, T0) for m in (0o400, 0o444, 0o600, 0o644, 0o664, 0o666, 0o755, 0o777)] + [("d700", None, 0o700, T0), ("d775", None, 0o775, T0)],
    "times": [("summer", b"s", 0o644, SUMMER), ("winter", b"w", 0o644, WINTER), ("even", b"e", 0o644, T0 + 1), ("1980", b"0", 0o644, 315532800), ("before-1980", b"9", 0o644, 300000000), ("epoch", b"1", 0o644, 0)],
    "after-2038": [("late", b"l", 0o644, 2208988800)],
    "content": [("zeros", bytes(200000), 0o644, T0), ("noise", b"".join(hashlib.sha256(b"%d" % i).digest() for i in range(6000)), 0o644, T0), ("text", b"".join(b"line %d of the text\n" % (i * i) for i in range(20000)), 0o644, T0)],
}
NAMES = [c * n for c in "aAzZ09_-+" for n in (2, 9)] + [".hidden", "...", "Assets.car", "Info.plist", "PkgInfo", "_CodeSignature", "Frameworks", "PlugIns", "embedded.mobileprovision", "en.lproj", "Base.lproj", "a b", "a.b", "a-b", "#1", "@2x", "(1)",
         "\u00e9", "e\u0301x", "\u00df", "\u1e9ex", "\u0130", "\u0131", "\u017f", "\u03c3", "\u03c2x", "\ufb01", "\uac00", "\u1112\u1161", "\u4e2d\u6587", "\U0001F600", "\U0001F468\u200d\U0001F469", "\u0410\u0411", "\u0430\u0431x"] + [f"file{i}" for i in range(200)] + ["n" * 200]
PROBE = "#include <stdio.h>\n__attribute__((visibility(\"default\"))) int inix_probe(int x) { return x * 27; }\nstatic int hidden(int x) { return inix_probe(x) + 1; }\nint inix_other(int x) { return hidden(x); }\n"
NAMED = {"INFOPLIST_KEY_CFBundleDisplayName": "iNIX Probe", "MARKETING_VERSION": "1.2", "CURRENT_PROJECT_VERSION": "34"}  # all different: the exports show which one Xcode uses
MAIN = PROBE + "int main(void) { printf(\"%d\\n\", inix_other(1)); return 0; }\n"
ENTITLEMENTS = {"com.apple.security.app-sandbox": True, "com.apple.security.files.user-selected.read-only": True}


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f: f.write(data.encode() if isinstance(data, str) else data)
    return path


def make_tree(root, entries):
    os.makedirs(root)
    for path, content, mode, when in entries:
        p = os.path.join(root, path); os.makedirs(os.path.dirname(p), exist_ok=True)
        if content is None: os.makedirs(p)
        elif isinstance(content, str): os.symlink(content, p)
        else: write(p, content)
        if not isinstance(content, str): os.chmod(p, mode); os.utime(p, (when, when))
    for d, _, _ in sorted(os.walk(root), reverse=True):  # making a file changes the time of its directory
        if os.path.relpath(d, root) not in {e[0] for e in entries}: os.utime(d, (T0, T0))
    return root


def listing(path): return os.listdir(path)


def project(bundle_id):
    """The Xcode project of a one-file iOS app."""
    import xcode_projects as X
    target = dict(X.PROJECTS["Throwaway"][0], bundle_id=bundle_id); target["settings"] = dict(target["settings"], DEBUG_INFORMATION_FORMAT="dwarf-with-dsym", **NAMED)
    return {"Probe.swift": X.SRC, "Widget.swift": X.WIDGET, "Extension.plist": X.EXT_PLIST, "Throwaway.xcodeproj/project.pbxproj": X.project([target])}


def catalogue():
    """An asset catalogue with one image in three scales: thinning keeps one of them for each device."""
    def png(n):
        chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", n, n, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + bytes(b for x in range(n) for b in (x * 7 & 255, y * 5 & 255, n)) for y in range(n)))) + chunk(b"IEND", b"")
    info = {"author": "xcode", "version": 1}; out = {"Contents.json": json.dumps({"info": info}).encode()}
    out["Dot.imageset/Contents.json"] = json.dumps({"images": [{"idiom": "universal", "filename": f"dot{s}.png", "scale": f"{s}x"} for s in (1, 2, 3)], "info": info}).encode()
    out.update({f"Dot.imageset/dot{s}.png": png(20 * s) for s in (1, 2, 3)}); return out


STORE = {"method": "app-store-connect", "destination": "export", "manageAppVersionAndBuildNumber": False, "uploadSymbols": False}
# name: (archive with the extra files, needs a registered device, options). The team ID is added. Without uploadSymbols iNIX can build the whole .ipa.
EXPORTS = {
    "store-plain": (False, False, STORE),
    "store": (False, False, {**STORE, "uploadSymbols": True}),
    "store-extras": (True, False, STORE),
    "store-extras-internal": (True, False, {**STORE, "stripSwiftSymbols": False, "testFlightInternalTestingOnly": True}),
    "debugging": (False, True, {"method": "debugging"}),
    "debugging-extras": (True, True, {"method": "debugging"}),
    "debugging-extras-thin": (True, True, {"method": "debugging", "thinning": "<thin-for-all-variants>"}),
    "release-testing": (False, True, {"method": "release-testing", "manifest": {"appURL": "https://example.com/a.ipa", "displayImageURL": "https://example.com/57.png", "fullSizeImageURL": "https://example.com/512.png"}}),
}
NO_DEVICE = "the team has no registered device, so Apple makes no development or ad hoc profile"
PLISTS = ("Info.plist", "Products/Applications/Throwaway.app/Info.plist", "dSYMs/Throwaway.app.dSYM/Contents/Info.plist")


# ---------- capture ----------
def ask(question):
    """True for a yes. Without a terminal the answer is no."""
    return sys.stdin.isatty() and input(f"  {question} [y/N] ").strip().lower().startswith("y")


def teams(sh):
    """{team ID: [names]} of the valid signing identities. The team is the organisational unit of the certificate: the ID in the name of a development identity is a person's."""
    found = dict(re.findall(r'\) ([0-9A-F]{40}) "(.+)"', sh("security", "find-identity", "-v", "-p", "codesigning"))); out = {}
    for pem in re.findall(r"-----BEGIN CERTIFICATE-----(.*?)-----END", sh("security", "find-certificate", "-a", "-p", quiet=True), re.S):
        cert = base64.b64decode(pem); name = found.pop(hashlib.sha1(cert).hexdigest().upper(), None)
        if not name: continue
        subject = C.names(cert)[1]; at = subject.find(bytes.fromhex("060355040b"))
        if at >= 0: _, a, b = C.tlv(subject, at + 5); out.setdefault(subject[a:b].decode("utf-8", "replace"), []).append(name)
    return out


class Capture:
    def __init__(self, out, team=None, bundle_id="dev.inix.throwaway", updates=False):
        self.out, self.team, self.bundle_id, self.updates, self.no_device = os.path.abspath(out), team, bundle_id, updates, False
        os.makedirs(self.out); self.work = os.path.realpath(tempfile.mkdtemp(prefix="inix-oracle-")); self.steps, self.commands, self.facts = {}, [], {}

    def neutral(self, text):
        tmp = tempfile.gettempdir()
        for a, b in ((self.work, "$WORK"), (self.out, "$OUT"), (REPO, "$REPO"), (os.path.realpath(tmp), "$TMPDIR"), (tmp, "$TMPDIR"), (os.path.expanduser("~"), "~")): text = text.replace(a, b)
        return text

    def sh(self, *argv, cwd=None, quiet=False, timeout=1800):
        """The standard output of a tool that must succeed. The command, its status and the end of its output go into oracle.json."""
        note = {"command": self.neutral(" ".join(argv))}; self.commands.append(note)
        try: r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, env=dict(os.environ, COPYFILE_DISABLE="1"))
        except (OSError, subprocess.TimeoutExpired) as e: note["error"] = self.neutral(str(e)); raise Failed(note["error"])
        out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"); note["exit"] = r.returncode; self.last = out + err
        if not quiet: note["output"] = self.neutral(out + err)[-6000:]
        if r.returncode: raise Failed(self.neutral(f"{os.path.basename(argv[0])} ended with {r.returncode}: " + " | ".join([x for x in (err + out).splitlines() if x.strip()][-3:]))[-600:])
        return out

    def step(self, name, run):
        self.commands, self.facts = [], {}; begin = time.time(); result, note = "ok", ""
        try: run()
        except Skipped as e: result, note = "skipped", str(e)
        except Exception as e:  # one step must not stop the others; the reason is in the report
            result, note = "failed", str(e) if isinstance(e, Failed) else f"{type(e).__name__}: {e}"
        self.steps[name] = {"result": result, "note": note, "seconds": round(time.time() - begin, 1), "facts": self.facts, "commands": self.commands}
        print(f"  {result:7} {name}{': ' + note if note else ''}", flush=True)

    # each step writes below self.out/<step>
    def host(self):
        for k, a in (("macos", ("sw_vers",)), ("machine", ("uname", "-m")), ("xcode", ("xcodebuild", "-version")), ("developer directory", ("xcode-select", "-p")), ("ios sdk", ("xcrun", "--sdk", "iphoneos", "--show-sdk-version"))):
            self.facts[k] = self.sh(*a).split("\n")[:-1]
        self.facts["python"], self.facts["zlib"], self.facts["commit"] = sys.version.split()[0], zlib.ZLIB_RUNTIME_VERSION, self.sh("git", "-C", REPO, "rev-parse", "HEAD").strip()

    def order(self):
        d = os.path.join(self.work, "names"); os.makedirs(d)
        for n in NAMES: write(os.path.join(d, n), b"")
        write(os.path.join(self.out, "order", "names.json"), json.dumps({"case_sensitive": not os.path.exists(os.path.join(d, "ASSETS.CAR")), "names": listing(d)}, indent=1))

    def ditto(self):
        os.makedirs(os.path.join(self.out, "ditto"))
        for case, entries in DITTO.items():
            root = make_tree(os.path.join(self.work, "ditto-" + case), entries); self.sh("ditto", "-c", "-k", "--norsrc", root, os.path.join(self.out, "ditto", case + ".zip"))
        root = make_tree(os.path.join(self.work, "Parent"), DITTO["links"]); self.sh("ditto", "-c", "-k", "--norsrc", "--keepParent", root, os.path.join(self.out, "ditto", "keep-parent.zip"))
        self.sh("xattr", "-w", "dev.inix.note", "value", os.path.join(root, "file.txt")); self.sh("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", root, os.path.join(self.out, "ditto", "sequester.zip"))

    def packages(self):
        os.makedirs(os.path.join(self.out, "packages"))
        for case in ("plain", "many", "hard-links", "attributes"):
            app = P.fixture(os.path.join(self.work, "pkg-" + case), 600 if case == "many" else 0); note = os.path.join(app, "Contents/Resources/pt-BR/x")
            if case == "hard-links": os.link(note, os.path.join(app, "Contents/Resources/linked"))
            if case == "attributes": self.sh("xattr", "-w", "dev.inix.note", "value", note)
            self.sh("pkgbuild", "--component", app, "--install-location", "/Applications", os.path.join(self.out, "packages", case + "-pkgbuild.pkg"))
            self.sh("productbuild", "--component", app, "/Applications", os.path.join(self.out, "packages", case + "-productbuild.pkg"))

    def images(self):
        os.makedirs(os.path.join(self.out, "images")); root = os.path.join(self.work, "image"); P.fixture(root)
        for fs, fmt in (("HFS+", "UDZO"), ("HFS+", "ULFO"), ("APFS", "UDZO")):
            f = os.path.join(self.out, "images", f"{fs.strip('+').lower()}-{fmt.lower()}.dmg"); self.sh("hdiutil", "create", "-srcfolder", root, "-volname", "iNIX", "-fs", fs, "-format", fmt, f); self.sh("hdiutil", "imageinfo", f)
        pictures = [write(os.path.join(self.out, "images", n), catalogue()[f"Dot.imageset/dot{s}.png"]) for n, s in (("background.png", 1), ("background@2x.png", 2))]
        self.sh("tiffutil", "-cathidpicheck", *pictures, "-out", os.path.join(self.out, "images", "background.tiff"))

    def clang(self, sdk, archs, source, out, *flags):
        self.sh("xcrun", "--sdk", sdk, "clang", *[x for a in archs for x in ("-arch", a)], "-g", "-O1", *flags, "-o", out, source); return out

    def signatures(self):
        d = os.path.join(self.out, "signatures"); src = write(os.path.join(d, "main.c"), MAIN); ents = write(os.path.join(d, "entitlements.plist"), plistlib.dumps(ENTITLEMENTS))
        for name, archs in (("arm64", ["arm64"]), ("universal", ["x86_64", "arm64"])):
            f = self.clang("macosx", archs, src, os.path.join(d, name), "-mmacosx-version-min=14.0")
            for form, flags in (("plain", ()), ("entitlements", ("--entitlements", ents)), ("runtime", ("--options", "runtime"))):
                shutil.copyfile(f, f + "-" + form); os.chmod(f + "-" + form, 0o755); self.sh("codesign", "--force", "--sign", "-", "--timestamp=none", "--identifier", "dev.inix.probe", *flags, f + "-" + form)
        both = self.clang("iphoneos", ["arm64", "arm64e"], write(os.path.join(d, "probe.c"), PROBE), os.path.join(d, "arm64e.dylib"), "-dynamiclib", "-miphoneos-version-min=17.0", "-install_name", "@rpath/arm64e.dylib")
        self.sh("xcrun", "lipo", both, "-remove", "arm64e", "-output", os.path.join(d, "arm64e-removed.dylib"))
        for n in os.listdir(d):
            if n.endswith(".dSYM"): shutil.rmtree(os.path.join(d, n))

    def watch(self):
        """The signature of a 32-bit slice: its page size on macOS 26 and later was in no public export."""
        d = os.path.join(self.out, "watch"); f = self.clang("watchos", ["arm64_32", "arm64"], write(os.path.join(d, "main.c"), MAIN), os.path.join(d, "watch"), "-mwatchos-version-min=26.0"); shutil.rmtree(f + ".dSYM", ignore_errors=True)
        self.sh("codesign", "--force", "--sign", "-", "--timestamp=none", "--identifier", "dev.inix.probe", f)

    def archive(self):
        """The archive of the app, and a copy of it with the code, the resources and the property lists that an export changes."""
        d = os.path.join(self.work, "project")
        for name, data in project(self.bundle_id).items(): write(os.path.join(d, name), data)
        self.plain = os.path.join(self.work, "Throwaway.xcarchive")
        self.sh("xcodebuild", "-project", os.path.join(d, "Throwaway.xcodeproj"), "-scheme", "Throwaway", "-configuration", "Release", "-destination", "generic/platform=iOS", "-archivePath", self.plain,
                "-derivedDataPath", os.path.join(self.work, "derived"), "CODE_SIGNING_ALLOWED=NO", "archive")
        for p in PLISTS:
            with open(os.path.join(self.plain, p), "rb") as f: write(os.path.join(self.out, "archive", p), f.read())
        more = os.path.join(self.work, "Extras.xcarchive"); self.sh("ditto", self.plain, more); app = os.path.join(more, "Products/Applications/Throwaway.app"); fw = os.path.join(app, "Frameworks"); os.makedirs(fw)
        # An App Store export writes the Info.plist again. No public one tells how often it fills the table of the keys, what it does with empty lists, and if it changes a framework
        with open(os.path.join(app, "Info.plist"), "rb") as f: info = plistlib.load(f)
        info.update({"iNIXEmptyLists": [[], [], {}, {}], "iNIXValues": [0.5, True, True, b"\0\1", datetime.datetime(2026, 1, 2, 3, 4, 5)]}); info.update(dict.fromkeys(L.wrapping(len(info) + 2), "v"))
        write(os.path.join(app, "Info.plist"), L.binary(info)); write(os.path.join(self.out, "archive", "extras-Info.plist"), L.binary(info))
        inner = os.path.join(fw, "Inner.framework"); os.makedirs(inner); self.clang("iphoneos", ["arm64"], write(os.path.join(self.work, "inner.c"), PROBE), os.path.join(inner, "Inner"), "-dynamiclib", "-miphoneos-version-min=17.0", "-install_name", "@rpath/Inner.framework/Inner")
        shutil.rmtree(os.path.join(inner, "Inner.dSYM"), ignore_errors=True)
        write(os.path.join(inner, "Info.plist"), L.binary({"CFBundleExecutable": "Inner", "CFBundleIdentifier": self.bundle_id + ".inner", "CFBundleInfoDictionaryVersion": "6.0", "CFBundleName": "Inner", "CFBundlePackageType": "FMWK", "CFBundleShortVersionString": "1.0",
                                                          "CFBundleSupportedPlatforms": ["iPhoneOS"], "CFBundleVersion": "1", "MinimumOSVersion": "17.0"}))
        for path, content in (("empty.dat", b""), ("caf\u00e9.txt", b"c"), ("\u540d\u524d/\U0001F389.txt", b"p")): write(os.path.join(app, path), content)
        self.clang("iphoneos", ["arm64", "arm64e"], write(os.path.join(self.work, "both.c"), PROBE), os.path.join(fw, "libboth.dylib"), "-dynamiclib", "-miphoneos-version-min=17.0", "-install_name", "@rpath/libboth.dylib")
        shutil.rmtree(os.path.join(fw, "libboth.dylib.dSYM"), ignore_errors=True)
        lib = os.path.join(os.path.dirname(os.path.dirname(self.sh("xcrun", "--find", "swiftc").strip())), "lib")  # the smallest Swift library that Xcode can embed
        swift = min((os.path.join(p, n) for p, _, ns in os.walk(lib) if re.search(r"/swift-[\d.]+/iphoneos$", p) for n in ns if re.fullmatch(r"libswift\w+\.dylib", n)), key=os.path.getsize, default=None)
        if swift:
            for p in (fw, os.path.join(more, "SwiftSupport/iphoneos")): os.makedirs(p, exist_ok=True); shutil.copy(swift, p)
            self.facts["swift library"] = {"path": swift[len(lib) + 1:], "size": os.path.getsize(swift)}
        cat = os.path.join(self.work, "Assets.xcassets")
        for name, data in catalogue().items(): write(os.path.join(cat, name), data)
        self.sh("xcrun", "actool", cat, "--compile", app, "--platform", "iphoneos", "--minimum-deployment-target", "17.0", "--target-device", "iphone", "--target-device", "ipad"); self.extras = more

    def symbols(self):
        """The literal command of Xcode's export log, for the app, its dSYM and a small library."""
        d = os.path.join(self.out, "symbols"); lib = self.clang("iphoneos", ["arm64"], write(os.path.join(d, "probe.c"), PROBE), os.path.join(d, "libprobe.dylib"), "-dynamiclib", "-miphoneos-version-min=17.0")
        items = {"library": [lib]}
        if getattr(self, "plain", None) and os.path.isdir(self.plain):
            for n, p in (("app", "Products/Applications/Throwaway.app/Throwaway"), ("dsym", "dSYMs/Throwaway.app.dSYM/Contents/Resources/DWARF/Throwaway")):
                shutil.copyfile(os.path.join(self.plain, p), os.path.join(d, n + ".macho")); items[n] = [os.path.join(self.plain, p)]
            items["both"] = items["dsym"] + items["app"]
        for n, files in items.items(): os.makedirs(os.path.join(d, n)); self.sh("xcrun", "symbols", "-noTextInSOD", "-noDaemon", "-arch", "all", "-symbolsPackageDir", os.path.join(d, n), *files)

    def export(self, name):
        more, device, options = EXPORTS[name]; arc = getattr(self, "extras" if more else "plain", None)
        if not arc: raise Skipped("there is no archive")
        if not self.team: raise Skipped("no team was chosen (--team)")
        if device and self.no_device: raise Skipped(NO_DEVICE)
        d = os.path.join(self.out, "exports", name); given = write(os.path.join(d, "options.plist"), plistlib.dumps(dict(options, teamID=self.team)))
        a = ["xcodebuild", "-exportArchive", "-archivePath", arc, "-exportPath", os.path.join(d, "export"), "-exportOptionsPlist", given] + ["-allowProvisioningUpdates"] * self.updates; self.last = ""
        try: self.sh(*a)
        except Failed as e:
            if "has no devices" in self.last: self.no_device = True; raise Skipped(NO_DEVICE)
            missing = not self.updates and re.search("No profiles for|requires a provisioning profile|No signing certificate", self.last)
            raise Failed(str(e) + ". --allow-provisioning-updates lets Xcode make what is missing" * bool(missing))
        finally:
            m = re.search(r'at path "([^"]+\.xcdistributionlogs)"', self.last)  # Xcode's own record of each command of the export
            if m and os.path.isdir(m[1]): shutil.copytree(m[1], os.path.join(d, "logs"))

    def parity(self):
        import mac_parity_regression as H
        doc = {"toolchain": H._mac_toolchain(), "cases": H.run_suite("mac", os.path.join(self.work, "parity"), REPO)}  # not a pin: a pin comes from a workflow run
        write(os.path.join(self.out, "parity", "suite.json"), json.dumps(doc, indent=1, sort_keys=True))

    def questions(self):
        """Ask before the long steps, so that the rest needs nobody."""
        if not self.team:
            self.commands = []
            try: found = teams(self.sh)
            except Failed as e: print(f"  no signing identities: {e}"); found = {}
            names = sorted(found)
            for i, t in enumerate(names, 1): print(f"  {i}) team {t}: {', '.join(found[t])}")
            if len(names) == 1: self.team = names[0]
            elif names and sys.stdin.isatty():
                n = input("  Number of the team that signs the test export (Enter: no signed export): ").strip()
                if n.isdigit() and 0 < int(n) <= len(names): self.team = names[int(n) - 1]
        if self.team and not self.updates: self.updates = ask(f"May Xcode register {self.bundle_id} and create missing profiles in team {self.team}?")

    def run(self):
        try:
            self.questions()
            for name in ("host", "order", "ditto", "packages", "images", "signatures", "watch", "archive", "symbols"): self.step(name, getattr(self, name))
            for name in EXPORTS: self.step("exports/" + name, lambda: self.export(name))
            self.step("parity", self.parity)
        finally: shutil.rmtree(self.work, ignore_errors=True)
        files = {}
        for d, _, ns in os.walk(self.out):
            for n in ns:
                p = os.path.join(d, n)
                if os.path.islink(p): continue
                with open(p, "rb") as f: files[os.path.relpath(p, self.out)] = {"sha256": hashlib.sha256(f.read()).hexdigest(), "size": os.path.getsize(p)}
        write(os.path.join(self.out, "oracle.json"), json.dumps({"schema": SCHEMA, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "team": self.team, "bundle_id": self.bundle_id, "steps": self.steps, "files": files}, indent=1, sort_keys=True))
        return [k for k, v in self.steps.items() if v["result"] != "ok" and v["note"] != NO_DEVICE]  # nothing that this Mac can do about a team without a device


# ---------- check ----------
FACTS = {"symbols": "it says that the .ipa has Symbols/, which iNIX does not make", "dateExpires": "its dates have the format or the time zone of that Mac", "name": "Xcode had no name for the team"}


def same_day(mac, own):
    """MAC, a date in any format, is the day OWN (month/day/year), or the one beside it."""
    m, d, y = map(int, own.split("/")); day = datetime.date(2000 + y, m, d); seen = sorted(int(n) % 100 for n in re.findall(r"\d+", mac))
    return any(seen == sorted((x.day, x.month, x.year % 100)) for x in (day + datetime.timedelta(n) for n in (-1, 0, 1)))


def dicts(x):
    if isinstance(x, dict): yield x
    for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else (): yield from dicts(y)


def compare(name, mine, path):
    with open(path, "rb") as f: data = f.read()
    if mine == data: return "same", name, f"{len(data)} bytes"
    if name.endswith("/DistributionSummary.plist"):
        mac, own = plistlib.loads(data), plistlib.loads(mine); notes = []
        for key, note in FACTS.items():
            a, b = ([d for d in dicts(x) if key in d and (key != "name" or set(d) == {"id", "name"})] for x in (mac, own))
            if key == "name" and any(d[key] for d in a): continue  # another name is no fact of the Mac
            if key == "dateExpires" and not (len(a) == len(b) and all(same_day(x[key], y[key]) for x, y in zip(a, b))): continue
            if [d[key] for d in a] != [d[key] for d in b]: notes.append(note)
            for d in a + b: del d[key]
        if notes and mac == own: return "not covered", name, "the only difference: " + ", and ".join(notes)
    return "differs", name, f"first difference at byte {next((i for i, (a, b) in enumerate(zip(mine, data)) if a != b), min(len(mine), len(data)))}, {len(data)} bytes from the Mac, {len(mine)} from iNIX"


def verified(verify, name, path):
    try: good, note = verify(path)
    except ValueError as e: return "not covered", name, str(e)  # the writer names the form that it does not make
    except Exception as e: return "differs", name, f"{type(e).__name__}: {e}"  # a form that nobody has seen
    return "same" if good else "differs", name, note


BESIDE = ("DistributionSummary.plist", "ExportOptions.plist", "manifest.plist")


def check_export(folder, name, found):
    """The lines for one export: the .ipa from its own app, and the property lists beside it. found: the names of its files, which check() has compared with the capture."""
    import export681 as R
    out = []; full = lambda n: os.path.join(folder, name, "export", n); options = plistlib.loads(safe_extract.read_file(folder, name + "/options.plist"))
    for n in found:
        label = f"{name}/{n}"
        if not n.endswith(".ipa"):
            if n not in BESIDE: out.append(("reference", label, f"{os.path.getsize(full(n))} bytes"))
            continue
        if "/" in n or options.get("thinning", "<none>") != "<none>": out.append(verified(Z.verify, label, full(n))[:2] + ("the zip container only: iNIX does not thin apps",)); continue
        beside = {}
        try: note = R.replay(full(n), options, beside)
        except (C.Refuse, R.E.Refusal) as x: out.append(("not covered", label, str(x)))
        except Exception as x: out.append(("differs", label, str(x) if isinstance(x, ValueError) else f"{type(x).__name__}: {x}"))
        else: out.append(("not covered" if "not made here" in note else "same", label, note))
        for x in BESIDE:
            if x in found: out.append(compare(f"{name}/{x}", beside[x], full(x)) if x in beside else ("not covered", f"{name}/{x}", "the .ipa was not built"))
    return out


def check(folder):
    """[(state, file, note)] for a folder that capture() wrote; the states are in the text at the top. The folder can come from somebody else: a name in it that leads out is refused."""
    with open(os.path.join(folder, "oracle.json"), encoding="utf-8") as f: doc = json.load(f)
    if doc.get("schema") != SCHEMA: raise ValueError(f"{folder}: not a capture of this tool")
    out = [("missing", k, v["note"]) for k, v in doc["steps"].items() if v["result"] != "ok"]; at = lambda *p: os.path.join(folder, *p)
    for name, want in doc["files"].items():
        if hashlib.sha256(safe_extract.read_file(folder, name)).hexdigest() != want["sha256"]: raise ValueError(f"{name}: not the file that the Mac wrote")
    if "order/names.json" in doc["files"]:
        with open(at("order/names.json"), encoding="utf-8") as f: o = json.load(f)
        out.append(("same" if sorted(o["names"], key=lambda n: Z.order_key(n, o["case_sensitive"])) == o["names"] else "differs", "order/names.json", f"{len(o['names'])} names"))
    for name in sorted(doc["files"]):
        top = name.split("/")[0]
        if top == "ditto": out.append(verified(Z.verify, name, at(name)))
        elif top == "packages": out.append(verified(P.verify, name, at(name)))
        elif top == "archive": out += [("same" if same else "differs", name, note) for same, _, note in L.verify(at(name))]
        elif top in ("images", "signatures", "watch", "symbols"): out.append(("reference", name, f"{doc['files'][name]['size']} bytes"))
    for name in sorted({"/".join(n.split("/")[:2]) for n in doc["files"] if re.match("exports/[^/]+/export/", n)}): out += check_export(folder, name, sorted(n[len(name) + 8:] for n in doc["files"] if n.startswith(name + "/export/")))
    if "parity/suite.json" in doc["files"]:
        import mac_parity_regression as H
        with open(at("parity/suite.json"), encoding="utf-8") as f: fresh = json.load(f)
        with open(os.path.join(REPO, "evidence/mac-parity/xcode27.json"), encoding="utf-8") as f: pin = json.load(f)
        diffs = []; H._diff_values("cases", pin["cases"], fresh["cases"], diffs)
        out.append(("differs" if diffs else "same", "parity/suite.json", "; ".join(diffs)[:600].replace("inix=", "pin=") or f"the same observations as the pinned reference (Xcode {pin['toolchain']['build']}), now Xcode {fresh['toolchain']['build']}"))
    return out


def unpack(path, into):
    """The folder with oracle.json of a results file. Only plain files and directories below INTO are written."""
    with tarfile.open(path) as t:
        for m in t:
            p = os.path.normpath(m.name)
            if os.path.isabs(p) or p.split(os.sep)[0] == ".." or not m.isfile(): continue
            write(os.path.join(into, p), t.extractfile(m).read())
    return next((d for d, _, ns in os.walk(into) if "oracle.json" in ns), into)


def report(lines):
    for state, name, note in lines: print(f"{state:12} {name}: {note}")
    count = {s: sum(x[0] == s for x in lines) for s in ("same", "differs", "not covered", "reference", "missing")}
    print("byte comparison: " + ", ".join(f"{n} {s}" for s, n in count.items() if n)); return count


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); s = a.add_subparsers(dest="cmd", required=True)
    c = s.add_parser("capture"); c.add_argument("--out", required=True); c.add_argument("--team"); c.add_argument("--bundle-id", default="dev.inix.throwaway"); c.add_argument("--allow-provisioning-updates", action="store_true")
    s.add_parser("check").add_argument("path"); a = a.parse_args(argv)
    if a.cmd == "capture":
        lost = Capture(a.out, a.team, a.bundle_id, a.allow_provisioning_updates).run(); print()
        try: lines = check(a.out); write(os.path.join(a.out, "check.json"), json.dumps([dict(zip(("state", "file", "note"), x)) for x in lines], indent=1)); report(lines)
        except Exception as e: print(f"byte comparison: stopped here ({type(e).__name__}: {e}). The capture is complete, so `check` can run on Linux")
        return 1 if lost else 0
    tmp = tempfile.mkdtemp(prefix="inix-oracle-check-")
    try: return 1 if report(check(a.path if os.path.isdir(a.path) else unpack(a.path, tmp)))["differs"] else 0
    finally: shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__": sys.exit(main())
