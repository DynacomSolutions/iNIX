#!/usr/bin/env python3
"""5.INIX-251: turn the job logs of `entities=...` runs of appshortcuts-ssu-oracle.yml into the committed Xcode output.

  gh run view RUN_ID -R DynacomSolutions/iNIX --log > run.log
  python3 -I scripts/appintents/ingest_probe_logs.py run.log [run2.log ...] [--write]
Reads the `=====BEGIN <probe> <folder> <file>=====` blocks, keeps the app's Metadata.appintents (module EntProbe) and the library's (EntLib: Frameworks, or beside the app for a static
library or package) of every probe (a later log wins), and with --write stores each file as JSON (sorted keys) in fixtures/entities/xcode/<probe>/<module>/<file>.
"""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ts = re.compile(r"(?m)^[^\t]*\t[^\t]*\t\ufeff?\S*\d\d:\d\d:\d\d\.\d+Z ?")


def module_of(folder):
    """Metadata.appintents folder as printed by the workflow -> module, or None for the copy inside the app's Frameworks."""
    if "/Frameworks/" in folder: return None
    m = re.fullmatch(r"[\w-]+/(EntProbe\.app(?:/Contents/Resources)?|EntLib2?\.framework|EntLib\.appintents)/Metadata\.appintents", folder)
    return {"EntProbe.app": "EntProbe", "EntProbe.app/Contents/Resources": "EntProbe", "EntLib.framework": "EntLib", "EntLib2.framework": "EntLib2", "EntLib.appintents": "EntLib"}[m.group(1)] if m else None


def parse(log):
    out = {}
    for m in re.finditer(r"=====BEGIN (\w+) (\S+/Metadata\.appintents) (\S+)=====\n(.*?)\n[^\n]*=====END \1 \2 \3=====", log, re.S):
        probe, folder, name, body = m.groups(); mod = module_of(folder)
        if mod and name in ("extract.actionsdata", "version.json", "extract.packagedata"): out[(probe, mod, name)] = json.loads(ts.sub("", body))
    return out


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]; got = {}
    for f in a: got.update(parse(open(f, encoding="utf-8").read()))
    probes = sorted({k[0] for k in got}); print(len(got), "files of", len(probes), "probes:", probes)
    if "--write" not in sys.argv: return
    for (probe, mod, name), j in got.items():
        d = f"{HERE}/fixtures/entities/xcode/{probe}/{mod}"; os.makedirs(d, exist_ok=True)
        open(f"{d}/{name}", "w").write(json.dumps(j, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
