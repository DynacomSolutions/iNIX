#!/usr/bin/env python3
"""mo-hmukin: writes scripts/ib/mac_story_record.json, the SHA-256 digests of what ibtool 27.0 wrote for the documents of examples/ib-fixtures/mac-story-hmukin.

python3 -I scripts/ib/make_mac_story_record.py REAL_DIR [OUT.json]
REAL_DIR holds one folder per document, NAME/Doc.storyboardc (the output of `ibtool --compile Doc.storyboardc NAME.storyboard --module IBFixtures --minimum-deployment-target 14.0 --target-device mac`),
and optionally NAME/warnings.txt. Only ibtool's bytes enter the record, with each random UUID numbered by its first appearance (aksb.normalise). A document that our compiler refuses is
recorded as "refused", a file that matches ibtool's only in the order of an NSSet as "unordered" (with the digest of its canonical form), any other as "different": the test knows what is open. Run on a machine that has ibtool; the test needs only the record."""
import hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import aksb

FIX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-story-hmukin")


def read(p, mode="rb"):
    with open(p, mode, **({"encoding": "utf-8"} if "b" not in mode else {})) as fh: return fh.read()


def real_files(folder): return {n: read(os.path.join(folder, n)) for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n))}


def warnings(path):
    """The warning lines of ibtool without the path of the document ("ID: warning: ..."); its notices (layout hints) are not recorded."""
    return [x.split(".storyboard:", 1)[1] for x in read(path, "r").splitlines() if ": warning: " in x] if os.path.exists(path) else []


def digests(files): return {n: hashlib.sha256(d).hexdigest() for n, d in aksb.normalise(files).items()}


def main(argv):
    real, out = argv[0], argv[1] if len(argv) > 1 else os.path.join(HERE, "mac_story_record.json"); docs = {}
    for fx in sorted(os.listdir(FIX)):
        name = fx[:-len(".storyboard")]; folder = os.path.join(real, name, "Doc.storyboardc")
        if not os.path.isdir(folder): continue
        ref = real_files(folder); w = os.path.join(real, name, "warnings.txt")
        docs[name] = {"files": digests(ref), "warnings": warnings(w)}
    refused, unordered, different = [], {}, {}
    for name in list(docs):
        text = read(os.path.join(FIX, name + ".storyboard"), "r"); ref = docs[name]["files"]
        try: runs = [digests(aksb.compile_storyboard(text, module="IBFixtures", target="14.0", uuids=c, solved=True)) for c in aksb.CHOICES]
        except ValueError: refused.append(name); continue
        ours = aksb.normalise(aksb.compile_storyboard(text, module="IBFixtures", target="14.0", solved=True)); theirs = aksb.normalise(real_files(os.path.join(real, name, "Doc.storyboardc")))
        for f in sorted(set(runs[0]) | set(ref)):
            if any(r.get(f) == ref.get(f) for r in runs): continue
            if f in ours and f in theirs and f.endswith(".nib") and aksb.canonical(ours[f]) == aksb.canonical(theirs[f]): unordered.setdefault(name, {})[f] = hashlib.sha256(aksb.canonical(theirs[f]).encode()).hexdigest()
            else: different.setdefault(name, []).append(f)
    with open(out, "w", encoding="utf-8") as fh: json.dump({"ibtool": "Xcode 27.0", "arguments": "--module IBFixtures --minimum-deployment-target 14.0 --target-device mac", "docs": docs, "refused": refused, "unordered": unordered, "different": different}, fh, indent=1, sort_keys=True)
    print(f"{len(docs)} documents, {len(refused)} refused by us, {len(unordered)} with a part in another order, {len(different)} different")


if __name__ == "__main__": main(sys.argv[1:])
