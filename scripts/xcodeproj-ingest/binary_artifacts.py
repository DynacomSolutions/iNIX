#!/usr/bin/env python3
"""4.INIX-554: SwiftPM binary targets (`.binaryTarget(name:url:checksum:)`) for builds that have no network.

  binary_artifacts.py --self-test
  binary_artifacts.py scan PKGDIR ...                list the remote binary targets of each package (JSON)
  binary_artifacts.py fetch STORE PKGDIR ...         download each one into STORE and check its checksum

Used by corpus_build.py on the host. A manifest is never evaluated here: Package.swift (and Package@swift-*.swift) is read as text.
A binary target counts when `name`, `url` and `checksum` are each a string literal or the name of a `let`/`var` bound to one at the top
level; `\\(name)` interpolation of such constants is resolved. Anything else is reported, not guessed. The checksum of a binary target
is in the manifest only: Package.resolved records source pins, not binary targets.

The download runs on the host (https only, size cap). The file is kept as STORE/<checksum>.zip only when its sha256 equals the manifest
checksum, which is what SwiftPM compares (`swift package compute-checksum` is the sha256 of the archive). It is then handed to the
sandboxed SwiftPM through its shared binary artefact cache: `--cache-path C` makes SwiftPM look for C/artifacts/<key> before it
downloads, where key is the URL mangled to a C99 identifier (Workspace+BinaryArtifacts.swift `fetch`, TSCUtility
`spm_mangledToC99ExtendedIdentifier`, SwiftPM 6.4.1). SwiftPM checks the checksum again after it copies the file out of the cache.
"""
import hashlib, json, os, re, shutil, sys, tempfile, urllib.request

MAX_BYTES = 1 << 30
MANIFEST = re.compile(r"^Package(@swift-[0-9.]+)?\.swift$")


def strip_comments(s):
    """Swift source without // and /* */ comments; string literals are kept as they are (no multi-line or raw strings)."""
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c == '"':
            j = i + 1
            while j < n and s[j] != '"' and s[j] != "\n":
                j += 2 if s[j] == "\\" else 1
            out.append(s[i:j + 1]); i = j + 1
        elif s.startswith("//", i):
            j = s.find("\n", i); i = n if j < 0 else j
        elif s.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if s.startswith("/*", j): depth += 1; j += 2
                elif s.startswith("*/", j): depth -= 1; j += 2
                else: j += 1
            out.append(" "); i = j
        else:
            out.append(c); i += 1
    return "".join(out)


STR = r'"((?:[^"\\\n]|\\.)*)"'
CONST = re.compile(r"^\s*(?:let|var)\s+([A-Za-z_]\w*)\s*(?::\s*String\s*)?=\s*" + STR + r"\s*$", re.M)
ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", '"': '"', "'": "'", "\\": "\\"}


def unquote(body, consts):
    """The value of a string literal body; \\(name) must name a known constant. Raises ValueError otherwise."""
    out, i = [], 0
    while i < len(body):
        if body[i] != "\\": out.append(body[i]); i += 1; continue
        c = body[i + 1] if i + 1 < len(body) else ""
        if c == "(":
            j = body.index(")", i)
            name = body[i + 2:j].strip()
            if name not in consts: raise ValueError("interpolation of %r, which is not a top-level string constant" % name)
            out.append(consts[name]); i = j + 1
        elif c in ESC: out.append(ESC[c]); i += 2
        else: raise ValueError("unsupported escape \\%s" % c)
    return "".join(out)


def call_args(s, start):
    """Text between the parenthesis at s[start] and its partner, and the index after it."""
    depth, i = 0, start
    while i < len(s):
        c = s[i]
        if c == '"':
            i += 1
            while s[i] != '"': i += 2 if s[i] == "\\" else 1
        elif c in "([{": depth += 1
        elif c in ")]}":
            depth -= 1
            if not depth: return s[start + 1:i], i + 1
        i += 1
    raise ValueError("unbalanced parenthesis")


def top_level_args(text):
    """`label: value` pairs at nesting depth 0 of an argument list."""
    parts, depth, cur, i = [], 0, [], 0
    while i < len(text):
        c = text[i]
        if c == '"':
            j = i + 1
            while text[j] != '"': j += 2 if text[j] == "\\" else 1
            cur.append(text[i:j + 1]); i = j + 1; continue
        if c in "([{": depth += 1
        elif c in ")]}": depth -= 1
        if c == "," and not depth: parts.append("".join(cur)); cur = []
        else: cur.append(c)
        i += 1
    parts.append("".join(cur))
    out = {}
    for p in parts:
        m = re.match(r"\s*([A-Za-z_]\w*)\s*:\s*(.*?)\s*$", p, re.S)
        if m: out[m.group(1)] = m.group(2)
    return out


def scan_text(text):
    """([{name, url, checksum}], [problem]) for the remote binary targets of one manifest text."""
    s = strip_comments(text)
    consts = {}
    for m in CONST.finditer(s):
        try: consts[m.group(1)] = unquote(m.group(2), consts)
        except ValueError: pass
    found, problems = [], []
    for m in re.finditer(r"\.binaryTarget\s*\(", s):
        try:
            args = top_level_args(call_args(s, m.end() - 1)[0])
            if "path" in args and "url" not in args: continue  # a local binary target: nothing to download
            vals = {}
            for k in ("name", "url", "checksum"):
                v = args.get(k)
                if v is None: raise ValueError("no %s argument" % k)
                q = re.fullmatch(STR, v)
                if q: vals[k] = unquote(q.group(1), consts)
                elif re.fullmatch(r"[A-Za-z_]\w*", v) and v in consts: vals[k] = consts[v]
                else: raise ValueError("%s is %r, not a string literal or a top-level string constant" % (k, v[:80]))
            if not vals["url"].startswith("https://"): raise ValueError("url %r is not https" % vals["url"])
            if not re.fullmatch(r"[0-9a-f]{64}", vals["checksum"]): raise ValueError("checksum %r is not a sha256" % vals["checksum"])
            if vals["url"].lower().endswith(".artifactbundleindex"): raise ValueError("artifact bundle index %s is not supported" % vals["url"])
            found.append(vals)
        except (ValueError, IndexError) as e:
            problems.append("binaryTarget at offset %d: %s" % (m.start(), e))
    return found, problems


def scan(pkgdir):
    """Remote binary targets of every manifest (Package.swift and its versioned variants) at the root of pkgdir, without duplicates."""
    found, problems, seen = [], [], set()
    for f in sorted(os.listdir(pkgdir)):
        if not MANIFEST.match(f): continue
        fs, ps = scan_text(open(os.path.join(pkgdir, f), encoding="utf-8", errors="replace").read())
        problems += ["%s: %s" % (f, p) for p in ps]
        for t in fs:
            k = (t["url"], t["checksum"])
            if k not in seen: seen.add(k); found.append(dict(t, manifest=f))
    return found, problems


def cache_key(url):
    """TSCUtility spm_mangledToC99ExtendedIdentifier for an ASCII string: keep [A-Za-z0-9_], replace the rest with _, and a leading digit too."""
    if not url.isascii(): raise ValueError("non-ASCII URL %r: the cache key of SwiftPM's mangling is not reproduced for it" % url)
    k = re.sub(r"[^A-Za-z0-9_]", "_", url)
    return "_" + k[1:] if k[:1].isdigit() else k


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def fetch(store, t, opener=None):
    """STORE/<checksum>.zip for binary target t, downloaded unless already there; (path, None) or (None, reason)."""
    os.makedirs(store, exist_ok=True)
    dst = os.path.join(store, t["checksum"] + ".zip")
    if os.path.isfile(dst) and sha256(dst) == t["checksum"]: return dst, None
    fd, tmp = tempfile.mkstemp(dir=store, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            req = urllib.request.Request(t["url"], headers={"Accept": "application/octet-stream", "User-Agent": "inix-binary-artifacts"})
            with (opener or urllib.request.urlopen)(req, timeout=300) as r:
                final = r.geturl() if hasattr(r, "geturl") else t["url"]
                if not final.startswith("https://"): return None, "%s redirected to %s, which is not https" % (t["url"], final)
                n = 0
                for b in iter(lambda: r.read(1 << 20), b""):
                    n += len(b)
                    if n > MAX_BYTES: return None, "%s is larger than %d bytes" % (t["url"], MAX_BYTES)
                    f.write(b)
        got = sha256(tmp)
        if got != t["checksum"]: return None, "checksum of %s is %s, the manifest says %s" % (t["url"], got, t["checksum"])
        os.replace(tmp, dst); tmp = None
        return dst, None
    except OSError as e:
        return None, "download of %s failed: %s" % (t["url"], e)
    finally:
        if tmp and os.path.exists(tmp): os.unlink(tmp)


def stage(cache_path, items):
    """Lay the verified archives out as SwiftPM's shared binary artefact cache: cache_path/artifacts/<cache_key(url)>."""
    d = os.path.join(cache_path, "artifacts"); os.makedirs(d, exist_ok=True)
    for t, path in items: shutil.copyfile(path, os.path.join(d, cache_key(t["url"])))
    return cache_path


def self_test():
    import io, zipfile
    sparkle = '''// swift-tools-version:5.5
import PackageDescription
// let url = "https://example.invalid/commented-out.zip"
let tag = "2.10.0"
let checksum = "17e28312b8e18ab7cdbbe09a6fb28cc55a5479ec6c371dbc07cdecd2a14fd959"
let url = "https://github.com/sparkle-project/Sparkle/releases/download/\\(tag)/Sparkle-for-Swift-Package-Manager.zip"
let package = Package(name: "Sparkle", targets: [
    .binaryTarget(
        name: "Sparkle",
        url: url,
        checksum: checksum
    ),
    /* .binaryTarget(name: "Old", url: "https://example.invalid/old.zip", checksum: "00") */
])
'''
    f, p = scan_text(sparkle)
    assert p == [] and f == [{"name": "Sparkle", "url": "https://github.com/sparkle-project/Sparkle/releases/download/2.10.0/Sparkle-for-Swift-Package-Manager.zip",
                              "checksum": "17e28312b8e18ab7cdbbe09a6fb28cc55a5479ec6c371dbc07cdecd2a14fd959"}], (f, p)
    airbnb = '''let package = Package(name: "x", targets: [
    .binaryTarget(
      name: "swiftformat",
      url: "https://github.com/calda/SwiftFormat-nightly/releases/download/2025-12-20/SwiftFormat.artifactbundle.zip",
      checksum: "0902054e8904dbe233dbcd3c43e5bc0a644cceff1fa599ce950d1295cd146fc0"),
    .binaryTarget(name: "Local", path: "Local.xcframework"),
    .binaryTarget(name: "Computed", url: base + "/x.zip", checksum: "0902054e8904dbe233dbcd3c43e5bc0a644cceff1fa599ce950d1295cd146fc0"),
    .binaryTarget(name: "Plain", url: "http://example.invalid/x.zip", checksum: "0902054e8904dbe233dbcd3c43e5bc0a644cceff1fa599ce950d1295cd146fc0"),
])'''
    f, p = scan_text(airbnb)
    assert [t["name"] for t in f] == ["swiftformat"], f
    assert len(p) == 2 and "not a string literal" in p[0] and "not https" in p[1], p
    f, p = scan_text('let a = "\\(missing)/x"\nlet p = Package(targets: [.binaryTarget(name: "A", url: a, checksum: "%s")])' % ("0" * 64))
    assert f == [] and "not a string literal or a top-level string constant" in p[0], p
    # SwiftPM's cache key (TSCUtility spm_mangledToC99ExtendedIdentifier); the expected value is worked out by hand from its rules
    assert cache_key("https://github.com/sparkle-project/Sparkle/releases/download/2.10.0/Sparkle-for-Swift-Package-Manager.zip") == \
        "https___github_com_sparkle_project_Sparkle_releases_download_2_10_0_Sparkle_for_Swift_Package_Manager_zip"
    assert cache_key("9x.y") == "_x_y"
    # fetch: checksum match, mismatch, non-https redirect; the opener stands in for the network
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z: z.writestr("a.txt", "a")
    body = buf.getvalue(); good = hashlib.sha256(body).hexdigest()

    class Resp(io.BytesIO):
        def __init__(self, b, url): super().__init__(b); self.url = url
        def geturl(self): return self.url
        def __enter__(self): return self
        def __exit__(self, *a): self.close()
    calls = []
    def opener(final):
        def o(req, timeout): calls.append(req.full_url); return Resp(body, final)
        return o
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as d:
        t = {"name": "A", "url": "https://example.invalid/a.zip", "checksum": good}
        path, err = fetch(d, t, opener("https://objects.example.invalid/a.zip"))
        assert err is None and sha256(path) == good and path.endswith(good + ".zip"), err
        path2, err = fetch(d, t, opener("https://never"))  # already in the store: no second download
        assert path2 == path and len(calls) == 1, calls
        _, err = fetch(d, dict(t, checksum="1" * 64), opener("https://objects.example.invalid/a.zip"))
        assert err and "the manifest says" in err and not os.path.exists(os.path.join(d, "1" * 64 + ".zip")), err
        _, err = fetch(d, dict(t, checksum="2" * 64), opener("http://plain.example.invalid/a.zip"))
        assert err and "not https" in err, err
        assert [x for x in os.listdir(d) if x.endswith(".part")] == []
        c = stage(os.path.join(d, "cache"), [(t, path)])
        assert os.listdir(os.path.join(c, "artifacts")) == ["https___example_invalid_a_zip"]
        os.makedirs(os.path.join(d, "pkg"))
        open(os.path.join(d, "pkg", "Package.swift"), "w").write(sparkle)
        open(os.path.join(d, "pkg", "Package@swift-5.9.swift"), "w").write(sparkle)
        f, p = scan(os.path.join(d, "pkg"))
        assert len(f) == 1 and f[0]["manifest"] == "Package.swift" and p == [], (f, p)
    print("binary_artifacts self-test: ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["scan"]: print(json.dumps({d: dict(zip(("targets", "problems"), scan(d))) for d in a[1:]}, indent=1))
    elif a[:1] == ["fetch"] and len(a) > 2:
        rc = 0
        for d in a[2:]:
            ts, ps = scan(d)
            for p in ps: print("problem:", d, p); rc = 1
            for t in ts:
                path, err = fetch(a[1], t)
                print(t["name"], t["url"], path or err); rc |= bool(err)
        sys.exit(rc)
    else: sys.exit(__doc__)
