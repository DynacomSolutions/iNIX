"""Find, verify, unpack and run Apple's Metal Developer Tools for Windows under Wine, for the build pipeline (4.INIX-169). Standard library only.

Nothing is fetched: the owner's installer (4.INIX-107, never committed), a Wine build and 7-Zip must already exist. Every failure is a ToolError with a
message that names what is missing and how to supply it; there is no silent fallback to another route.

Environment (the DEVELOPER_DIR launchers bake the values they were given, because Swift Build does not pass its own environment on):
  INIX_METAL_INSTALLER  the installer file, or a directory searched for Metal_Developer_Tools*.exe (also ~/Downloads); the SHA-256 must be pinned in PINNED
  INIX_METAL_CACHE      cache root (default $XDG_CACHE_HOME/inix/metal-wine); holds <sha256>/{ok.json,unpack,prefix-<host>-<wine>}
                        unpack is the Windows PE payload of the installer (host independent, keyed by the installer hash); a Wine prefix is not, so it is keyed by the host architecture
                        and the Wine version (10.INIX-369, 10.INIX-370) and holds prefix.json recording both. A prefix from another host or Wine is never reused.
  INIX_WINE             wine binary (default: wine on PATH)
  INIX_7Z               7-Zip binary (default: 7zz, 7z or 7za on PATH)
  INIX_METAL_LOG        file that gets one JSON line (the full command line, including unshare) per tool run
  INIX_METAL_KEEPALIVE  seconds a Wine server (and with it the Wine session: services, wineboot) stays up after the last tool run (default 20, 0 = Wine's own 3 s); 4.INIX-200
Each tool run is `unshare -U --map-user=UID -n` (a user and network namespace with only a down loopback, no sudo) under `timeout`.
Tool runs share one prefix and one Wine server and run in parallel (4.INIX-200): the server only brokers the processes, each tool process is in its own offline namespace.
"""
import fcntl, hashlib, json, os, pathlib, platform, re, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
PINNED = {"f6f24c4b1fecd69f9495d302837b0edc55b2c4a209ba072e53dd9b5d00c6327e": "Metal Developer Tools 6.2 for Windows (metal 32023.850)"}
SEARCH_NAME = "Metal_Developer_Tools*.exe"


class ToolError(Exception):
    pass


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def cache_root(env=os.environ):
    if env.get("INIX_METAL_CACHE"):
        return pathlib.Path(env["INIX_METAL_CACHE"])
    base = env.get("XDG_CACHE_HOME") or (os.path.join(env["HOME"], ".cache") if env.get("HOME") else None)
    if not base:
        raise ToolError("neither INIX_METAL_CACHE, XDG_CACHE_HOME nor HOME is set; set INIX_METAL_CACHE to a writable directory")
    return pathlib.Path(base) / "inix" / "metal-wine"


def find_installer(env=os.environ):
    """The installer whose SHA-256 is pinned, searched in INIX_METAL_INSTALLER (file or directory) and ~/Downloads."""
    cands, given = [], env.get("INIX_METAL_INSTALLER")
    if given:
        p = pathlib.Path(given)
        if p.is_file(): cands = [p]
        elif p.is_dir(): cands = sorted(p.glob(SEARCH_NAME))
        else: raise ToolError(f"INIX_METAL_INSTALLER={given} does not exist")
    elif env.get("HOME"):
        cands = sorted((pathlib.Path(env["HOME"]) / "Downloads").glob(SEARCH_NAME))
    seen = []
    for c in cands:
        s = _sha(c)
        if s in PINNED: return c, s
        seen.append(f"{c.name} {s}")
    raise ToolError("Apple Metal Developer Tools for Windows installer not found" + (f" (hash not pinned: {'; '.join(seen)})" if seen else "")
                    + ". Download Metal_Developer_Tools*Windows.exe with an Apple sign-in and set INIX_METAL_INSTALLER to it (pinned sha256: " + ", ".join(PINNED) + ")")


def which(env, var, names):
    if env.get(var):
        p = shutil.which(env[var])
        if not p: raise ToolError(f"{var}={env[var]} is not an executable")
        return p
    for n in names:
        if shutil.which(n): return shutil.which(n)
    raise ToolError(f"{names[0]} not found: install it or set {var}")


class lock:
    def __init__(self, path):
        pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.f = open(path, "a+")
    def __enter__(self):
        fcntl.flock(self.f, fcntl.LOCK_EX); return self
    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN); self.f.close()


def verify_signature(inst):
    """None when scripts/metal-wine/authenticode.py accepts the installer (Apple-signed, digest and signature valid), else the tool's output."""
    with tempfile.TemporaryDirectory() as t:
        r = subprocess.run([sys.executable, "-I", str(HERE / "authenticode.py"), str(inst), t], capture_output=True, text=True)
    return None if r.returncode == 0 else (r.stdout[-300:] + r.stderr[-300:]).strip() or f"exit {r.returncode}"


def _marked(ok, sha):
    try: return json.loads(ok.read_text()).get("sha256") == sha
    except (OSError, ValueError, AttributeError): return False


def verified_cache(env=os.environ):
    """SHA-256 of a pinned, verified unpacked entry (ok.json marks it) under the cache root, so no installer is needed; else a ToolError saying what to supply."""
    root = cache_root(env)
    marks = [m for m in sorted(root.glob("*/ok.json")) if m.parent.name in PINNED and _marked(m, m.parent.name)] if root.is_dir() else []  # 10.INIX-294: an entry under another key is not ours
    if not marks: raise ToolError(f"no verified Metal cache under {root} (expected <pinned sha256>/ok.json): set INIX_METAL_CACHE to one, or INIX_METAL_INSTALLER to the installer")
    return marks[-1].parent.name


_WINE_VERSIONS = {}


def wine_version(wine):
    """`wine --version` (for example wine-10.0), cached per binary path. A Wine that will not report its version is an error: its prefix cannot be keyed."""
    if wine not in _WINE_VERSIONS:
        try: r = subprocess.run([wine, "--version"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e: raise ToolError(f"{wine} --version failed: {e}")
        v = r.stdout.strip()
        if r.returncode != 0 or not v: raise ToolError(f"{wine} --version failed (rc={r.returncode}): {(r.stdout + r.stderr)[-300:]}")
        _WINE_VERSIONS[wine] = v
    return _WINE_VERSIONS[wine]


def prefix_for(d, wine, host=None):
    """(prefix directory, its identity). The directory name holds the host architecture and a hash of the Wine version, so another host or Wine misses the cache."""
    ident = {"host": host or platform.machine() or "unknown", "wine": wine_version(wine)}
    return d / f"prefix-{ident['host']}-{hashlib.sha256(ident['wine'].encode()).hexdigest()[:12]}", ident


def ensure(env=os.environ):
    """(tools bin directory, WINEPREFIX, wine binary). Verifies and unpacks the installer once per cache; later calls only read ok.json."""
    wine = which(env, "INIX_WINE", ["wine"])
    root = cache_root(env)
    try:
        inst, sha = find_installer(env)
    except ToolError as e:
        if env.get("INIX_METAL_INSTALLER"): raise
        try: sha = verified_cache(env)  # no installer given, but a verified unpacked cache exists
        except ToolError: raise e
        inst = None
    d = root / sha
    with lock(root / f"{sha}.lock"):
        if not (d / "ok.json").exists():
            sev = which(env, "INIX_7Z", ["7zz", "7z", "7za"])
            bad = verify_signature(inst)
            if bad: raise ToolError(f"Authenticode check of {inst.name} failed (not Apple-signed or modified): {bad}")
            shutil.rmtree(d, ignore_errors=True); (d / "unpack.tmp").mkdir(parents=True)
            u = subprocess.run([sev, "x", "-y", f"-o{d / 'unpack.tmp'}", str(inst)], capture_output=True, text=True)  # reads the NSIS container, never runs it
            if u.returncode != 0 or not (d / "unpack.tmp/bin/metal.exe").is_file():
                raise ToolError(f"unpacking {inst.name} with {sev} failed: {(u.stdout + u.stderr)[-300:]}")
            (d / "unpack.tmp").rename(d / "unpack")
            (d / "ok.json").write_text(json.dumps({"installer": inst.name, "sha256": sha, "what": PINNED[sha], "authenticode": "ok"}) + "\n")
    bindir = d / "unpack" / "bin"
    if not (bindir / "metal.exe").is_file(): raise ToolError(f"{bindir}/metal.exe is missing: delete {d} and run again")
    prefix, ident = prefix_for(d, wine)
    with lock(root / f"{sha}.lock"):
        try: same = json.loads((prefix / "prefix.json").read_text()) == ident
        except (OSError, ValueError): same = False
        if not same:  # absent, or planted under this name by another host or Wine: rebuild, never reuse
            shutil.rmtree(prefix, ignore_errors=True)
        if not (prefix / "system.reg").exists():
            r = subprocess.run(_wrap(env, [wine, "wineboot", "-i"], 300), env=_wenv(env, prefix), capture_output=True, text=True)
            if r.returncode != 0 or not (prefix / "system.reg").exists():
                shutil.rmtree(prefix, ignore_errors=True)
                raise ToolError(f"creating the Wine prefix failed (rc={r.returncode}): {(r.stdout + r.stderr)[-300:]}")
            (prefix / "prefix.json").write_text(json.dumps(ident) + "\n")
    return bindir, prefix, wine


def _wenv(env, prefix):
    e = {k: v for k, v in env.items() if k not in ("SDKROOT", "LD_LIBRARY_PATH")}
    e.update({"WINEPREFIX": str(prefix), "WINEDEBUG": "-all", "DISPLAY": "", "WINEDLLOVERRIDES": "mscoree,mshtml=d"})
    # This WoW64 Wine re-executes itself through its 32-bit loader, which needs /lib/ld-linux.so.2; a host without 32-bit glibc (the CI pod) stays on the 64-bit one.
    if not os.path.exists("/lib/ld-linux.so.2"): e["WINELOADERNOEXEC"] = "1"
    return e


def _wrap(env, argv, timeout):
    # 4.INIX-517/525: INIX_METAL_NO_UNSHARE=1 skips the namespace for a container whose default seccomp profile refuses unshare(2); that container must itself be offline
    ns = os.environ.get("INIX_METAL_NO_UNSHARE") != "1"
    for t in (("unshare",) if ns else ()) + ("timeout",):
        if not shutil.which(t): raise ToolError(f"{t} not found (util-linux and coreutils are required)")
    return (["unshare", "-U", f"--map-user={os.getuid()}", "-n"] if ns else []) + ["timeout", str(timeout), *argv]


def unixify(text):
    """Z:\\home\\x\\a.metal -> /home/x/a.metal (Wine's Z: drive is the Linux root); other backslashes stay."""
    return re.sub(r"[Zz]:(?:\\[^\s\\:'\"]+)+", lambda m: m.group(0)[2:].replace("\\", "/"), text)


def _log(env, cmd):
    if env.get("INIX_METAL_LOG"):
        with open(env["INIX_METAL_LOG"], "a") as f: f.write(json.dumps(cmd) + "\n")  # one append per line, so parallel runs do not interleave


def keep_alive(env, prefix, wine):
    """Start a persistent Wine server for PREFIX in the same offline namespace (4.INIX-200), so the session boot (about 1.6 s of wineboot and services.exe) is paid once per
    INIX_METAL_KEEPALIVE seconds of idle time and not on every cold call. It exits by itself; a server that is already running is left alone (the call then exits with 2)."""
    secs = int(env.get("INIX_METAL_KEEPALIVE", "20"))
    ws = pathlib.Path(wine).resolve().parent / "wineserver"
    if secs <= 0 or not ws.is_file(): return
    cmd = _wrap(env, [str(ws), f"-p{secs}"], 30)
    _log(env, cmd)
    subprocess.run(cmd, env=_wenv(env, prefix), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # the daemon must not hold our pipes


def run_tool(exe, args, env=os.environ, timeout=600, cwd=None):
    """Run bin/EXE with ARGS offline under Wine; returns (returncode, combined output). Safe to call in parallel: the calls share the prefix and its Wine server."""
    if not exe or "/" in exe or "\\" in exe or exe in (".", "..") or not exe.endswith(".exe"):
        raise ToolError(f"invalid tool executable name: {exe!r}")
    bindir, prefix, wine = ensure(env)
    exe_path = (bindir / exe).resolve()
    if exe_path.parent != bindir.resolve():
        raise ToolError(f"tool path escapes bin directory: {exe!r}")
    keep_alive(env, prefix, wine)
    cmd = _wrap(env, [wine, str(exe_path), *args], timeout)
    _log(env, cmd)
    # Output goes to a file, not a pipe: the first client of a Wine server starts services.exe and friends, which inherit the pipe and keep it open until the server
    # exits (3 s after the last client, or INIX_METAL_KEEPALIVE), so a pipe made every call wait for that (4.INIX-200).
    with tempfile.TemporaryFile() as f:
        p = subprocess.run(cmd, env=_wenv(env, prefix), cwd=cwd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        f.seek(0); out = unixify(f.read().decode(errors="replace"))
    if p.returncode == 124: raise ToolError(f"{exe} timed out after {timeout} s")
    return p.returncode, out
