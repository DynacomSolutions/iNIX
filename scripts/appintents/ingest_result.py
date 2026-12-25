#!/usr/bin/env python3
"""5.INIX-252: turn the job log of an `appintents-ext` run of xcode-bundles-oracle.yml into the committed evidence.

  gh run view RUN_ID -R DynacomSolutions/iNIX --log > run.log
  python3 -I scripts/appintents/ingest_result.py run.log RUN_ID [--write] [--merge]
--merge (4.INIX-406): the log is a partial run (scope appintents-ext-<platform,...>); keep the committed result and replace only those platforms, each tagged with its own run_url.
Reads the INIX-252 marker blocks (scripts/appintents/mac_oracle.py), then prints what it would write, or with --write: docs/research/inix-252-discovery.json (the result plus the run
URL, workflow and Xcode version), scripts/appintents/fixtures/ext/xcode-<platform>-<app|widget>.actionsdata (Xcode's own output for our sources) and fixtures/ext/known-diffs.json (where the
stand-in differs from Xcode 26.0: tool version only). Refuses to write unless the stand-in-versus-Xcode differences equal Apple's processor-versus-stand-in ones on every platform.
"""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ts = re.compile(r"(?m)^[^\t]*\t[^\t]*\t\ufeff?\S*\d\d:\d\d:\d\d\.\d+Z ?")


def blocks(log):
    return {m.group(1): ts.sub("", m.group(2)) for m in re.finditer(r"=====INIX-252-BEGIN (\S+)=====\n(.*?)\n[^\n]*=====INIX-252-END \1=====", log, re.S)}


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]; write = "--write" in sys.argv
    b = blocks(open(a[0], encoding="utf-8").read()); run = a[1]
    res = json.loads(b["result.json"]) if "result.json" in b else None
    if res is None:
        sys.exit("no result.json block: the oracle did not finish (partials: %s)" % sorted(k for k in b if k.startswith("partial-")))
    known = {}
    for tid, p in res["platforms"].items():
        for k in ("app", "widget"):
            d = p["stand_in_vs_xcode"][k]
            assert d == p["replay"][k]["apple_vs_stand_in"], f"{tid} {k}: Apple's processor and Xcode disagree about the stand-in: {d} / {p['replay'][k]['apple_vs_stand_in']}"
            known[f"{tid}-{k}"] = d
    out = {"run_url": f"https://github.com/DynacomSolutions/iNIX/actions/runs/{run}", "workflow": ".github/workflows/xcode-bundles-oracle.yml", "scope": "appintents-ext",
           "xcode": {"version": res["xcode"].split()[1], "build": res["xcode"].split("Build version ")[-1]}, "host_macos": res["host"], "platforms": res["platforms"]}
    print(json.dumps({k: v for k, v in out.items() if k != "platforms"}), sorted(out["platforms"]))
    if not write:
        return
    if "--merge" in sys.argv:
        old = json.load(open(f"{REPO}/docs/research/inix-252-discovery.json")); oldk = json.load(open(f"{HERE}/fixtures/ext/known-diffs.json"))
        assert old["xcode"] == out["xcode"] and old["host_macos"] == out["host_macos"], "the Mac image changed: rerun every platform instead of merging"
        for tid, p in res["platforms"].items():
            p["run_url"] = out["run_url"]
        out = {**old, "platforms": {**old["platforms"], **res["platforms"]}}; known = {**oldk, **known}
    json.dump(out, open(f"{REPO}/docs/research/inix-252-discovery.json", "w"), indent=1, sort_keys=True); open(f"{REPO}/docs/research/inix-252-discovery.json", "a").write("\n")
    os.makedirs(f"{HERE}/fixtures/ext", exist_ok=True)
    json.dump(known, open(f"{HERE}/fixtures/ext/known-diffs.json", "w"), indent=1, sort_keys=True); open(f"{HERE}/fixtures/ext/known-diffs.json", "a").write("\n")
    for name, text in b.items():
        m = re.fullmatch(r"xcode-(\w+)-(app|widget)\.actionsdata", name)
        if m:
            open(f"{HERE}/fixtures/ext/xcode-{m.group(1)}-{m.group(2)}.actionsdata", "w").write(json.dumps(json.loads(text), indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
