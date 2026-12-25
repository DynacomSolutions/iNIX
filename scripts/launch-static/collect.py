#!/usr/bin/env python3
"""INIX-593: regenerate the gate inputs in docs/research/artifacts/inix-593/ from built apps and the SDK trees (no Mac, no network, no download).

  collect.py --work DIR --downloads DIR --logs DIR --prov DIR --out DIR

--work holds the nine scaffold work folders f-* of the identity-signed builds (inputs of scripts/signing/pack_identity.py, branch inix-573); --logs the x26.json and x27.json launch tables
printed by scripts/install/launch_identity.py in run 41098822407. Writes facts/*.json (one per app), sdk/*.json (the SDK answers each host lane needs), launch-573-xcode2{6,7}.json
(the raw records, trimmed and without temporary paths) and gate.json (every evidence case with its expected static rules, or the reason it is not statically detectable).
--prov holds the IPAs of scripts/launch-static/provisioned.sh (INIX-607). An app that is no longer under --work or --prov keeps its committed facts file.
"""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import check, tbd  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
# facts name -> path below --work (scaffold builds; identity signed as in the launch run) or the repository (committed artefacts)
BUILT = {"ios_lab-sim": "f-ios/out/simulator/signed/IOSLab.app-id", "ios_lab-device": "f-ios/out/device/signed/IOSLab.app-id", "ios_extensions-sim": "f-ext/out/simulator/signed-id/IOSExt.app",
         "ios_extensions-device": "f-ext/out/device/signed-id/IOSExt.app", "tvos_lab-sim": "f-tv/out/simulator/signed/TVLab.app-id", "tvos_lab-device": "f-tv/out/device/signed/TVLab.app-id",
         "visionos_lab-sim": "f-vis/out/simulator/signed/VisionLab.app-id", "watch_companion-sim": "f-wc/signed/sim-independent/CompanionPhone.app-id", "macos_lab": "f-mac/out/signed-id/MacLab.app",
         "ui_probes-sim": "f-ui/out/signed/swiftui-prog-iossimulator.app-id", "ui_probes-mac": "f-ui/out/signed/swiftui-prog-macos.app-id",
         "persist_net-sim": "f-pn/out/bundles/filemanager-iossimulator/signed/Probe.app-id", "persist_net-mac": "f-pn/out/bundles/filemanager-macos/signed/Probe.app-id",
         "media_hw_probes-sim": "f-mh/out/coregraphics-iossimulator-signed/CoreGraphicsProbe.app-id", "media_hw_probes-mac": "f-mh/out/coregraphics-macos-signed/CoreGraphicsProbe.app-id"}
ART = "examples/runtime-artefacts/"
COMMITTED = {"a-ioslab": ART + "IOSLab-iphonesimulator-arm64.zip", "a-ioslab-min27": ART + "IOSLab-iphonesimulator-arm64-min27.zip", "a-tvlab": ART + "TVLab-appletvsimulator-arm64.zip",
             "a-tvlab-min27": ART + "TVLab-appletvsimulator-arm64-min27.zip",
             "a-watchlab": ART + "WatchLab-watchsimulator-arm64.zip", "a-maclab": ART + "MacLab-macos-universal.zip", "a-multiapp": ART + "MultiApp-iphonesimulator-arm64.zip",
             **{f"a-catalyst-{k}": ART + f"CatalystLab-maccatalyst-{k}.zip" for k in ("adhoc", "adhoc-min26", "adhoc-min26-idiom-mac", "devid-notarised", "devid-notarised-min26")}}
SDKDIR = {"ios": ("iPhoneSimulator", "iPhoneSimulator"), "tvos": ("AppleTVSimulator", "AppleTVSimulator"), "watchos": ("WatchSimulator", "WatchSimulator"), "xros": ("XRSimulator", "XRSimulator")}
LANES = {f"{p}-sim-{x}": (f"xcode-{'26' if x == '26.0' else '27.0'}-cirrus", d) for x in ("26.0", "27.0") for p, (d, _) in SDKDIR.items()}
# INIX-607: each macOS host version reads its own SDK. 26.5 is the .tbd tree of Xcode 26.5 (Cirrus tag 26.5, scripts/launch-static/macos_sdk.py); 26.0 is Xcode 26.0's.
LANES["macos-26.0"] = ("xcode-26-cirrus", "MacOSX")
LANES["macos-26.5"] = ("xcode-26.5-cirrus", "MacOSX")
# INIX-607: the provisioned device build (scripts/launch-static/provisioned.sh) against the iPhoneOS 27.1 SDK of the stable pin
LANES["ios-27.1"] = ("xcode-27-cirrus", "iPhoneOS")
PROV = {"prov-store": "real-store.ipa", "prov-devcert": "devcert.ipa", "prov-wrongteam": "wrongteam.ipa"}
NODEVICE = ("no device run: the owner rule is simulators, not devices, and the team has no registered device (8.INIX-263), so no development profile exists; "
            "static prediction asserted")
RUN = "run 41098822407 (11.INIX-573, PR #594)"


# Launch failures in committed evidence whose app is not committed (covered by a self-test fixture of the same rule), or whose cause no static reading can show.
DOCUMENTED = [
    {"id": "inix-206-pac-macos-v0", "evidence": "docs/research/inix-206-arm64e-pac.md section 3", "observed": "killed, rc 137: lld-linked arm64e macOS executable, cpusubtype 0x80000002",
     "rule": "arm64e.abi", "self_test": "e(abi=0)"},
    {"id": "inix-206-arm64e-sim", "evidence": "docs/research/inix-206-arm64e-pac.md section 3", "observed": "simctl spawn of any arm64e simulator executable: rc 111", "rule": "arm64e.sim", "self_test": "esim"},
    {"id": "inix-429-bind-opcode", "evidence": "docs/research/inix-429-ptrauth-abi-version.md section 1", "observed": "dyld: bad bind opcode 0x00 (arm64e at minimum OS 11, no chained fixups)",
     "rule": "arm64e.fixups", "self_test": "e(abi=1, chained=False)"},
    {"id": "inix-245-x86-sim", "evidence": "docs/research/inix-245-vm-runtime-sim.md", "observed": "x86_64 iOS simulator binary: could not use 'dyld_sim', exit 134", "rule": "load.arch", "self_test": "x86sim"},
    {"id": "inix-508-adhoc-restricted", "evidence": "docs/research/inix-508-rcodesign-restricted-entitlements.md section 1 (run 40748417053)", "observed": "AMFI -424, xpcproxy killed, exit 137",
     "rule": "amfi.adhoc-restricted", "self_test": "adhocr"},
    {"id": "inix-424-sim-entitlements", "evidence": "docs/research/inix-424-launch-and-watchos.md section 2", "observed": "LaunchdSimError 162 on iOS 26.0 for any signature with entitlements",
     "rule": "amfi.sim-entitlements", "self_test": "siments"},
    {"id": "inix-537-multikit", "evidence": "docs/research/inix-537-corpus-builds.md (run 40896548402)", "observed": "dyld: Library not loaded: /Library/Frameworks/MultiKit.framework/MultiKit",
     "rule": "load.dylib", "self_test": "nolib"},
    {"id": "inix-537-no-scene", "evidence": "docs/research/inix-537-corpus-builds.md (run 40909277049)", "observed": "the app exited at once on iOS 27.0, no crash report: no UIScene lifecycle",
     "rule": "lifecycle.no-scene", "self_test": "scene"},
    {"id": "inix-526-xcode-27-on-26", "evidence": "docs/research/inix-526-catalyst-app.md section 5 (run 40839333290)", "observed": "Xcode-built 27.0 Catalyst apps on macOS 26.5: Symbol not found: _UIFontTextStyleBody",
     "rule": "load.symbol", "self_test": "nosym"},
    {"id": "inix-117-asan-moved", "evidence": "docs/research/inix-117-vm-runtime.md", "observed": "dyld: Library not loaded: @rpath/libclang_rt.asan_osx_dynamic.dylib (binary copied away)", "rule": "load.dylib", "self_test": "rpath3"},
    {"id": "inix-396-visionos", "evidence": "docs/research/inix-573-identity-launch.md (PR #594), 10.INIX-396, 10.INIX-485", "observed": "no visionOS simulator launches an app on the VMs (SurfBoard, backboardd PHASE audio abort), a stock app included",
     "undetectable": "a fault of the simulator host, not of the app: the same failure with Apple's own apps"},
    {"id": "inix-533-mesh", "evidence": "docs/research/inix-533-metal-runtime-load.md", "observed": "segfault in drawMeshThreadgroups on the macOS VM, Xcode's own library too",
     "undetectable": "a limit of the paravirtual GPU at draw time; the library is byte-equal to Xcode's"},
    {"id": "inix-533-argument-buffers", "evidence": "docs/research/inix-533-metal-runtime-load.md", "observed": "makeArgumentEncoder traps (argument buffers tier 1)", "undetectable": "a GPU capability of the host, read only at run time"},
    {"id": "inix-429-swift-arm64e", "evidence": "docs/research/inix-429-ptrauth-abi-version.md", "observed": "Swift arm64e fixtures: bus error, rc 138, with Apple ld and with lld",
     "undetectable": "wrong pointer authentication in generated code: load commands, imports and signature are valid; only executing the code shows it"},
    {"id": "inix-258-harness", "evidence": "docs/research/inix-258-ios27-runtime.md (run 40652298765)", "observed": "tvOS and watchOS 27.0 lifecycle fail",
     "undetectable": "a harness bug (pid read from a CoreSimulator warning line); the same artefacts passed in run 40657526030"},
    {"id": "inix-495-macos-uitest", "evidence": "docs/research/inix-495-uitest-runners.md", "observed": "macOS XCUITest: the runner launches the app but activation never completes",
     "undetectable": "a property of the runner's GUI session (no foreground session, 10.INIX-507), not of the bundle"},
]


def lane_of(t):
    if t["kind"] == "macos": return f"macos-{t['os']}"
    if t["kind"] in check.DEVICE: return f"{t['kind']}-{t['os']}"
    return f"{t['kind'].replace('-sim', '')}-sim-{t['os']}"


def trim(rec):
    """One launch_identity.py record without temporary paths, logs or signatures."""
    s = rec.get("steps", {}); out = {"case": rec["case"], "kind": rec.get("kind")}
    if rec.get("expect"): out["expect"] = rec["expect"]
    if rec.get("refused"): out["refused"] = rec["refused"]; return out
    clean = lambda t: re.sub(r"/[^ ]*/(temp\.[A-Za-z0-9]+/extracted|inix\d+-[a-z0-9_]+)", "$TMP", t or "")[-260:]
    if "install" in s: out["install_exit"] = s["install"]["exit"]; out["install_output"] = clean(s["install"].get("output"))
    if "launch" in s:
        l = s["launch"]; out["launch_exit"] = l.get("exit"); out["alive"] = bool(l.get("alive_after_3s") or l.get("alive_after_5s"))
        for k in ("signal", "stderr", "output"):
            if l.get(k): out[k] = clean(l[k])
        if l.get("spawn"): out["spawn_exit"] = l["spawn"].get("exit"); out["spawn_output"] = clean(l["spawn"].get("output"))
    amfi = [clean(x) for x in (rec.get("logs") or []) if isinstance(x, str) and re.search(r"[Pp]rofile|bailing out|-413", x)] if isinstance(rec.get("logs"), list) else []
    if amfi: out["amfi_log"] = amfi[:4]
    return out


def cases():
    out = []
    def add(i, facts, kind, os_, observed, evidence, expect=None, undetectable=None, record=None, detail="", predict=None, **tg):
        t = {"kind": kind, "os": os_, **tg}
        c = {"id": i, "evidence": evidence, "facts": f"facts/{facts}.json", "slice": f"sdk/{lane_of(t)}.json", "target": t, "observed": observed, "detail": detail}
        if expect: c["expect"] = expect
        if undetectable: c["undetectable"] = undetectable
        if record: c["record"] = record
        if predict is not None: c["predict"] = predict
        out.append(c)
    for x, f in (("26.0", "launch-573-xcode26.json"), ("27.0", "launch-573-xcode27.json")):
        x27 = x == "27.0"; tag = "x27" if x27 else "x26"; ev = RUN + (" Xcode 27.0" if x27 else " Xcode 26.0")
        new = ["plist.minos", "load.minos"]
        pair = lambda name, facts, kind, rec: add(f"{tag}-{name}-sim", facts, kind, x, *( ("launched", ev) if x27 else ("install-refused", ev, new) ), record=[f, rec])
        pair("ios_lab", "ios_lab-sim", "ios-sim", "ios_lab")
        add(f"{tag}-ios_lab-device", "ios_lab-device", "ios-sim", x, "install-refused", ev, ["load.platform"], record=[f, "ios_lab:ios"], detail="device build on a simulator")
        add(f"{tag}-ios_extensions-sim", "ios_extensions-sim", "ios-sim", x, "install-refused", ev, ["plist.appex-display-name"] if x27 else new, record=[f, "ios_extensions"])
        add(f"{tag}-ios_extensions-device", "ios_extensions-device", "ios-sim", x, "install-refused", ev, ["load.platform", "plist.appex-display-name"] if x27 else ["load.platform"], record=[f, "ios_extensions:ios"], detail="device build on a simulator")
        add(f"{tag}-watch_companion-ios", "watch_companion-sim", "ios-sim", x, "launched", ev, record=[f, "watch_companion|ios"])
        add(f"{tag}-watch_companion-watch", "watch_companion-sim", "watchos-sim", x, "launched", ev, record=[f, "watch_companion|watch"], component="Watch/CompanionWatch.app")
        add(f"{tag}-ui_probes-sim", "ui_probes-sim", "ios-sim", x, "launched", ev, record=[f, "ui_probes"])
        add(f"{tag}-persist_net-sim", "persist_net-sim", "ios-sim", x, "launch-failed", ev, ["amfi.sim-entitlements"], record=[f, "persist_net"], detail="simulator spawn 163, Security policy issue")
        add(f"{tag}-media_hw_probes-sim", "media_hw_probes-sim", "ios-sim", x, "exited", ev, ["lifecycle.no-runloop"], record=[f, "media_hw_probes"], detail="launched, not alive after 3 s")
        pair("tvos_lab", "tvos_lab-sim", "tvos-sim", "tvos_lab")
        add(f"{tag}-tvos_lab-device", "tvos_lab-device", "tvos-sim", x, "install-refused", ev, ["load.platform"], record=[f, "tvos_lab:tvos"], detail="device build on a simulator")
        add(f"{tag}-macos_lab-mac", "macos_lab", "macos", "26.5", "launch-failed", ev, ["load.dylib"], record=[f, "macos_lab:mac"], detail="SIGABRT: DiskImageKit, built for macOS 27.0", mode="exec")
        add(f"{tag}-ui_probes-mac", "ui_probes-mac", "macos", "26.5", "launched", ev, record=[f, "ui_probes:mac"], mode="exec")
        add(f"{tag}-persist_net-mac", "persist_net-mac", "macos", "26.5", "launch-failed", ev, ["amfi.no-profile"], record=[f, "persist_net:mac"], detail="SIGKILL, AMFI -413 No matching profile found", mode="exec")
        add(f"{tag}-media_hw_probes-mac", "media_hw_probes-mac", "macos", "26.5", "exited", ev, ["lifecycle.no-runloop"], record=[f, "media_hw_probes:mac"], detail="exit 0 at once", mode="exec")
        add(f"{tag}-visionos_lab", "visionos_lab-sim", "xros-sim", x, "not-run", ev, undetectable="no visionOS simulator launches any app on these VMs, a stock app included (SurfBoard, 10.INIX-396): the host, not the app", record=[f, "visionos_lab:vision"])
    R408 = "docs/research/artifacts/inix-408-mac-results.json (macOS 26.0, Xcode 26.0)"
    add("a-ioslab-26", "a-ioslab", "ios-sim", "26.0", "launched", R408 + " ios-sim-lifecycle-api")
    add("a-tvlab-26", "a-tvlab", "tvos-sim", "26.0", "launched", R408 + " tvos-sim-lifecycle-api")
    add("a-watchlab-26", "a-watchlab", "watchos-sim", "26.0", "launched", R408 + " watchos-sim-lifecycle-api")
    add("a-maclab-26", "a-maclab", "macos", "26.0", "launched", R408 + " macos-native-lifecycle-api", mode="exec", sip=False)
    add("a-ioslab-min27-27", "a-ioslab-min27", "ios-sim", "27.0", "launched", "docs/research/artifacts/inix-258-sim-results.json run 40652298765 ios27-sim-lifecycle-api")
    R258 = "docs/research/inix-258-ios27-runtime.md run 40657526030 (the failures of run 40652298765 were a harness bug, see documented)"
    add("a-tvlab-min27-27", "a-tvlab-min27", "tvos-sim", "27.0", "launched", R258 + " tvos27-sim-lifecycle-api")
    add("a-watchlab-27", "a-watchlab", "watchos-sim", "27.0", "launched", R258 + " watchos27-sim-lifecycle-api")
    add("a-multiapp-27", "a-multiapp", "ios-sim", "27.0", "launched", "docs/research/inix-537-corpus-builds.md run 40920561938 ios27-sim-multiapp-537")
    R526 = "docs/research/inix-526-catalyst-app.md section 5 (macOS 26.5)"
    for k, min27 in (("adhoc", True), ("adhoc-min26", False), ("adhoc-min26-idiom-mac", False), ("devid-notarised", True), ("devid-notarised-min26", False)):
        add(f"a-catalyst-{k}-exec", f"a-catalyst-{k}", "macos", "26.5", "launched", R526 + " direct exec, alive after 8 s", mode="exec")
        if min27: add(f"a-catalyst-{k}-open", f"a-catalyst-{k}", "macos", "26.5", "launch-failed", R526 + " open: LaunchServices -10825", ["plist.minos"], mode="launchservices", detail="LaunchServices -10825")
        else: add(f"a-catalyst-{k}-open", f"a-catalyst-{k}", "macos", "26.5", "launched", R526 + " open: alive", mode="launchservices")
    # INIX-607: a real provisioned build (Dynacom team, dev.inix.throwaway, App Store profile) and two re-signings of it that break the profile and the team
    EP = "docs/research/inix-607-launch-static-2.md section 3 (scripts/launch-static/provisioned.sh)"
    add("prov-store-ios", "prov-store", "ios", "27.1", "not-run", EP + ": Apple Distribution certificate and its App Store profile",
        undetectable=NODEVICE, predict=["lifecycle.no-runloop"])
    add("prov-devcert-ios", "prov-devcert", "ios", "27.1", "not-run", EP + ": re-signed with the Apple Development certificate, same App Store profile",
        undetectable=NODEVICE, predict=["amfi.profile", "lifecycle.no-runloop"])
    add("prov-wrongteam-ios", "prov-wrongteam", "ios", "27.1", "not-run", EP + ": Apple Distribution certificate, entitlements naming another team",
        undetectable=NODEVICE, predict=["amfi.profile", "amfi.team", "lifecycle.no-runloop"])
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--work", required=True); ap.add_argument("--downloads", required=True); ap.add_argument("--logs", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--prov", required=True, help="folder with the IPAs of scripts/launch-static/provisioned.sh")
    a = ap.parse_args()
    os.makedirs(a.out + "/facts", exist_ok=True); os.makedirs(a.out + "/sdk", exist_ok=True)
    for tag, src in (("xcode26", "x26.json"), ("xcode27", "x27.json")):
        d = json.load(open(os.path.join(a.logs, src)))
        recs = []
        for r in d["cases"]:
            x = trim(r)
            if r["case"] == "watch_companion": x["case"] = "watch_companion|" + r["kind"]
            recs.append(x)
        json.dump({"source": RUN, "host": d["host"], "xcode": d["xcode"], "runtimes": {k: v.get("runtime") for k, v in d["kinds"].items()}, "cases": recs}, open(f"{a.out}/launch-573-{tag}.json", "w"), indent=1, sort_keys=True)
    cs = cases()
    F = {}
    for name, rel in {**{k: os.path.join(a.work, v) for k, v in BUILT.items()}, **{k: os.path.join(REPO, v) for k, v in COMMITTED.items()},
                      **{k: os.path.join(a.prov, v) for k, v in PROV.items()}}.items():
        if not any(c["facts"] == f"facts/{name}.json" for c in cs) and not name.endswith("-device"): continue
        old = f"{a.out}/facts/{name}.json"
        if not os.path.exists(rel) and os.path.exists(old):   # INIX-607: a build no longer on disk keeps its committed facts (facts are a pure function of the bundle)
            F[name] = json.load(open(old)); print(name, "reused"); continue
        f = check.facts(rel, name)
        for sl in f["machos"].values():
            for m in sl: m.pop("segments", None)
        F[name] = f; json.dump(f, open(old, "w"), indent=0, sort_keys=True); print(name, len(f["machos"]))
    for lane, (x, d) in LANES.items():
        use = [c for c in cs if c["slice"] == f"sdk/{lane}.json"]
        if not use: continue
        root = os.path.join(a.downloads, x, "sdks", f"{d}.platform/Developer/SDKs/{d}.sdk")
        fs = [F[os.path.basename(c["facts"])[:-5]] for c in use]
        rec = tbd.Recorder(tbd.Sdk(root), f"{x} {d}", check.wanted(fs))
        for c in use: check.evaluate(F[os.path.basename(c["facts"])[:-5]], rec, c["target"])
        json.dump(rec.dump(), open(f"{a.out}/sdk/{lane}.json", "w"), indent=0, sort_keys=True); print(lane, len(rec.libs))
    lanes = {k: f"{x}/sdks/{d}.platform/Developer/SDKs/{d}.sdk" for k, (x, d) in LANES.items() if any(c["slice"] == f"sdk/{k}.json" for c in cs)}
    json.dump({"schema": "inix-593-gate-cases-v1", "launch_records": ["launch-573-xcode26.json", "launch-573-xcode27.json"], "lanes": lanes, "cases": cs, "documented": DOCUMENTED},
              open(f"{a.out}/gate.json", "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
