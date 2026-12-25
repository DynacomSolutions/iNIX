#!/usr/bin/env python3 -I
"""Tamper negatives for adhoc.py on a real ad hoc signed macOS `.app` (3.INIX-167): the bundle must pass, then each copy below must be rejected for its own reason.

  adhoc_tamper.py --rcodesign BIN --work DIR APP.app      exit 0 and a JSON list of results, or exit 1 on the first surprise
Needs at least one nested bundle and one nested bare Mach-O. Tests every slice of the main executable and the last slice of a nested bundle.
`--work` must not exist or be empty.
"""
import argparse, json, os, plistlib, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adhoc

ap = argparse.ArgumentParser(); ap.add_argument("--rcodesign", required=True); ap.add_argument("--work", required=True); ap.add_argument("app")
a = ap.parse_args()
rep = adhoc.verify(a.app, None, a.rcodesign)
assert rep["layout"] == "macos", "need a macOS bundle"
nested = rep["nested"]; bundle = next(k for k, v in nested.items() if "nested" in v); helper = next(k for k, v in nested.items() if "nested" not in v)
C = "Contents/"; exe = C + "MacOS/" + rep["executable"]
bexe = lambda rel: C + rel + "/Contents/MacOS/" + os.path.splitext(os.path.basename(rel))[0]
sealed = [k for k, v in plistlib.load(open(a.app + "/Contents/_CodeSignature/CodeResources", "rb"))["files2"].items() if "hash2" in v][0]
results = []


def flip(rel, off=100):
    def go(d):
        p = os.path.join(d, rel); b = bytearray(open(p, "rb").read()); b[off] ^= 1; open(p, "wb").write(b)
    return go


def append(rel): return lambda d: open(os.path.join(d, rel), "ab").write(b" ")


def resign(rel):  # a consistent ad hoc re-signature with other flags (`library`): the nested item is valid on its own but not the one the outer CodeResources seals
    return lambda d: subprocess.run([a.rcodesign, "sign", "--code-signature-flags", "library", "--exclude", "**", os.path.join(d, rel)], check=True, capture_output=True)


def case(name, expect, fn):
    d = os.path.join(a.work, name); shutil.copytree(a.app, d, symlinks=True); fn(d)
    try: adhoc.verify(d, None, a.rcodesign)
    except adhoc.Reject as e:
        assert expect in str(e), f"{name}: rejected for another reason: {e}"; results.append({"name": name, "expect": expect, "result": "rejected"}); return
    raise AssertionError(f"{name}: tampered bundle accepted")


def tamper_slice(name, rel, slices, index):
    tag = os.path.basename(rel)
    if len(slices) > 1:
        tag += f" slice {index}"
    case(name, f"{tag}: executable pages differ", flip(rel, slices[index][0] + 100))


os.makedirs(a.work, exist_ok=True)
main_slices = adhoc.slices(os.path.join(a.app, exe))
for i in range(len(main_slices)):
    tamper_slice(f"tamper-slice{i}", exe, main_slices, i)
case("tamper-info", "Info slot differs", append(C + "Info.plist"))
case("tamper-coderesources", "Resources slot differs", append(C + "_CodeSignature/CodeResources"))
case("tamper-resource", f"sealed file changed: {sealed}", append(C + sealed))
case("added-file", "files not sealed", lambda d: open(os.path.join(d, C, "extra.bin"), "w").write("x"))
nested_exe = bexe(bundle)
nested_slices = adhoc.slices(os.path.join(a.app, nested_exe))
i = len(nested_slices) - 1
tamper_slice(f"nested-bundle-slice{i}", nested_exe, nested_slices, i)
case("nested-bundle-info", "Info slot differs", append(C + bundle + "/Contents/Info.plist"))
case("nested-bundle-removed", f"sealed nested code missing: {bundle}", lambda d: shutil.rmtree(os.path.join(d, C, bundle)))
case("nested-bundle-resigned", f"nested code changed or re-signed: {bundle}", resign(C + bundle))
helper_exe = C + helper
tamper_slice("nested-helper-slice0", helper_exe, adhoc.slices(os.path.join(a.app, helper_exe)), 0)
case("nested-helper-resigned", f"nested code changed or re-signed: {helper}", resign(C + helper))
case("nested-unsealed-bundle", "files not sealed", lambda d: (os.makedirs(os.path.join(d, C, "PlugIns/Rogue.bundle/Contents")), open(os.path.join(d, C, "PlugIns/Rogue.bundle/Contents/x"), "w").write("x")))
print(json.dumps(results, indent=1))
