#!/usr/bin/env python3
"""A local byte-level reference for the general front end: the Windows Metal tools under Wine compile a corpus file (metal.exe, then metallib.exe), the result is cached, and the
per-function bitcode is compared with what gen.py writes when it uses the Windows tools' own compiler ident. The Mac stays the oracle for the gate (oracle540.sh); this is the loop
that is fast enough to develop against (about 15 s a file)."""
import hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "metal-wine"))
import metal, toolchain

ROOT = os.path.join(HERE, "..", "..")
CORPUS = os.path.join(ROOT, "examples/metal-real-corpus")
CACHE = os.environ.get("INIX_REF_CACHE", "/var/tmp/inix-540/ref")
WINE_PLATFORM = {"ident": "Apple metal version 32023.850 (metalfe-custom-windows)", "xver": b"32023.850.1"}


def project_of(path):
    pins = json.load(open(os.path.join(CORPUS, "pins.json")))
    for p in pins["projects"]:
        root = os.path.join(CORPUS, p["name"])
        if os.path.abspath(path).startswith(os.path.abspath(root) + os.sep): return p, root
    raise KeyError(path)


def include_flags(path):
    p, root = project_of(path)
    inc = {root} | {os.path.dirname(os.path.join(root, x["path"])) for x in p["files"] + p.get("headers", [])}
    return [x for d in sorted(inc) for x in ("-I", d)]


def library(path, platform_flags=("-mmacosx-version-min=26.0",), defines=()):
    """{function name: bitcode} from the Windows tools, cached."""
    key = hashlib.sha1((os.path.abspath(path) + repr(platform_flags) + repr(defines) + open(path, "rb").read().hex()[:64]).encode()).hexdigest()
    os.makedirs(CACHE, exist_ok=True); lib = os.path.join(CACHE, key + ".metallib"); air = os.path.join(CACHE, key + ".air")
    if not os.path.exists(lib):
        rc, text = toolchain.run_tool("metal.exe", [*platform_flags, *include_flags(path), *[f"-D{d}" for d in defines], "-c", path, "-o", air], env=os.environ, timeout=300)
        if rc: raise metal.Unsupported(f"the Windows front end refuses the file: {text.strip().splitlines()[-1] if text.strip() else rc}")
        rc, text = toolchain.run_tool("metallib.exe", ["--split-module", air, "-o", lib], env=os.environ, timeout=300)
        if rc: raise metal.Unsupported(f"the Windows linker refuses the file: {text.strip().splitlines()[-1] if text.strip() else rc}")
    p = metal.parse(open(lib, "rb").read())
    return {f["name"]: f["bitcode"] for f in (p.get("functions") or [p])}, p
