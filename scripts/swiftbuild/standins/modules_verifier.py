#!/usr/bin/env python3 -I
"""Linux `modules-verifier` stand-in (3.INIX-570): Swift Build's VerifyModule task (SWBUniversalPlatform/Specs/ClangVerifier.xcspec, ENABLE_MODULE_VERIFIER)
on a framework, as it runs for Kingfisher.framework in the Kingfisher demo workspace:

  modules-verifier FRAMEWORK --clang CLANG --diagnostic-filename-map MAP --sdk SDK --intermediates-directory DIR --target TRIPLE... --language L... --standard S...

The task is a check: it writes nothing into the product. Like Apple's tool, the stand-in imports the framework's module in a fresh translation unit for every
target, language and matching standard, with the given clang and SDK and modules on, and fails with clang's diagnostics when one does not compile.
Objective-C and Objective-C++ are checked; a C or C++ language (whose test is a textual include of every public header) is refused rather than guessed.
"""
import os, subprocess, sys

VALUED = {"--clang", "--diagnostic-filename-map", "--sdk", "--intermediates-directory", "--target", "--language", "--standard"}
LANG = {"objective-c": ("objective-c", "m", False), "objective-c++": ("objective-c++", "mm", True)}


def fail(msg): print(f"modules-verifier: error: {msg}", file=sys.stderr); sys.exit(1)


def main(argv):
    pos, o, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a in VALUED:
            if i + 1 >= len(argv): fail(f"{a} needs a value")
            o.setdefault(a, []).append(argv[i + 1]); i += 2
        elif a.startswith("-"): fail(f"unsupported option {a} (3.INIX-570 stand-in)")
        else: pos.append(a); i += 1
    if len(pos) != 1 or not pos[0].endswith(".framework"): fail("expected one .framework path")
    fw = os.path.abspath(pos[0]); name = os.path.basename(fw)[:-len(".framework")]
    for k in ("--clang", "--sdk", "--intermediates-directory", "--target", "--language"):
        if k not in o: fail(f"{k} is required")
    if not os.path.isfile(os.path.join(fw, "Modules/module.modulemap")): fail(f"{fw} has no Modules/module.modulemap")
    langs = o["--language"]
    odd = [l for l in langs if l not in LANG]
    if odd: fail(f"unsupported language {', '.join(odd)}: only objective-c and objective-c++ are checked on Linux (3.INIX-570)")
    std = o.get("--standard", [])
    work = os.path.abspath(o["--intermediates-directory"][-1]); os.makedirs(work, exist_ok=True)
    bad = 0
    for target in o["--target"]:
        for lang in langs:
            x, ext, cxx = LANG[lang]
            stds = [s for s in std if ("++" in s) == cxx] or [None]
            for s in stds:
                d = os.path.join(work, target, lang, s or "default"); os.makedirs(d, exist_ok=True)
                src = os.path.join(d, f"Test.{ext}"); open(src, "w").write(f"@import {name};\n")
                cmd = [o["--clang"][-1], "-fsyntax-only", "-fmodules", "-fmodules-cache-path=" + os.path.join(work, "ModuleCache"), "-isysroot", o["--sdk"][-1],
                       "-F", os.path.dirname(fw), "-target", target, "-x", x] + ([f"-std={s}"] if s else []) + [src]
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode:
                    bad += 1; sys.stderr.write(r.stderr)
                    print(f"modules-verifier: error: {name}.framework does not build as a module for {target}, {lang}{', ' + s if s else ''}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
