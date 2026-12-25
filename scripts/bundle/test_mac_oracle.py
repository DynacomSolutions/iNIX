#!/usr/bin/env python3
"""Offline test of the two Mac scripts, scripts/ci/macos27_verify.sh and mac_oracle.py, with stand-ins for Apple's tools (fake_mac.py, mo-hoxru0). selftest124.py runs it.

  python3 -I test_mac_oracle.py [PART...]        the parts run side by side; BASH_UNDER_TEST=/path/to/bash-3.2 runs the shell script with the shell of a Mac

It proves the questions, the capture, the results file and the comparison. It does not prove Apple's bytes: the Mac does.
"""
import base64, contextlib, hashlib, io, json, os, plistlib, pty, re, select, shutil, subprocess, sys, tarfile, tempfile, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "signing"), os.path.join(HERE, "..", "ci")]
FAILS = []


def ok(name, good, detail=""):
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"\n     {detail}"), flush=True); good or FAILS.append(name)


class Mac:
    """The stand-ins on a PATH and an image with an app. Each part of each run has its own app name, so that no test sees or closes the app of another one."""
    def __init__(self, work, part):
        import fake_mac
        self.work, self.fake, self.app, self.count = work, os.path.join(work, "fake"), f"Demo {part} {work.rsplit('-', 1)[1]}", 0; bin_ = os.path.join(work, "bin"); os.makedirs(bin_); os.makedirs(self.fake); fake_mac.install(bin_)
        app = self.at(self.app + ".app"); os.makedirs(app + "/Contents/MacOS")
        with open(app + "/Contents/Info.plist", "wb") as f: plistlib.dump({"CFBundleExecutable": "demo", "CFBundleIdentifier": "dev.inix.demo"}, f)
        with open(app + "/Contents/MacOS/demo", "w") as f: f.write("#!/bin/sh\n/bin/sleep ${LIFE:-60} & trap 'kill $!; exit 0' TERM; wait\n")
        os.chmod(app + "/Contents/MacOS/demo", 0o755); self.image, self.zipped = self.at("My App.dmg"), self.at("My App.zip")
        with tarfile.open(self.image, "w") as t: t.add(app, os.path.basename(app))
        shutil.copy(self.image, os.path.join(self.fake, "app.dmg"))
        with zipfile.ZipFile(self.zipped, "w") as z:
            for n in ("Info.plist", "MacOS/demo"): z.write(os.path.join(app, "Contents", n), f"{self.app}.app/Contents/{n}")
        os.makedirs(self.at("home")); os.makedirs(self.at("tmp")); tempfile.tempdir = None
        os.environ.update(INIX_FAKE=self.fake, PATH=bin_ + os.pathsep + os.environ["PATH"], HOME=self.at("home"), TMPDIR=self.at("tmp") + "/")

    def at(self, *p): return os.path.join(self.work, *p)

    def scenario(self, **how):
        with open(os.path.join(self.fake, "scenario.json"), "w") as f: json.dump(dict(how, app=self.app), f)
        open(os.path.join(self.fake, "calls"), "w").close()

    def calls(self):
        with open(os.path.join(self.fake, "calls")) as f: return [json.loads(x) for x in f]

    def alive(self):
        import fake_mac
        return sum(f"/{self.app}.app/Contents/MacOS/demo" in c for _, c in fake_mac.processes())

    def out(self): self.count += 1; return self.at(f"results-{self.count}")

    def run(self, *args, keys=None):
        """(exit status, output) of the shell script. keys: [(text to wait for, what the user types)] gives it a terminal."""
        a = [os.environ.get("BASH_UNDER_TEST") or shutil.which("bash"), os.path.join(REPO, "scripts/ci/macos27_verify.sh"), *args]
        if keys is None: r = subprocess.run(a, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=100); return r.returncode, r.stdout.decode()
        mine, its = pty.openpty(); p = subprocess.Popen(a, stdin=its, stdout=its, stderr=its, start_new_session=True); os.close(its); out = b""; seen = 0; todo = list(keys); end = time.time() + 100
        while time.time() < end:
            if select.select([mine], [], [], 0.1)[0]:
                try: out += os.read(mine, 65536)
                except OSError: break  # Linux says so when the last user of the terminal is gone
            elif p.poll() is not None: break
            if todo and todo[0][0].encode() in out[seen:]: seen = len(out); os.write(mine, todo.pop(0)[1].encode())
        else: p.kill()
        os.close(mine); return p.wait(), out.decode()


def results(out):
    with tarfile.open(out + ".tar.gz") as t: return json.load(t.extractfile(os.path.basename(out) + "/gatekeeper.json"))


# ---------- the shell script ----------
def accepted(m):
    m.scenario(busy=True); out = m.out(); code, text = m.run("--app", m.image, "--no-capture", "--out", out, keys=[("click Open", ""), ("[y/n]", "\n"), ("[y/n]", "y\n")]); doc = results(out); used = m.calls(); joined = [" ".join(x) for x in used]
    ok("an accepted image: exit 0 and result pass", code == 0 and doc["result"] == "pass" and doc["apps"][0]["result"] == "pass", text); steps = {s["name"]: s for s in doc["apps"][0]["steps"]}
    ok("every question of the issue is asked", all(any(re.search(p, x) for x in joined) for p in (r"^spctl -a -vvv -t open --context context:primary-signature .*My App\.dmg$", r"^spctl -a -vvv -t exec .*Demo accepted \w+\.app$",
       r"^codesign --verify --deep --strict --verbose=2 .*Demo accepted \w+\.app$", r"^xcrun stapler validate .*My App\.dmg$", r"^open -n -a .*Demo accepted \w+\.app$")), "\n".join(joined))
    first = lambda start: next(i for i, x in enumerate(joined) if x.startswith(start))
    ok("the image and the app are marked as downloads before Gatekeeper sees them", first("xattr -w com.apple.quarantine 0083;") < first("spctl -a -vvv -t open") and first("xattr -w -r com.apple.quarantine 0083;") < first("spctl -a -vvv -t exec"), "\n".join(joined))
    ok("the start is recorded with windows and answer", "800x600" in steps["live launch"]["output"] and "sees the window: y" in steps["live launch"]["output"], str(steps["live launch"]))
    ok("quotes and backslashes survive in the JSON", 'Developer ID Application: "Example" \\ (EXAMPLE001)' in steps["app: signature"]["output"], str(steps["app: signature"]))
    ok("no private path is in the results", m.work not in json.dumps(doc), json.dumps(doc)[:900])
    ok("the app is closed, the busy volume is gone, the temporary folder too", m.alive() == 0 and [x[1:3] for x in used if x[:2] == ["hdiutil", "detach"]][-1] == ["detach", "-force"] and os.listdir(m.at("tmp")) == [], str(os.listdir(m.at("tmp"))))
    with open(m.image, "rb") as f, open(os.path.join(m.fake, "app.dmg"), "rb") as g: ok("the source file is untouched", f.read() == g.read())
    m.scenario(); out = m.out(); code, text = m.run("--app", m.zipped, "--app", m.at(m.app + ".app"), "--no-capture", "--out", out); doc = results(out)
    ok("a zip and an app folder, nobody at the terminal: pass", code == 0 and [x["file"] for x in doc["apps"]] == ["My App.zip", m.app + ".app"] and all("app: stapler validate" in [s["name"] for s in x["steps"]] for x in doc["apps"]) and m.alive() == 0, text)


def refused(m):
    failures(m, (("rejected by Gatekeeper", {"rejected": True}, ("--no-launch",), None, {"disk image: spctl", "app: spctl"}), ("no ticket", {"no_ticket": True}, ("--no-launch",), None, {"disk image: stapler validate"}),
                                          ("the user sees no window", {}, (), [("click Open", ""), ("[y/n]", "n\n")], {"live launch"}), ("the app ends by itself", {"life": 0.05}, (), None, {"live launch"})))


def silent(m):
    failures(m, (
                                          ("nobody there and no window", {"windows": ""}, (), None, {"live launch"}), ("the app never starts", {"no_start": True}, ("--wait", "20"), None, {"live launch"})))


def blocked(m):
    failures(m, (("the user gives up", {"question": 60}, (), [("Press Enter", "\n")], {"open", "live launch"}), ("nobody answers macOS", {"question": 60}, ("--wait", "1"), None, {"open", "live launch"}),
                 ("macOS does not open the app", {"open_error": True}, (), None, {"open", "live launch"})))


def failures(m, cases):
    for label, how, args, keys, wrong in cases:
        m.scenario(**how); out = m.out(); code, text = m.run("--app", m.image, "--no-capture", "--out", out, *args, keys=keys); doc = results(out)
        ok(f"{label}: exit 1, only {', '.join(sorted(wrong))} failed", code == 1 and doc["result"] == "fail" and {s["name"] for s in doc["apps"][0]["steps"] if s["kind"] == "must" and s["result"] == "fail"} == wrong and m.alive() == 0, f"{code} {text}")
        if "live launch" in wrong: ok(f"{label}: Gatekeeper's own log is kept", [s["output"] for s in doc["apps"][0]["steps"] if s["name"] == "syspolicyd log"] == [f"syspolicyd[1:2] GK evaluateScanResult: {m.app}.app rejected"], text)


def options(m):
    m.scenario(); code, text = m.run("--no-capture", "--no-launch"); made = os.listdir(m.at("home"))
    ok("without --app: both images from the history, results in the home folder", code == 0 and text.count("Lab.dmg\n") == 2 and len(made) == 2 and any(re.fullmatch(r"inix-macos27-\d{8}T\d{6}Z\.tar\.gz", x) for x in made), text)
    m.scenario(macos="26.5"); code, text = m.run("--app", m.zipped, "--no-capture", "--no-launch", "--out", m.out()); ok("another macOS: a note, not a failure", code == 0 and "does not run macOS 27" in text, text)
    for label, how, args in (("no history", {"shallow": True}, ("--no-capture",)), ("unknown option", {}, ("--apps", m.image)), ("missing value", {}, ("--app",)), ("missing file", {}, ("--app", "/none.dmg")), ("nothing to do", {}, ("--no-verify", "--no-capture")),
                             ("bad number", {}, ("--wait", "x"))):
        m.scenario(**how); code, text = m.run(*args); ok(f"refused, {label}: exit 2, nothing left behind", code == 2 and "macos27_verify: " in text and sorted(os.listdir(m.at("home"))) == sorted(made) and os.listdir(m.at("tmp")) == [], f"{code} {text}")
    os.makedirs(m.at("there")); m.scenario(); code, text = m.run("--app", m.image, "--out", m.at("there")); ok("refused, results folder exists: exit 2", code == 2 and os.listdir(m.at("there")) == [], text)
    probe = m.at("python")
    for status in (0, 1):
        with open(probe, "w") as f: f.write(f'#!/bin/sh\nmkdir -p "$5"; printf "%s\\n" "$@" >"$5/args"; exit {status}\n')
        os.chmod(probe, 0o755); m.scenario(python=probe); out = m.out(); code, text = m.run("--no-verify", "--team", "ABCDE12345", "--allow-provisioning-updates", "--out", out)
        with tarfile.open(out + ".tar.gz") as t: got = t.extractfile(os.path.basename(out) + "/oracle/args").read().decode().split("\n")[1:-1]
        ok(f"a capture that ends with {status}: its options, exit {status}", code == status and got == [os.path.join(REPO, "scripts/bundle/mac_oracle.py"), "capture", "--out", out + "/oracle", "--team", "ABCDE12345", "--allow-provisioning-updates"], f"{code} {got} {text}")
    m.scenario(no_xcode=True); code, text = m.run("--no-verify", "--out", m.out()); ok("no Xcode: said, exit 1", code == 1 and "install Xcode 27" in text, text)


# ---------- the capture and the comparison ----------
def tools(m):
    """mac_oracle with a keychain that holds two throwaway identities, and a function that captures."""
    import apple_codesign as C, ditto_zip as Z, fake_apple, mac_oracle as M, mac_parity_regression as H
    lib = os.path.join(m.fake, "toolchain/usr/lib/swift-5.0/iphoneos"); os.makedirs(lib)
    for n, size in (("libswiftBig.dylib", 60000), ("libswiftSmall.dylib", 20000)):
        with open(os.path.join(lib, n), "wb") as f: f.write(C.linked_image(filetype=6, size=size, install_name="@rpath/" + n))
    F = fake_apple.FakeAppleService(m.at("ca")); phone = "00008110-000000000000001E"; F.register_device(phone, "Phone"); os.environ["INIX_ORACLE_PW"] = "inix-oracle"; ids, certs = [], []; profiles = m.at("profiles"); os.makedirs(profiles)
    with open(m.at("pw"), "w") as f: f.write("inix-oracle")
    for kind, forms in (("distribution", ([], [phone])), ("development", ([phone],))):
        n, pem = F.new_identity(kind, "Example"); F.export_p12(n, m.at(kind + ".p12"), "INIX_ORACLE_PW", legacy=True); ids += ["--identity", f"{m.at(kind + '.p12')}={m.at('pw')}"]
        with open(pem) as f: certs.append(f.read())
        for i, devices in enumerate(forms): shutil.copy(F.download_profile("dev.inix.throwaway", kind, pem, name=f"Example {kind} {i}", udids=devices), os.path.join(profiles, f"{kind}{i}.mobileprovision"))
    with open(os.path.join(m.fake, "signing.json"), "w") as f: json.dump(ids + ["--profiles", profiles, "--apple-root", F.root], f)
    der = [base64.b64decode(re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END", p, re.S)[1]) for p in certs]
    with open(os.path.join(m.fake, "identities"), "w") as f: f.write("".join(f'  {i}) {hashlib.sha1(d).hexdigest().upper()} "{C.common_name(d).decode()}"\n' for i, d in enumerate(der, 1)) + f"     {len(der)} valid identities found\n")
    with open(F.root) as f: root = f.read()
    with open(os.path.join(m.fake, "certificates"), "w") as f: f.write("\n".join(certs) + root)
    with open(os.path.join(REPO, "evidence/mac-parity/xcode27.json")) as f: pin = json.load(f)
    M.listing = lambda d: sorted(os.listdir(d), key=lambda n: Z.order_key(n, True)); H.run_suite = lambda *_: json.loads(json.dumps(pin["cases"])); H._mac_toolchain = lambda: pin["toolchain"]
    def capture(name, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): c = M.Capture(m.at(name), **kw); lost = c.run()
        return c, lost, buf.getvalue()
    return M, F.TEAM, capture


def captured(m):
    M, team, capture = tools(m); m.scenario(); c, lost, text = capture("oracle"); folder = c.out
    ok("every step of the capture ran", lost == [], text); ok("the only team in the keychain signs", c.team == team and M.teams(c.sh) == {team: [f"Apple Distribution: Example ({team})", f"Apple Development: Example ({team})"]}, str(M.teams(c.sh)))
    with open(os.path.join(folder, "oracle.json")) as f: raw = f.read()
    ok("no home, temporary or checkout path is in oracle.json", not any(x in raw for x in (m.at("home"), m.at("tmp"), folder, REPO)), str([raw[raw.find(x) - 90:raw.find(x) + 90] for x in (m.at("home"), m.at("tmp"), folder, REPO) if x in raw]))
    ok("Xcode's log of an export is kept", os.path.isfile(os.path.join(folder, "exports/store/logs/IDEDistribution.standard.log"))); ok("the temporary folder is gone", not os.path.exists(c.work))
    lines = M.check(folder); state = {n: s for s, n, _ in lines}; bad = [x for x in lines if x[0] in ("differs", "missing")]; ok("nothing differs", bad == [], str(bad)[:1500])
    want = {"order/names.json": "same", "ditto/empty.zip": "same", "ditto/after-2038.zip": "same", "ditto/sequester.zip": "same", "packages/many-productbuild.pkg": "same", "images/hfs-udzo.dmg": "reference", "images/background.tiff": "reference", "watch/watch": "reference", "symbols/library/A.symbols": "reference",
            **{"archive/" + p: "same" for p in M.PLISTS}, "exports/store-plain/Throwaway.ipa": "same", "exports/store-plain/DistributionSummary.plist": "same", "exports/store-extras/Throwaway.ipa": "same", "exports/store-extras-internal/Throwaway.ipa": "same", "archive/extras-Info.plist": "same",
            "exports/debugging/Throwaway.ipa": "same", "exports/debugging/ExportOptions.plist": "same", "exports/debugging-extras/DistributionSummary.plist": "same", "exports/debugging-extras-thin/Apps/Throwaway.ipa": "same",
            "exports/release-testing/manifest.plist": "same", "exports/store/Throwaway.ipa": "not covered", "exports/store/DistributionSummary.plist": "not covered", "exports/store/ExportOptions.plist": "same", "parity/suite.json": "same"}
    ok("each file has its state", {k: state.get(k) for k in want} == want, str({k: (state.get(k), v) for k, v in want.items() if state.get(k) != v}) + "\n" + "\n".join(map(str, lines)))
    tar = m.at("results.tar.gz")  # nothing in a results file can write elsewhere
    with tarfile.open(tar, "w:gz") as t:
        t.add(folder, "inix/oracle")
        for n in ("../escaped", "/" + m.at("escaped")): i = tarfile.TarInfo(n); i.size = 1; t.addfile(i, io.BytesIO(b"x"))
        i = tarfile.TarInfo("inix/link"); i.type = tarfile.SYMTYPE; i.linkname = m.work; t.addfile(i)
    into = m.at("into", "x"); found = M.unpack(tar, into)
    ok("a results file is unpacked inside its folder only", M.check(found) == lines and not os.path.exists(m.at("into", "escaped")) and not os.path.exists(m.at("escaped")) and not os.path.lexists(os.path.join(into, "inix/link")))


def damaged(m):
    M, _, capture = tools(m); M.EXPORTS = {"store-plain": M.EXPORTS["store-plain"]}; M.DITTO = {k: M.DITTO[k] for k in ("empty", "links")}; m.scenario(); c, lost, text = capture("oracle"); ok("a small capture ran", lost == [], text)
    with open(os.path.join(c.out, "oracle.json")) as f: raw = f.read()
    def damage(name, at, rehash=True):
        d = m.at("damaged"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(c.out, d); p = os.path.join(d, name)
        with open(p, "rb") as f: b = bytearray(f.read())
        b[at(b)] ^= 1
        with open(p, "wb") as f: f.write(b)
        if rehash:
            fresh = json.loads(raw); fresh["files"][name]["sha256"] = hashlib.sha256(b).hexdigest()
            with open(os.path.join(d, "oracle.json"), "w") as f: json.dump(fresh, f)
        return {n: s for s, n, _ in M.check(d)}
    export = "exports/store-plain/export/"
    for what, name, at, line in (("a changed time in a zip", "ditto/empty.zip", lambda b: b.index(b"UX") + 4, None), ("a changed byte in a package", "packages/plain-pkgbuild.pkg", lambda b: len(b) - 5, None), ("a changed byte in the app's Info.plist", "archive/" + M.PLISTS[1], lambda b: b.index(b"CFBundleVersion"), None), ("a changed byte in the dSYM's Info.plist", "archive/" + M.PLISTS[2], lambda b: b.index(b"\t\t<key>CFBundleVersion"), None),
                                 ("a changed time in an export", export + "Throwaway.ipa", lambda b: b.rindex(b"UX") + 6, "exports/store-plain/Throwaway.ipa"), ("a changed option", export + "ExportOptions.plist", lambda b: b.index(b"app-store"), "exports/store-plain/ExportOptions.plist"),
                                 ("a changed name in the summary", export + "DistributionSummary.plist", lambda b: b.index(b"Throwaway"), "exports/store-plain/DistributionSummary.plist")):
        states = damage(name, at); ok(f"{what} is seen, and nothing else", states[line or name] == "differs" and [s for s in states.values()].count("differs") == 1, str(states))
    try: damage("ditto/empty.zip", lambda b: 40, rehash=False); seen = ""
    except ValueError as e: seen = str(e)
    ok("a file that is not the captured one stops the check", "not the file that the Mac wrote" in seen, seen)
    # a results file of somebody else: `check` writes and reads nothing outside its own folders
    import export681 as R
    jail, out = m.at("jail"), m.at("jail", "outside"); os.makedirs(out); app = "Payload/A.app"; secret = os.path.join(jail, "secret")
    with open(secret, "wb") as f: f.write(b"of this host")
    def foreign(ipa=None, name=None):
        """The exit code and the text of `check RESULTS.tar.gz`, with the .ipa IPA, or with NAME in the list of files."""
        d = m.at("foreign"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(c.out, d); doc = json.loads(raw); keep = os.environ.get("INIX_TEST_TMPDIR"); said = io.StringIO()
        if name: doc["files"][name] = {"sha256": hashlib.sha256(b"of this host").hexdigest(), "size": 12}
        if ipa:
            with open(os.path.join(d, export + "Throwaway.ipa"), "wb") as f: f.write(ipa)
            doc["files"][export + "Throwaway.ipa"]["sha256"] = hashlib.sha256(ipa).hexdigest()
        with open(os.path.join(d, "oracle.json"), "w") as f: json.dump(doc, f)
        with tarfile.open(m.at("foreign.tar.gz"), "w:gz") as t: t.add(d, "oracle")
        os.environ["INIX_TEST_TMPDIR"] = jail  # replay() makes its folder there
        try:
            with contextlib.redirect_stdout(said): code = M.main(["check", m.at("foreign.tar.gz")])
        except ValueError as e: code = str(e)
        finally: os.environ.pop("INIX_TEST_TMPDIR"); os.environ.update({"INIX_TEST_TMPDIR": keep} if keep else {})
        return code, said.getvalue()
    for what, more, why in (("a name with ..", [(app + "/../../../../../outside/pwned", 0o100644, b"x")], "unsafe path"), ("a file below a link", [(app + "/in", 0o120755, os.fsencode(out)), (app + "/in/pwned", 0o100644, b"x")], "both a symlink and another entry")):
        code, text = foreign(ipa=R.odd_ipa(more)); line = next((x for x in text.split("\n") if "Throwaway.ipa" in x), ""); left = os.listdir(out), sorted(os.listdir(jail))
        ok(f"an .ipa with {what} in a results file: it differs, and nothing outside is written", code == 1 and line.startswith("differs") and why in line and left == ([], ["outside", "secret"]), f"{code} {line} {left}")
    for name in (secret, "../" * 40 + secret.lstrip("/")):
        code, text = foreign(name=name); ok(f"a file {'with an absolute name' if name == secret else 'named with ..'} in the list of a results file is not read", "is not a regular file of the archive" in str(code), f"{code} {text}")


def lost(m):
    M, team, capture = tools(m); exports = {"exports/" + n for n in M.EXPORTS}; m.scenario(no_profiles=True); c, gone, text = capture("no-profiles"); lines = M.check(c.out)
    ok("missing profiles: every export is named with the way out", set(gone) == exports and all("--allow-provisioning-updates" in note for s, _, note in lines if s == "missing"), text)
    with open(os.path.join(m.fake, "identities"), "w") as f: f.write("     0 valid identities found\n")
    m.scenario(); c, gone, text = capture("nobody"); ok("no identity: the exports are skipped, the rest is captured", set(gone) == exports and "no team was chosen" in text and "symbols/app.macho" in str(M.check(c.out)), text)
    M.EXPORTS = {k: v for k, v in M.EXPORTS.items() if k in ("store-plain", "debugging", "release-testing")}; m.scenario(no_profiles=True, no_devices=True); c, gone, text = capture("no-device", team=team, updates=True); lines = {n: (s, note) for s, n, note in M.check(c.out)}
    ok("with permission the exports run; a team without a device makes the App Store ones, and that is a whole capture", gone == [] and lines["exports/store-plain/Throwaway.ipa"][0] == "same" and lines["exports/debugging"] == lines["exports/release-testing"] == ("missing", M.NO_DEVICE)
       and sum(x[:2] == ["xcodebuild", "-exportArchive"] for x in m.calls()) == 2, text)


PARTS = (accepted, refused, silent, blocked, options, captured, damaged, lost)


def main(names):
    if len(names) == 1:
        work = os.path.realpath(tempfile.mkdtemp(prefix="inix-mac-test-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)); start = time.time()
        try: next(p for p in PARTS if p.__name__ == names[0])(Mac(work, names[0]))
        finally: shutil.rmtree(work, ignore_errors=True)
        print(f"{names[0]}: {len(FAILS)} failed, {time.time() - start:.0f} s"); return 1 if FAILS else 0
    jobs = [subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), n], stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for n in names or [p.__name__ for p in PARTS]]
    for j in jobs: sys.stdout.write(j.communicate()[0].decode())
    bad = sum(j.returncode != 0 for j in jobs); print(f"{len(jobs)} parts, {bad} failed"); return 1 if bad else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
