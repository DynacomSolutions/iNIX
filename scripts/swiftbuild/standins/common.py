"""Shared helpers for the INIX-078 tool stand-ins (stdlib only)."""
import os, sys

VERSION_XML = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
               '<plist version="1.0"><dict><key>com.apple.{tool}.version</key><dict><key>bundle-version</key><string>{bundle}</string>'
               '<key>short-bundle-version</key><string>{short}</string></dict></dict></plist>\n')


def die(path, msg, code=1):
    """Swift Build parses `PATH: error: MESSAGE` (AssetCatalogCompiler.xcspec CommandOutputParser) and turns it into a build error."""
    print(f"{path}: error: {msg}", file=sys.stderr)
    sys.exit(code)


def dependency_info(version, inputs, outputs):
    """Swift Build's dependency-info format (SWBUtil/DependencyInfo.swift): records `opcode string NUL`; 0x00 version, 0x10 input, 0x40 output."""
    rec = lambda op, s: bytes([op]) + s.encode() + b"\0"
    return rec(0, version) + b"".join(rec(0x10, os.path.abspath(i)) for i in inputs) + b"".join(rec(0x40, os.path.abspath(o)) for o in outputs)


def parse_args(argv, valued, flags, tool):
    """Tiny parser: returns (options dict of lists, positionals). An option outside `valued` and `flags` is an explicit error, never ignored."""
    opts, pos, i = {}, [], 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and "=" in a and a.split("=", 1)[0] in valued:
            opts.setdefault(a.split("=", 1)[0], []).append(a.split("=", 1)[1])
        elif a in valued:
            if i + 1 >= len(argv): die(tool, f"missing value for {a}")
            opts.setdefault(a, []).append(argv[i + 1]); i += 1
        elif a in flags: opts.setdefault(a, []).append(True)
        elif a.startswith("-") and len(a) > 1: die(tool, f"unsupported option {a} (INIX-078 stand-in)")
        else: pos.append(a)
        i += 1
    return opts, pos
