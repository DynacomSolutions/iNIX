#!/usr/bin/env python3 -I
"""Offline self-test of the metal and metallib stand-ins (4.INIX-169); needs no Wine, no Apple binary, no user namespace.
A fake `wine` plays metal.exe and metallib.exe, a fake `7zz` unpacks a fake installer, a fake `unshare` and the real `timeout` stand in for the namespace wrapper.
Checks the command wrapping (unshare -U -n), argument handling (-isysroot dropped, -std=macos-metal3.x normalized), CLI entrypoint, the dependency file and diagnostics rewritten to Unix paths, and that every missing piece
(Wine, installer, hash not pinned, bad signature, 7-Zip, unshare, tool inside the unpack) is a clear `metal: error:` with exit 1 and no output file."""
import contextlib, hashlib, io, json, os, pathlib, stat, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import standin, toolchain

FAKE_WINE = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[0] == "--version": print(os.environ.get("FAKE_WINE_VERSION", "wine-10.0")); sys.exit(0)
if a[0] == "wineboot":
    os.makedirs(os.environ["WINEPREFIX"], exist_ok=True); open(os.path.join(os.environ["WINEPREFIX"], "system.reg"), "w").close(); sys.exit(0)
exe, args = os.path.basename(a[0]), a[1:]
open(os.environ["FAKE_LOG"], "a").write(json.dumps([exe, *args]) + "\n")
if "--version" in args: print("Apple metal version fake"); sys.exit(0)
if exe == "TextureConverter.exe":  # 4.INIX-232: writes --output unless the input is called silent-error (exit 0 with an Error: line, as the real tool does for EXR output) or crash (exit 5)
    o = [x[9:] for x in args if x.startswith("--output=")][0]
    if any("crash" in x for x in args): sys.exit(5)
    if any("silent-error" in x for x in args): print("Error: EXR File format does not support compression format atcFormatRgba32F"); sys.exit(0)
    open(o, "wb").write(b"KTX"); sys.exit(0)
o = args[args.index("-o") + 1]
if exe == "metal.exe" and "-c" in args:
    src = [x for x in args if x.endswith(".metal")][0]
    if "SYNTAX_ERROR" in open(src).read():
        print("Z:" + src.replace("/", "\\") + ":4:12: error: expected expression", file=sys.stderr); sys.exit(1)
    if "PAIR" in open(src).read():  # 4.INIX-200: succeed only when the other PAIR compile is running at the same time
        import time
        d, me = os.path.dirname(os.environ["FAKE_LOG"]), os.path.basename(src)
        open(os.path.join(d, me + ".start"), "w").close()
        other = os.path.join(d, ("p2" if me == "p1.metal" else "p1") + ".metal.start")
        for _ in range(60):
            if os.path.exists(other): break
            time.sleep(0.05)
        else: sys.exit(3)
    if "-MF" in args: open(args[args.index("-MF") + 1], "w").write("dependencies: \\\n  " + src.replace("/", "\\") + " \\\n  Z:\\opt\\metal\\module.modulemap\n")
    open(o, "w").write("AIR")
else:
    open(o, "w").write("LIB:" + ",".join(x for x in args if x.endswith(".air")))
'''
FAKE_WINESERVER = '''#!/bin/sh\necho "$@" >> "$FAKE_LOG.server"\n'''
FAKE_7Z = r'''#!/usr/bin/env python3
import os, sys
out = [x for x in sys.argv if x.startswith("-o")][0][2:]
if "BROKEN" in open(sys.argv[-1]).read(): sys.exit(2)
os.makedirs(out + "/bin"); open(out + "/bin/metal.exe", "w").close(); open(out + "/bin/metallib.exe", "w").close()
'''


def script(path, text):
    path.write_text(text); path.chmod(path.stat().st_mode | stat.S_IXUSR)


def run(tool, args):
    err, out = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        rc = standin.main(tool, args)
    return rc, err.getvalue(), out.getvalue()


def main():
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t); (t / "bin").mkdir(); (t / "inst").mkdir(); (t / "src").mkdir()
        script(t / "bin/wine", FAKE_WINE); script(t / "bin/7zz", FAKE_7Z)
        script(t / "bin/wineserver", FAKE_WINESERVER)
        script(t / "bin/unshare", '#!/bin/sh\n[ "$1" = "-U" ] && [ "$3" = "-n" ] || { echo "bad unshare args: $*" >&2; exit 97; }\nshift 3\nexec "$@"\n')
        installer = t / "inst/Metal_Developer_Tools9.9Windows.exe"; installer.write_bytes(b"MZ fake installer\n")
        sha = hashlib.sha256(installer.read_bytes()).hexdigest()
        good = t / "src/Good.metal"; good.write_text("kernel void k() {}\n")
        bad = t / "src/Bad.metal"; bad.write_text("SYNTAX_ERROR\n")
        base = {"PATH": f"{t / 'bin'}:{os.environ['PATH']}", "HOME": str(t), "INIX_WINE": str(t / "bin/wine"), "INIX_7Z": str(t / "bin/7zz"), "INIX_METAL_INSTALLER": str(t / "inst"),
                "INIX_METAL_CACHE": str(t / "cache"), "FAKE_LOG": str(t / "fake.log"), "INIX_METAL_LOG": str(t / "wine.jsonl")}
        os.environ.clear(); os.environ.update(base)
        fails = []
        ok = lambda n, c, why="": (print(("ok   " if c else "FAIL ") + n + ("" if c else f" [{why}]")), None if c else fails.append(n))
        # 0. translate() argument normalization (Metal 3.x / 4.x std flag)
        ok("translate drops -isysroot and -isysroot=", standin.translate(["-isysroot", "/sdk", "-isysroot=/sdk2", "-x", "metal"]) == ["-x", "metal"])
        ok("translate normalizes -std=macos-metal3.x and osx-metal3.x",
           standin.translate(["-std=macos-metal3.0", "-std=macos-metal3.1", "-std=macos-metal3.2", "-std=osx-metal3.2", "-std=macos-metal4.0", "-std", "macos-metal3.2"])
           == ["-std=metal3.0", "-std=metal3.1", "-std=metal3.2", "-std=metal3.2", "-std=metal4.0", "-std", "metal3.2"])
        ok("translate keeps -std=macos-metal2.4 and -std=metal3.2 unchanged",
           standin.translate(["-std=macos-metal2.4", "-std=metal3.2"]) == ["-std=macos-metal2.4", "-std=metal3.2"])
        # 1. not pinned
        rc, err, _ = run("metal", ["-c", str(good), "-o", str(t / "a.air")])
        ok("an installer whose hash is not pinned is refused", rc == 1 and "metal: error: Apple Metal Developer Tools for Windows installer not found (hash not pinned" in err and not (t / "a.air").exists())
        toolchain.PINNED[sha] = "fake 9.9"
        # 2. bad signature
        toolchain.verify_signature = lambda p: "digest mismatch"
        rc, err, _ = run("metal", ["-c", str(good), "-o", str(t / "a.air")])
        ok("a failed Authenticode check stops before unpacking", rc == 1 and "Authenticode check of Metal_Developer_Tools9.9Windows.exe failed" in err and not (t / "cache" / sha / "unpack").exists())
        toolchain.verify_signature = lambda p: None
        # 3. missing wine / 7-Zip / unshare
        os.environ["INIX_WINE"] = str(t / "nowine")
        rc, err, _ = run("metal", ["-c", str(good), "-o", str(t / "a.air")]); ok("a missing Wine is an error", rc == 1 and f"INIX_WINE={t / 'nowine'} is not an executable" in err)
        del os.environ["INIX_WINE"]; os.environ["PATH"] = "/nonexistent"
        rc, err, _ = run("metal", ["--version"]); ok("no Wine on PATH is an error naming INIX_WINE", rc == 1 and "wine not found: install it or set INIX_WINE" in err)
        os.environ["PATH"] = base["PATH"]; os.environ["INIX_WINE"] = base["INIX_WINE"]
        os.environ["INIX_7Z"] = str(t / "no7z")
        rc, err, _ = run("metal", ["-c", str(good), "-o", str(t / "a.air")]); ok("a missing 7-Zip is an error", rc == 1 and "INIX_7Z" in err and not (t / "cache" / sha / "ok.json").exists())
        os.environ["INIX_7Z"] = base["INIX_7Z"]
        (t / "inst2").mkdir(); (t / "inst2" / installer.name).write_bytes(b"MZ BROKEN\n"); toolchain.PINNED[hashlib.sha256(b"MZ BROKEN\n").hexdigest()] = "broken"
        os.environ["INIX_METAL_INSTALLER"] = str(t / "inst2")
        rc, err, _ = run("metal", ["-c", str(good), "-o", str(t / "a.air")]); ok("a failing unpack is an error", rc == 1 and "unpacking" in err)
        os.environ["INIX_METAL_INSTALLER"] = base["INIX_METAL_INSTALLER"]
        # 4. compile through the namespace wrapper
        rc, err, _ = run("metal", ["-c", "-std=macos-metal3.2", "-target", "air64-apple-ios17.0", "-isysroot", "/sdk", "-MMD", "-MT", "dependencies", "-MF", str(t / "a.dat"), str(good), "-o", str(t / "a.air")])
        ok("a compile succeeds and writes the output", rc == 0 and (t / "a.air").read_text() == "AIR", err)
        calls = [json.loads(l) for l in (t / "fake.log").read_text().splitlines() if "wineboot" not in l]
        ok("-isysroot is dropped and -std=macos-metal3.2 is normalized, everything else passes through", "-isysroot" not in calls[-1] and "/sdk" not in calls[-1] and calls[-1][:5] == ["metal.exe", "-c", "-std=metal3.2", "-target", "air64-apple-ios17.0"])
        wrapped = [json.loads(l) for l in (t / "wine.jsonl").read_text().splitlines()]
        ok("every Wine run is `unshare -U --map-user=UID -n timeout N wine`", wrapped and all(w[:2] == ["unshare", "-U"] and w[2] == f"--map-user={os.getuid()}" and w[3:5] == ["-n", "timeout"] for w in wrapped))
        dep = (t / "a.dat").read_text()
        ok("the dependency file has Unix paths and keeps its continuations", f"{good} \\\n" in dep and "\n  /opt/metal/module.modulemap\n" in dep and "\\home" not in dep and "Z:" not in dep, dep)
        # 4b. 4.INIX-200: parallel runs and the kept-alive Wine server
        srv = (t / "fake.log.server").read_text().split()
        ok("each tool run first starts a persistent Wine server (default 20 s) next to wine", srv and set(srv) == {"-p20"}, str(srv))
        ok("the kept-alive server start is wrapped in the offline namespace too", any(w[6:7] and w[6].endswith("/wineserver") and w[:5] == ["unshare", "-U", f"--map-user={os.getuid()}", "-n", "timeout"] for w in map(json.loads, (t / "wine.jsonl").read_text().splitlines())))
        os.environ["INIX_METAL_KEEPALIVE"] = "0"; (t / "fake.log.server").unlink()
        rc, err, _ = run("metal", ["-c", str(good), "-o", str(t / "k.air")]); ok("INIX_METAL_KEEPALIVE=0 starts no server", rc == 0 and not (t / "fake.log.server").exists(), err)
        del os.environ["INIX_METAL_KEEPALIVE"]
        import concurrent.futures
        for n in ("p1", "p2"): (t / "src" / f"{n}.metal").write_text("PAIR\n")
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            rcs = list(ex.map(lambda n: toolchain.run_tool("metal.exe", ["-c", str(t / "src" / f"{n}.metal"), "-o", str(t / f"{n}.air")], os.environ)[0], ("p1", "p2")))
        ok("two tool runs on one prefix overlap (no per-prefix lock)", rcs == [0, 0], str(rcs))
        # 4c. 4.INIX-232: TextureConverter behind the guard
        n0 = len((t / "fake.log").read_text().splitlines())
        for args, why in ((["--compression_format=ASTC4x4", "--compressor=STB", "--output=x.ktx2", "a.png"], "compressor STB cannot write ASTC4x4"), (["--compression_format=BOGUS", "--output=x.ktx2", "a.png"], "not a compressed format"),
                          (["--compression_format=BC7", "--output=x.ktx2", "a.exr"], "BC7 from a float source"), (["--compression_format=BC7", "--output=x.ktx2", "a.png", "b.png"], "several inputs"),
                          (["--compression_format=BC7", "--mipmap_filter=Mitchell", "--output=x.ktx2", "a.png"], "only Box, Kaiser, Triangle"), (["--compression_format=BC7", "--output=x.exr", "a.png"], "EXR output works only as")):
            rc, err, _ = run("TextureConverter", args); ok("the guard refuses: " + why, rc == 1 and why in err and not os.path.exists("x.ktx2"), err)
        ok("a refused command line never starts Wine", len((t / "fake.log").read_text().splitlines()) == n0)
        # 4.INIX-601: a valid pair is run by tc27 (scripts/texture-native), not by Wine; without INIX_TC27 the stand-in says so
        rc, err, _ = run("TextureConverter", ["--compression_format=BC6U", "--compressor=NVTT", "--output=t.ktx2", "a.exr"]); ok("a valid pair needs the native tc27", rc == 1 and "INIX_TC27" in err, err)
        # 5. link and metallib
        rc, err, _ = run("metal", ["-target", "air64-apple-ios17.0", "-o", str(t / "d.metallib"), str(t / "a.air")]); ok("metal links .air files", rc == 0 and (t / "d.metallib").read_text() == f"LIB:{t / 'a.air'}", err)
        rc, err, _ = run("metallib", [str(t / "a.air"), "-o", str(t / "e.metallib")]); ok("metallib runs metallib.exe", rc == 0 and json.loads((t / "fake.log").read_text().splitlines()[-1])[0] == "metallib.exe")
        rc, _, out = run("metal", ["--version"]); ok("--version goes to standard output", rc == 0 and out.startswith("Apple metal version"))
        # 5b. direct CLI entrypoint (`python3 -I scripts/metal-wine/standin.py <tool> [args...]`)
        p_usage = subprocess.run([sys.executable, "-I", str(HERE / "standin.py")], capture_output=True, text=True, env=os.environ)
        ok("CLI entrypoint without tool exits 2 with usage", p_usage.returncode == 2 and "usage:" in p_usage.stderr, p_usage.stderr)
        p_bad_tool = subprocess.run([sys.executable, "-I", str(HERE / "standin.py"), "../../evil"], capture_output=True, text=True, env=os.environ)
        ok("CLI entrypoint rejects non-allowlisted tool name", p_bad_tool.returncode == 2 and "unsupported tool" in p_bad_tool.stderr, p_bad_tool.stderr)
        p_cli = subprocess.run([sys.executable, "-I", str(HERE / "standin.py"), "metal", "--version"], capture_output=True, text=True, env=os.environ)
        ok("CLI entrypoint runs standin.py metal and reports unpinned installer error",
           p_cli.returncode == 1 and "metal: error: Apple Metal Developer Tools for Windows installer not found" in p_cli.stderr, p_cli.stderr)
        cli_runpy = (
            f"import runpy, sys; sys.path.insert(0, {str(HERE)!r}); import toolchain; "
            f"toolchain.PINNED[{sha!r}] = 'fake 9.9'; "
            f"sys.argv = [{str(HERE / 'standin.py')!r}, 'metal', '--version']; "
            f"runpy.run_path({str(HERE / 'standin.py')!r}, run_name='__main__')"
        )
        p_cli_ok = subprocess.run([sys.executable, "-I", "-c", cli_runpy], capture_output=True, text=True, env=os.environ)
        ok("CLI entrypoint __main__ dispatches metal --version to stdout",
           p_cli_ok.returncode == 0 and p_cli_ok.stdout.startswith("Apple metal version"), p_cli_ok.stderr)
        # 6. diagnostics
        rc, err, _ = run("metal", ["-c", str(bad), "-o", str(t / "b.air")])
        ok("a syntax error keeps Apple's diagnostic with a Unix path and exits non-zero", rc == 1 and f"{bad}:4:12: error: expected expression" in err and "Z:" not in err and not (t / "b.air").exists(), err)
        # 7. the namespace wrapper itself is required (unless INIX_METAL_NO_UNSHARE=1)
        os.environ["PATH"] = str(t / "nowrap")
        (t / "nowrap").mkdir(); os.symlink(t / "bin/wine", t / "nowrap/wine")
        rc, err, _ = run("metal", ["--version"]); ok("a host without unshare is an error", rc == 1 and "unshare not found" in err, err)
        os.environ["PATH"] = base["PATH"]
        os.environ["INIX_METAL_NO_UNSHARE"] = "1"
        cli_log = t / "no-unshare.jsonl"
        os.environ["INIX_METAL_LOG"] = str(cli_log)
        rc, err, _ = run("metal", ["--version"])
        ns_cmds = [json.loads(l) for l in cli_log.read_text().splitlines()] if cli_log.exists() else []
        ok("INIX_METAL_NO_UNSHARE=1 skips unshare and runs timeout directly", rc == 0 and ns_cmds and all(w[0] == "timeout" for w in ns_cmds), f"rc={rc} cmds={ns_cmds}")
        del os.environ["INIX_METAL_NO_UNSHARE"]
        os.environ["INIX_METAL_LOG"] = base["INIX_METAL_LOG"]
        # 7b. cache keys (10.INIX-294): entries are keyed by the installer's SHA-256; a valid-looking entry under another key must never be used
        alien = "ab" * 32
        (t / "cache" / alien / "unpack/bin").mkdir(parents=True); (t / "cache" / alien / "unpack/bin/metal.exe").write_text("ALIEN"); (t / "cache" / alien / "ok.json").write_text(json.dumps({"sha256": alien}))
        bindir, _, _ = toolchain.ensure(os.environ); ok("with the installer given, an alien-key entry is ignored", bindir == t / "cache" / sha / "unpack/bin", str(bindir))
        mism = t / "cache" / sha / "ok.json"; good_ok = mism.read_text(); mism.write_text(json.dumps({"sha256": alien}))
        del os.environ["INIX_METAL_INSTALLER"]; os.environ["HOME"] = str(t / "nohome")
        try: toolchain.ensure(os.environ); picked = True
        except toolchain.ToolError: picked = False
        ok("without an installer, an ok.json whose sha256 differs from its directory key and an unpinned alien key are refused", not picked)
        mism.write_text(good_ok)
        bindir, _, _ = toolchain.ensure(os.environ); ok("without an installer, the pinned and marked entry is still used", bindir == t / "cache" / sha / "unpack/bin", str(bindir))
        ok("verified_cache (4.INIX-384) returns the pinned, marked key without an installer", toolchain.verified_cache(os.environ) == sha)
        env2 = {**os.environ, "INIX_METAL_CACHE": str(t / "emptycache")}
        try: toolchain.verified_cache(env2); got = ""
        except toolchain.ToolError as ex: got = str(ex)
        ok("verified_cache on a missing cache is a clear error", "no verified Metal cache under" in got and "INIX_METAL_CACHE" in got, got)
        os.environ["INIX_METAL_INSTALLER"] = base["INIX_METAL_INSTALLER"]; os.environ["HOME"] = base["HOME"]
        # 7c. Wine prefix keys (10.INIX-369, 10.INIX-370): a prefix from another Wine or host must never be reused
        _, pfx, _ = toolchain.ensure(os.environ); d = t / "cache" / sha
        pj = json.loads((pfx / "prefix.json").read_text())
        ok("the prefix is keyed by host and Wine and records both", pfx.parent == d and pfx.name.startswith("prefix-" + toolchain.platform.machine() + "-") and pj == {"host": toolchain.platform.machine(), "wine": "wine-10.0"}, str(pj))
        (pfx / "marker").write_text("mine")
        os.environ["FAKE_WINE_VERSION"] = "wine-9.0"; toolchain._WINE_VERSIONS.clear()
        _, pfx2, _ = toolchain.ensure(os.environ)
        ok("another Wine version misses the cache: a new prefix is built and the old one is untouched", pfx2 != pfx and (pfx2 / "system.reg").exists() and not (pfx2 / "marker").exists() and (pfx / "marker").exists())
        os.environ["FAKE_WINE_VERSION"] = "wine-10.0"; toolchain._WINE_VERSIONS.clear()
        _, pfx3, _ = toolchain.ensure(os.environ); ok("the original Wine finds its own prefix again", pfx3 == pfx and (pfx / "marker").exists())
        # a prefix of another Wine planted under this Wine's name (valid files, wrong identity) is rebuilt, not reused
        (pfx / "prefix.json").write_text(json.dumps({"host": toolchain.platform.machine(), "wine": "wine-9.0"}))
        _, pfx4, _ = toolchain.ensure(os.environ)
        ok("a planted prefix with another Wine's identity is discarded and rebuilt", pfx4 == pfx and not (pfx / "marker").exists() and json.loads((pfx / "prefix.json").read_text())["wine"] == "wine-10.0")
        # a prefix cache copied from a foreign host architecture is at another path and is not used
        foreign = "aarch64" if toolchain.platform.machine() != "aarch64" else "x86_64"
        fp, _ = toolchain.prefix_for(d, os.environ["INIX_WINE"], foreign)
        ok("a foreign-host prefix has another path than this host's", fp != pfx and foreign in fp.name)
        # a Wine that cannot report its version is an error
        toolchain._WINE_VERSIONS.clear(); os.environ["FAKE_WINE_VERSION"] = ""
        try: toolchain.ensure(os.environ); got = ""
        except toolchain.ToolError as ex: got = str(ex)
        ok("a Wine without a version cannot key a prefix", "--version failed" in got, got)
        del os.environ["FAKE_WINE_VERSION"]; toolchain._WINE_VERSIONS.clear()
        # 8. helpers
        ok("unixify keeps unrelated backslashes", toolchain.unixify(r"Z:\a\b.metal: \n Z:\c") == r"/a/b.metal: \n /c")
    if fails: sys.exit("self-test failed: " + "; ".join(fails))
    print("self-test ok")


if __name__ == "__main__":
    main()
