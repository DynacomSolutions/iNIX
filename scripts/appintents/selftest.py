#!/usr/bin/env python3
"""Offline self-test for the Metadata.appintents stand-in and checker (INIX-139): no SDK, no Swift, no network.

  python3 -I scripts/appintents/selftest.py
Runs appintentsmeta.py on Xcode 27.0's own .swiftconstvalues (fixtures/min) and requires extract.actionsdata and version.json byte-identical to what
Xcode's appintentsmetadataprocessor wrote, then runs check.py on it and on mutants, each of which must be rejected for the named reason.
"""
import json, os, plistlib, re, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from check import check
F = f"{HERE}/fixtures/min"; T = tempfile.mkdtemp(prefix="inix139-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
try:
    args = open(f"{F}/args").read().split()
    subprocess.run([sys.executable, "-I", f"{HERE}/appintentsmeta.py", *args, "--platform-family", "none", "--output", f"{T}/app", "--const-values", f"{F}/IntentFixture.swiftconstvalues"],
                   check=True, capture_output=True)
    for n in ("extract.actionsdata", "version.json"):
        assert open(f"{T}/app/Metadata.appintents/{n}", "rb").read() == open(f"{F}/golden/Metadata.appintents/{n}", "rb").read(), f"{n} differs from Xcode"
    assert check(f"{T}/app") == [], check(f"{T}/app")
    assert check(f"{T}/app", f"{F}/IntentFixture.swift") != [], "mangled name must be missing from a file without it"

    def mutant(name, want, fn):
        d = f"{T}/m-{name}"; shutil.copytree(f"{T}/app", d); fn(f"{d}/Metadata.appintents")
        e = check(d); assert any(want in x for x in e), (name, e)
    def edit(f, fn):
        def go(r):
            p = f"{r}/{f}"; j = json.load(open(p)); fn(j); json.dump(j, open(p, "w"))
        return go
    mutant("noversion", "version.json", lambda r: os.remove(f"{r}/version.json"))
    mutant("badversion", "version.json", edit("version.json", lambda j: j.update(version="2.0")))
    mutant("nokey", "missing key queries", edit("extract.actionsdata", lambda j: j.pop("queries")))
    mutant("renamed", "differs from its key", edit("extract.actionsdata", lambda j: j["actions"].update(Other=j["actions"].pop("PingIntent"))))
    mutant("orphan", "no such action", edit("extract.actionsdata", lambda j: j["autoShortcuts"][0].update(actionIdentifier="Nope")))
    mutant("nophrase", "no phrases", edit("extract.actionsdata", lambda j: j["autoShortcuts"][0].update(phraseTemplates=[])))
    mutant("empty", "no actions", edit("extract.actionsdata", lambda j: j.update(actions={}, autoShortcuts=[])))
    assert check(f"{T}/nothing")[0].startswith("no Metadata.appintents")

    # INIX-204: entities, queries, enums and an App Intents extension. fixtures/entities is our own source with generic names, expected.json the structure of a public Xcode 27.0 beta app's output after renaming; fixtures/widget is compared with the WidgetConfiguration intent of a public Xcode 26.x app extension.
    def gen(fx, module, out):
        subprocess.run([sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", module, "--bundle-identifier", "org.example." + module, "--platform-family", "none",
                        "--output", out, "--const-values", f"{HERE}/fixtures/{fx}/{module}.swiftconstvalues"], check=True, capture_output=True)
        return json.load(open(f"{out}/Metadata.appintents/extract.actionsdata"))
    tav = gen("entities", "OracleApp", f"{T}/ent"); want = json.load(open(f"{HERE}/fixtures/entities/expected.json"))
    for sec in want:
        assert tav[sec] == want[sec], f"{sec} differs from Xcode"
    assert check(f"{T}/ent") == [], check(f"{T}/ent")
    ext = gen("widget", "Widget", f"{T}/widget"); act = ext["actions"]["ProbeConfigIntent"]
    for k, v in json.load(open(f"{HERE}/fixtures/widget/oracle-action.json")).items():
        assert act[k] == v, f"extension intent {k} differs from Xcode"
    assert check(f"{T}/widget") == [], check(f"{T}/widget")

    def mutant2(name, want, fn):
        d = f"{T}/m2-{name}"; shutil.copytree(f"{T}/ent", d); fn(f"{d}/Metadata.appintents")
        e = check(d); assert any(want in x for x in e), (name, e)
    mutant2("noquery", "is no query", edit("extract.actionsdata", lambda j: j["entities"]["AlphaEntity"].update(defaultQueryIdentifier="X.Nope")))
    mutant2("orphanquery", "is no entity", edit("extract.actionsdata", lambda j: j["queries"]["AlphaEntityQuery"].update(entityType="Gone")))
    mutant2("lowcaps", "base bits", edit("extract.actionsdata", lambda j: j["queries"]["AlphaEntityQuery"].update(capabilities=4)))
    mutant2("noenum", "absent from enums", edit("extract.actionsdata", lambda j: j.update(enums=[])))
    mutant2("noentity", "absent from entities", edit("extract.actionsdata", lambda j: j["entities"].pop("BetaEntity")))
    mutant2("badkey", "differs from its key", edit("extract.actionsdata", lambda j: j["queries"].update(Other=j["queries"].pop("AlphaEntityQuery"))))

    # INIX-203: App Shortcuts training. Xcode's SiriSSUKitModel resources are Apple's and are not redistributed: the byte-exact check against Xcode 26.0 output (fixtures/ssu, from the
    # appshortcuts-ssu-oracle workflow) runs only when INIX_SSU_RESOURCES points at a copy of them (Xcode.app/Contents/Frameworks/SiriSSUKitModel.framework/Versions/A/Resources).
    S = f"{HERE}/fixtures/ssu"; os.makedirs(f"{T}/ssu", exist_ok=True)
    plistlib.dump({"CFBundleDisplayName": "SSU Probe", "CFBundleDevelopmentRegion": "en"}, open(f"{T}/ssu/Info.plist", "wb"))
    ssu = [sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", "SSUProbe", "--bundle-identifier", "com.example.ssuprobe", "--output", f"{T}/ssu",
           "--xcode-version", "17A324", "--timestamp", "1792356345", "--const-values", f"{S}/SSUProbe.swiftconstvalues"]
    r = subprocess.run(ssu, capture_output=True, text=True); assert r.returncode == 1 and "--ssu-resources" in r.stderr, "training without resources must fail"
    r = subprocess.run([*ssu, "--platform-family", "none"], capture_output=True); assert r.returncode == 0  # non-iOS targets: no training output, as Xcode
    assert not os.path.exists(f"{T}/ssu/Metadata.appintents/root.ssu.yaml")
    # root.ssu.yaml and the NLU version name only depend on which resource files exist, so own placeholder lists reproduce Xcode's names. Xcode's variable order
    # varies per run (hash order): both orders it produced (run names 969fc... and fafeec...) must be reproducible with --ssu-variable-order.
    for kind in ("prefix", "standardAppShortcutNegatives"):
        os.makedirs(f"{T}/fake/{kind}", exist_ok=True); open(f"{T}/fake/{kind}/en.yaml", "w").write("- placeholder\n")
    for order, name in (("NoteEntity,NoteKind", "969fc23464379b65d16a4f11daa7bf73"), ("NoteKind,NoteEntity", "fafeec680f127a2043fee453a1b2a3a0")):
        subprocess.run([*ssu, "--ssu-resources", f"{T}/fake", "--ssu-variable-order", order], check=True, capture_output=True)
        assert os.path.exists(f"{T}/ssu/Metadata.appintents/nlu/{name}.version"), (order, os.listdir(f"{T}/ssu/Metadata.appintents/nlu"))
        shutil.rmtree(f"{T}/ssu/Metadata.appintents/nlu")
    res = os.environ.get("INIX_SSU_RESOURCES")
    if res:
        subprocess.run([*ssu, "--ssu-resources", res], check=True, capture_output=True)
        for n in ("root.ssu.yaml", "nlu/969fc23464379b65d16a4f11daa7bf73.version"):
            assert open(f"{T}/ssu/Metadata.appintents/{n}", "rb").read() == open(f"{S}/golden/{n}", "rb").read(), f"{n} differs from Xcode"
        print("ssu: root.ssu.yaml and nlu version byte-identical to Xcode 26.0 (nlu.lzfse: see ssu_compare.py, run by the oracle workflow)")
    else:
        print("ssu byte-exact check skipped: set INIX_SSU_RESOURCES to Xcode's SiriSSUKitModel Resources directory (not redistributed)")
    # INIX-341: locales. fixtures/ssu/locales holds what Xcode 26.0 did for other development regions (cases.json, "single": the resource lists it picked and the NLU version name)
    # and for string catalogs (root.ssu.yaml and the version names). Placeholder resource lists are enough: both only depend on which files exist.
    import contextlib, io
    import appintentsmeta
    L = f"{S}/locales"; cases = json.load(open(f"{L}/cases.json"))
    names = {"prefix": "da de en es fi fr it ja ko ms nb nl pt ru sv th tr yue_CN zh_CN zh_HK zh_TW".split(),
             "standardAppShortcutNegatives": "ar da de en es fi fr he it ja ko ms nb nl pt ru sv th tr yue_CN zh_CN zh_HK zh_TW".split()}
    for kind, files in names.items():
        for n in files:
            os.makedirs(f"{T}/fake/{kind}", exist_ok=True); open(f"{T}/fake/{kind}/{n}.yaml", "w").write("- placeholder\n")

    def train(out, region, order, locale_order="", catalogs=None, cv="SSUProbe"):
        shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
        plistlib.dump({"CFBundleDisplayName": "SSU Probe", "CFBundleDevelopmentRegion": region}, open(f"{out}/Info.plist", "wb"))
        with contextlib.redirect_stdout(io.StringIO()):
            appintentsmeta.main(["--module-name", "SSUProbe", "--bundle-identifier", "com.example.ssuprobe", "--output", out, "--timestamp", "1", "--ssu-resources", f"{T}/fake",
                                 "--ssu-variable-order", order, "--ssu-locale-order", locale_order, *(["--string-catalogs", catalogs] if catalogs else []),
                                 "--const-values", f"{S}/{cv}.swiftconstvalues"])
        return [os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs if f.endswith(".version")]
    for region, c in cases["single"].items():
        versions = train(f"{T}/loc1", region, c["order"]); y = open(f"{T}/loc1/Metadata.appintents/root.ssu.yaml").read()
        refs = [(re.search(r"prefix/(\S+)\.yaml", y) or [None, None])[1], (re.search(r"Negatives/(\S+)\.yaml", y) or [None, None])[1]]
        assert refs == [c["prefix"], c["negatives"]], (region, refs, c)
        assert versions == [f"Metadata.appintents/nlu/{c['version']}.version"], (region, versions, c)
    for name, c in cases["catalogs"].items():
        want = open(f"{L}/{name}.root.ssu.yaml").read(); lines = want.splitlines()
        order = [l[8:] for i, l in enumerate(lines) if l.startswith("- name: ") and lines[i + 1] == "  type: ssu/parameter"]
        first = lines[:next(i for i, l in enumerate(lines) if l == "        name: ShowNoteIntent_1")]  # the first intent's corpuses: Xcode's locale order
        versions = train(f"{T}/loc2", c["region"], ",".join(order), ",".join(l[18:].strip("'") for l in first if l.startswith("        - locale: ")), f"{S}/{c['catalogs']}")
        assert open(f"{T}/loc2/Metadata.appintents/root.ssu.yaml").read() == want, f"{name}: root.ssu.yaml differs from Xcode"
        assert sorted(versions) == c["versions"], (name, sorted(versions), c["versions"])
    # INIX-342: phrase constructs. fixtures/ssu/phrases holds what Xcode 26.0 did for optional parameters, several phrases per shortcut, a repeated application name, one intent in two shortcuts,
    # parameters in different phrases, negative phrases (also translated) and synonyms (root.ssu.yaml, NLU version names, the synonyms in extract.actionsdata), and the errors it gives for malformed phrases.
    P = json.load(open(f"{S}/phrases/cases.json"))
    for name, c in P["variants"].items():
        want = open(f"{S}/phrases/{name}.root.ssu.yaml").read(); lines = want.splitlines()
        order = [l[8:] for i, l in enumerate(lines) if l.startswith("- name: ") and lines[i + 1] == "  type: ssu/parameter"]
        first = lines[:next(i for i, l in enumerate(lines) if l.startswith("    - metadata:") and i > lines.index("    intents:") + 1)]  # up to the second intent: the first one's corpuses, Xcode's locale order
        versions = train(f"{T}/loc4", c["region"], ",".join(order), ",".join(l[18:].strip("'") for l in first if l.startswith("        - locale: ")), f"{S}/{c['catalogs']}" if c["catalogs"] else None, c["src"])
        assert open(f"{T}/loc4/Metadata.appintents/root.ssu.yaml").read() == want, f"{name}: root.ssu.yaml differs from Xcode"
        assert sorted(versions) == c["versions"], (name, sorted(versions), c["versions"])
    def actions(cv, platform=("--platform-family", "none")):
        shutil.rmtree(f"{T}/loc5", ignore_errors=True); os.makedirs(f"{T}/loc5")
        with contextlib.redirect_stdout(io.StringIO()):
            appintentsmeta.main(["--module-name", "SSUProbe", "--bundle-identifier", "com.example.ssuprobe", "--output", f"{T}/loc5", *platform, "--const-values", f"{S}/{cv}.swiftconstvalues"])
        return json.load(open(f"{T}/loc5/Metadata.appintents/extract.actionsdata"))
    got, want = actions("Synonyms"), P["expected"]
    assert {k: v.get("synonyms", []) for k, v in got["entities"].items()} == want["entitySynonyms"], "entity synonyms differ from Xcode"
    assert {e["identifier"]: {"synonyms": e.get("synonyms", []), "displayTypeName": e["displayTypeName"], "cases": {c["identifier"]: c["displayRepresentation"] for c in e["cases"]}}
            for e in got["enums"]} == want["enums"], "enum synonyms differ from Xcode"
    assert actions("Negative")["negativePhrases"] == want["negativePhrases"], "negative phrases differ from Xcode"
    for src, msg in (("Multi", "Multiple parameters"), ("RepeatParam", "Multiple parameters"), ("StringParam", "Invalid parameter type"), ("NoAppName", "Invalid Utterance")):
        assert msg in P["errors"][src]
        try:
            actions(src); raise SystemExit(f"{src}: Xcode rejects this phrase, the stand-in must too")
        except appintentsmeta.MetadataError as e:
            assert msg in str(e), (src, str(e))
    # resource scalars (th, ru, pt, ko, nl lists are double-quoted with escapes) and string catalog forms the tool does not reproduce
    ys = appintentsmeta.yaml_resource_scalar
    assert ys('"h\\xE9 Siri"', "") == "h\u00e9 Siri" and ys('"\\u0E2B Siri"', "") == "\u0e2b Siri" and ys("'it''s'", "") == "it's" and ys(" a  b ", "") == "a  b"
    os.makedirs(f"{T}/badcat", exist_ok=True)
    json.dump({"strings": {"k": {"localizations": {"de": {"variations": {"plural": {}}}}}}}, open(f"{T}/badcat/AppShortcuts.xcstrings", "w"))
    try:
        train(f"{T}/loc3", "en", "", "", f"{T}/badcat"); raise SystemExit("variations in a string catalog must be rejected")
    except appintentsmeta.MetadataError as e:
        assert "variations" in str(e)
    # The LZVN encoder (archives under 4096 bytes): five NLU archives Xcode 26.0 wrote for locales without resource lists (our own probe text only), with their decoded form.
    for n in sorted(f[:-4] for f in os.listdir(f"{S}/lzvn") if f.endswith(".raw")):
        assert appintentsmeta.lzfse_compress(open(f"{S}/lzvn/{n}.raw", "rb").read()) == open(f"{S}/lzvn/{n}.lzfse", "rb").read(), f"LZVN archive {n} differs from Xcode"
    # INIX-251: entity probes. fixtures/entities/probes/NAME holds Swift sources and the Swift 6.4.1 const values; fixtures/entities/xcode/NAME is what Xcode 26.0 (17A324) wrote for them on the macOS runner
    # (typed @Property, enum images, numeric format, entities and enums of a framework, a static library and a Swift package). Every file must equal Xcode's apart from the known 26.0 against 27.0 paths.
    import probe_compare
    PR = f"{HERE}/fixtures/entities/probes"; probes = sorted(n for n in os.listdir(PR) if os.path.isdir(f"{HERE}/fixtures/entities/xcode/{n}")); assert len(probes) == 46, probes  # 5.INIX-491 added X27EntityTargets and X27Union (unions: 5.INIX-491); 5.INIX-340 added the seven X27*/X26* probes (Xcode 27.0 output, strict); INIX-463 added UnitAccel, UnitsP, AvailUnavail, PlatMac, PlatWatch (CustomDim: Xcode refuses it, no output)
    for name in probes:
        with contextlib.redirect_stdout(io.StringIO()):
            assert probe_compare.against_golden(name) == 0, f"{name}: the stand-in differs from Xcode"
    # a changed golden must be seen, and so must a changed packagedata and a changed key order that is only noise
    shutil.copytree(f"{HERE}/fixtures/entities/xcode/Cross", f"{T}/gold"); stand = probe_compare.stand_in("Cross", f"{T}/gold-ours")
    def gold_edit(mod, name, fn):
        shutil.rmtree(f"{T}/gold", ignore_errors=True); shutil.copytree(f"{HERE}/fixtures/entities/xcode/Cross", f"{T}/gold"); p = f"{T}/gold/{mod}/{name}"
        j = json.load(open(p)); fn(j); json.dump(j, open(p, "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            return probe_compare.compare(f"{T}/gold/{mod}", stand[mod], mod)
    assert gold_edit("EntProbe", "extract.packagedata", lambda j: None) == 0
    assert gold_edit("EntProbe", "extract.packagedata", lambda j: j["includes"].clear()) == 1, "packagedata must be compared"
    assert gold_edit("EntProbe", "extract.actionsdata", lambda j: j["actions"]["CrossIntent"]["parameters"][5]["typeSpecificMetadata"][1]["string"].update(wrapper="x")) == 1
    assert gold_edit("EntLib", "extract.actionsdata", lambda j: j["enums"][0].update(identifier="Other")) == 1
    assert gold_edit("EntLib", "extract.actionsdata", lambda j: j["enums"].append(j["enums"][0])) == 1
    # constructs the stand-in does not reproduce are refused, not guessed
    def const_edit(name, fn, want, deps=()):
        cv = json.load(open(f"{PR}/{name}/EntProbe.swiftconstvalues")); fn(cv); json.dump(cv, open(f"{T}/cv.swiftconstvalues", "w"))
        shutil.rmtree(f"{T}/neg", ignore_errors=True)
        r = subprocess.run([sys.executable, "-I", f"{HERE}/appintentsmeta.py", "--module-name", "EntProbe", "--bundle-identifier", "x.y", "--platform-family", "none", "--output", f"{T}/neg",
                            *[x for d in deps for x in ("--dependency-metadata", d)], "--const-values", f"{T}/cv.swiftconstvalues"], capture_output=True, text=True)
        assert r.returncode == 1 and want in r.stderr, (name, want, r.returncode, r.stderr[-300:])
    def walk_nodes(x):
        if isinstance(x, dict):
            yield x
            for v in x.values(): yield from walk_nodes(v)
        elif isinstance(x, list):
            for v in x: yield from walk_nodes(v)
    def relabel(old, new):
        return lambda cv: [n.update(label=new) for n in walk_nodes(cv) if n.get("label") == old]
    const_edit("EnumImages", relabel("named", "symbol"), "only DisplayRepresentation.Image")
    const_edit("EnumImages", lambda cv: [n.update(memberLabel="spinning") for n in walk_nodes(cv) if n.get("memberLabel") == "circular"], "DisplayStyle.spinning was not probed")
    def retype(old, new):
        return lambda cv: [n.update(type=n["type"].replace(old, new)) for n in walk_nodes(cv) if old in n.get("type", "")]
    const_edit("QueryProp2", retype("AppIntents.HasPrefixComparator", "AppIntents.RegexComparator"), "unsupported comparator")
    const_edit("PropTypes", retype("Foundation.UnitMass", "EntProbe.UnitBeauty"), "unsupported value type")  # INIX-463: a custom Dimension subclass is not supported by Xcode either
    const_edit("QueryProp", lambda cv: [n.update(path="$nothing") for n in walk_nodes(cv) if n.get("path") == "$name"], "no @Property nothing")
    const_edit("X27Union", lambda cv: [e for e in cv if e["typeName"] == "EntProbe.Pick"][0]["cases"][0].update(parameters=[]), "a union value needs a Cases enum and one payload per case")  # 5.INIX-491
    const_edit("X27ExecTargets", lambda cv: [n.update(memberLabel="everywhere") for n in walk_nodes(cv) if n.get("memberLabel") == "main"], "allowedExecutionTargets must be")  # 5.INIX-340
    const_edit("Cross", lambda cv: None, "unsupported value type EntLib.LibEntity")  # no dependency metadata given
    const_edit("Cross", lambda cv: [e for e in cv if e["typeName"] == "EntProbe.AppPackage"][0]["properties"][0].update(valueKind="Runtime"), "includedPackages must be an array of types", [f"{stand['EntLib']}/extract.actionsdata"])
    const_edit("Cross", lambda cv: cv.append({**[e for e in cv if e["typeName"] == "EntProbe.AppPackage"][0], "typeName": "EntProbe.Other", "mangledTypeName": "8EntProbe5OtherV"}), "more than one AppIntentsPackage", [f"{stand['EntLib']}/extract.actionsdata"])
    lib = json.load(open(f"{stand['EntLib']}/extract.actionsdata")); appdata = {"actions": {"LibIntent": {}}, "entities": {}, "queries": {}, "enums": []}
    try:
        appintentsmeta.merge_static(appdata, [lib]); raise SystemExit("a static dependency's action that the module defines too must be refused")
    except appintentsmeta.MetadataError as e:
        assert "both define actions" in str(e)
    # check.py with a framework: the app's actions use entities and enums that only the framework declares
    shutil.rmtree(f"{T}/xb", ignore_errors=True); app = f"{T}/xb/EntProbe.app"; shutil.copytree(stand["EntProbe"], f"{app}/Metadata.appintents"); shutil.copytree(stand["EntLib"], f"{app}/Frameworks/EntLib.framework/Metadata.appintents")
    assert check(app) == [], check(app)
    shutil.rmtree(f"{app}/Frameworks"); e = check(app); assert any("absent from entities" in x for x in e) and any("absent from enums" in x for x in e), e
    open(f"{app}/Metadata.appintents/extract.packagedata", "w").write('{"version":2,"includes":[1]}')
    assert any("extract.packagedata" in x for x in check(app)), check(app)
    print(f"entities: {len(probes)} probes (typed properties, enum images, numeric format, framework, static library, Swift package, property and enumerable queries, indexed entities, person, currency and unit properties, URL images, nested packages, two frameworks, shortcut providers in dependencies, intent availability) equal to Xcode 26.0 in extract.actionsdata, version.json and extract.packagedata; 5 changed goldens and 10 refused constructs rejected; check.py with a framework and its mutants")
    print(f"ssu phrases: {len(P['variants'])} builds (root.ssu.yaml, NLU version names), synonyms and negative phrases in extract.actionsdata, {len(P['errors'])} rejected phrases, all as Xcode 26.0")
    print(f"ssu locales: {len(cases['single'])} development regions and {len(cases['catalogs'])} string catalog builds equal to Xcode 26.0 (resource choice, root.ssu.yaml, NLU version names), 5 LZVN archives byte-identical")
    print("appintents selftest ok: 2 files byte-identical to Xcode, 8 negatives rejected; entities, queries, enums equal to Xcode 27.0 beta, extension intent equal to Xcode 26.x, 6 more negatives rejected; App Shortcuts negatives checked")
finally:
    shutil.rmtree(T, ignore_errors=True)
