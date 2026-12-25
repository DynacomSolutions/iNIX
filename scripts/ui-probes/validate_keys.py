#!/usr/bin/env python3 -I
"""5.INIX-025: every `probe.*` localisation key used in the UI probe sources must exist in the string catalogue with a translated
value for every locale, and plural entries must carry the CLDR categories of each locale.

  python3 -I scripts/ui-probes/validate_keys.py [--catalogue F] [--src DIR]
Exit 1 and one `FAIL:` line per problem.
"""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LOCALES = ("en", "fr", "ar", "ja")
PLURAL = {"en": {"one", "other"}, "fr": {"one", "many", "other"}, "ar": {"zero", "one", "two", "few", "many", "other"}, "ja": {"other"}}
KEY = re.compile(r'"(probe\.[^"\\]*(?:\\.[^"\\]*)*)"')


def used_keys(srcdir):
    """Keys as the catalogue spells them: a Swift interpolation \\(...) becomes %lld."""
    found = {}
    for dp, _, fs in os.walk(srcdir):
        if os.path.basename(dp) == "neg":
            continue
        for f in sorted(fs):
            if f.endswith(".swift"):
                for k in KEY.findall(open(os.path.join(dp, f), encoding="utf-8").read()):
                    found.setdefault(re.sub(r"\\\([^)]*\)", "%lld", k), f)
    return found


def validate(cat, keys):
    errs = []
    strings = cat.get("strings", {})
    for k, src in sorted(keys.items()):
        ent = strings.get(k)
        if ent is None:
            errs.append(f"key {k!r} used in {src} is missing from the catalogue")
            continue
        for loc in LOCALES:
            l = ent.get("localizations", {}).get(loc)
            if l is None:
                errs.append(f"key {k!r} has no {loc} localisation")
            elif "variations" in l:
                have = set(l["variations"].get("plural", {}))
                if have != PLURAL[loc]:
                    errs.append(f"key {k!r} {loc}: plural categories {sorted(have)}, want {sorted(PLURAL[loc])}")
            elif l.get("stringUnit", {}).get("state") != "translated" or not l["stringUnit"].get("value"):
                errs.append(f"key {k!r} {loc}: not translated")
    for k in sorted(set(strings) - set(keys)):
        errs.append(f"catalogue key {k!r} is not used by any probe")
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalogue", default=os.path.join(ROOT, "examples/ui-probes/resources/Localizable.xcstrings"))
    ap.add_argument("--src", default=os.path.join(ROOT, "examples/ui-probes/probes"))
    a = ap.parse_args()
    keys = used_keys(a.src)
    errs = validate(json.load(open(a.catalogue, encoding="utf-8")), keys)
    for e in errs:
        print("FAIL:", e)
    if errs:
        sys.exit(1)
    print(f"ok: {len(keys)} keys x {len(LOCALES)} locales")


if __name__ == "__main__":
    main()
