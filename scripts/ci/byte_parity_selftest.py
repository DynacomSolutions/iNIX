#!/usr/bin/env python3 -I
"""Deterministic offline byte-parity smoke tests for supported resource writers.

This deliberately compares two fresh writes of each format. Apple captures
remain in the Mac workflow because Apple tool binaries are unavailable here.
"""
import hashlib, json, os, plistlib, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"scripts"/x) for x in ("appletools","assets","l10n","swiftbuild/standins")]
import coredata, gen_omo_lab, l10n, actool

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).digest()

def run(cmd):
    p = subprocess.run([sys.executable, "-I", *map(str, cmd)], cwd=ROOT, capture_output=True)
    if p.returncode:
        raise SystemExit(p.stderr.decode(errors="replace"))
    return p

def main():
    with tempfile.TemporaryDirectory(prefix="inix-byte-parity-") as td:
        td = Path(td)
        model = td/"models"
        gen_omo_lab.write(str(model))
        for name in ("H01", "H08", "H09", "T04", "Z27", "Z37"):
            src, out1, out2 = model/(name+".xcdatamodeld"), td/"a"/name, td/"b"/name
            parsed = coredata.parse_model(str(src/"Lab.xcdatamodel"/"contents"))
            order = {n: sorted([n] + coredata._descendants(parsed, n))
                     for n in parsed["ents"] if coredata._descendants(parsed, n)} or None
            coredata.compile_xcdatamodeld(src, out1, source_dir="/offline/"+name, strict_omo=True, subentity_order=order)
            coredata.compile_xcdatamodeld(src, out2, source_dir="/offline/"+name, strict_omo=True, subentity_order=order)
            for f in sorted(p.relative_to(out1) for p in out1.rglob("*") if p.is_file()):
                assert digest(out1/f) == digest(out2/f), ("momc", name, f)
        cat = td/"Cat.xcassets"; cat.mkdir()
        (cat/"Contents.json").write_text("""{"info":{"version":1,"author":"xcode"},"images":[]}\n""")
        for tag in ("one", "two"):
            out = td/tag; out.mkdir(parents=True)
            actool.main(["--compile", str(out), str(cat), "--platform", "iphoneos",
                         "--minimum-deployment-target", "17.0", "--output-partial-info-plist", str(out/"p.plist")])
        assert digest(td/"one/p.plist") == digest(td/"two/p.plist")
        source = (ROOT/"examples/appletools-fixtures/Shader.metal").read_text()
        for tag in ("one", "two"):
            import msl
            air, _, _, _ = msl.compile_unit_native(source, "iphoneos27", "Shader.metal", osver=17)
            (td/(tag+".air")).write_bytes(air)
        assert digest(td/"one.air") == digest(td/"two.air")
        src = json.loads((ROOT/"examples/l10n-privacy/catalog/Localizable.xcstrings").read_text())
        assert l10n.compile_xcstrings(src) == l10n.compile_xcstrings(src)
    print("byte-parity offline selftest: ok")

if __name__ == "__main__":
    main()
