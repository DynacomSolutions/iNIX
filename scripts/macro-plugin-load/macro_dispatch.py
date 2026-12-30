#!/usr/bin/env python3
"""Plugin server that routes Swift macro requests to one of several backend servers (INIX-098).

The Swift compiler talks to one `swift-plugin-server` per `-external-plugin-path <dir>#<server>`.
Wire format (swift-syntax SwiftCompilerPluginMessageHandling): an 8-byte little-endian length, then JSON.
Every request gets exactly one response and the plugin never calls back, so a proxy can route by module:
`loadPluginLibrary.moduleName` and `expand*Macro.macro.moduleName` pick the backend, all else goes to the default.
A route key `<module>.<type>` (3.INIX-556: `PreviewsMacros.KitViewMacro`) sends only that macro type, before the module's own route.
A routed `loadPluginLibrary` is answered here (an executable plugin has nothing to load).

Config: `macro-dispatch.json` beside this file (resolved through symlinks):
  {"default": "OpenAppleMacrosServer", "routes": {"SwiftDataMacros": "AppleMacrosPlugin", ...}}
Backend paths are relative to the config directory. Backends start on first use.
An optional `"env": {"NAME": "value"}` is added to the backends' environment. The frontend starts this server with an
empty environment, so a setting for a backend (3.INIX-556: INIX_PREVIEWS_MACROS_XCODE) must come from this file.
"""
import json, os, struct, subprocess, sys


def read_frame(f):
    h = f.read(8)
    if len(h) < 8:
        return None
    n = struct.unpack("<Q", h)[0]
    b = f.read(n)
    if len(b) < n:
        raise EOFError("short frame")
    return b


def write_frame(f, b):
    f.write(struct.pack("<Q", len(b)) + b)
    f.flush()


def route(msg, routes):
    """Module name a host message is about, or None."""
    (kind, body), = msg.items()
    if kind == "loadPluginLibrary":
        return routes.get(body.get("moduleName"))
    if kind in ("expandFreestandingMacro", "expandAttachedMacro"):
        m = body["macro"]
        mod = m.get("moduleName", "")
        return routes.get(f'{mod}.{m.get("typeName", "")}') or routes.get(mod)
    return None


def serve(cfg_path, inp, out):
    base = os.path.dirname(cfg_path)
    cfg = json.load(open(cfg_path))
    procs = {}

    def backend(rel):
        if rel not in procs:
            procs[rel] = subprocess.Popen([os.path.join(base, rel)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          env={**os.environ, **cfg.get("env", {})})
        return procs[rel]

    try:
        while True:
            raw = read_frame(inp)
            if raw is None:
                return 0
            msg = json.loads(raw)
            rel = route(msg, cfg["routes"])
            if rel and "loadPluginLibrary" in msg:  # executable plugins answer "unimplemented"; the module is built in, so accept
                write_frame(out, json.dumps({"loadPluginLibraryResult": {"loaded": True, "diagnostics": []}}).encode())
                continue
            rel = rel or cfg["default"]
            p = backend(rel)
            write_frame(p.stdin, raw)
            resp = read_frame(p.stdout)
            if resp is None:
                raise EOFError(f"backend {rel} closed its output")
            write_frame(out, resp)
    finally:
        for p in procs.values():
            try:
                p.stdin.close()
            except OSError:
                pass
            p.wait()


if __name__ == "__main__":
    sys.exit(serve(os.path.join(os.path.dirname(os.path.realpath(__file__)), "macro-dispatch.json"),
                   sys.stdin.buffer, sys.stdout.buffer))
