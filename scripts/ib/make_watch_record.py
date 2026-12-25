#!/usr/bin/env python3
"""mo-hmukin: make scripts/ib/watch_record.json, what selftest_watch.py knows about Xcode 27.0's ibtool: the SHA-256 digest of every file it wrote for each
document of examples/ib-fixtures/watch-hmukin, and whether it refused the document. No Apple file is stored, only digests.

Input: a directory with one folder per document, as the oracle runs leave them: NAME/rc.txt (the exit code first) and NAME/Doc.storyboardc/*.
Usage: python3 -I make_watch_record.py RESULTS_DIR [OUT]   (OUT default: scripts/ib/watch_record.json)"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cfplist


def main(results, out):
    rec = {"xcode": "27.0", "module": "IBFixtures", "docs": {}}
    fixtures = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "watch-hmukin")
    for name in sorted(f[:-len(".storyboard")] for f in os.listdir(fixtures) if f.endswith(".storyboard")):
        d = os.path.join(results, name)
        if not os.path.exists(os.path.join(d, "rc.txt")): raise SystemExit(f"{name}: no result in {results}")
        rc = open(os.path.join(d, "rc.txt")).read().split()[0]
        if rc != "0":
            rec["docs"][name] = {"refused": True}
            continue
        files, order = {}, None
        c = os.path.join(d, "Doc.storyboardc")
        for fn in sorted(os.listdir(c)) if os.path.isdir(c) else []:
            data = open(os.path.join(c, fn), "rb").read()
            files[fn] = hashlib.sha256(data).hexdigest()
            if fn == "Interface.plist":  # the order of the `controllers` keys: keys that share a hash bucket come in an order that no rule predicts
                top = cfplist.read(data)
                order = [k.text for k, v in [kv for kv in top.items if kv[0].text == "controllers"][0][1].items] if any(k.text == "controllers" for k, _ in top.items) else None
        rec["docs"][name] = {"files": files, **({"order": order} if order and len(order) > 1 else {})}
    with open(out, "w") as f:
        json.dump(rec, f, indent=0, sort_keys=True)
        f.write("\n")
    n = sum(1 for v in rec["docs"].values() if v.get("refused"))
    print(f"{len(rec['docs'])} documents, {n} refused by ibtool -> {out}")


if __name__ == "__main__":
    if len(sys.argv) < 2: raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "watch_record.json"))
