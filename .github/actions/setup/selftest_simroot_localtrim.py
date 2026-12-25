#!/usr/bin/env python3
"""13.INIX-905: simroot-cache.sh pack from the root this job built, against the pack from the pull (python3 -I selftest_simroot_localtrim.py).

A synthetic runtime (the shape of selftest_simroot_cache.py, plus a hard link, an executable and a 0664 file) is pushed by simroot-inputs.sh push to a
fake registry (a folder behind a fake ROOT/bin/oras that answers manifest fetch, blob fetch and push). Then simroot-cache.sh pack runs twice on copies of
that registry: once in a pod that holds the built root (local path), once in a pod that holds nothing (pull path: simroot-inputs.sh pull unpacks the
pushed layers first). Cases:
  local      the log says the local root was trimmed and no pull ran; nothing was unpacked into the node cache
  pull       the log says the pull ran (no local root)
  same       the two pushes have the same tag, the same layer media types and the same layer digests (byte-identical layers), and their members
             (name, type, mode, size, mtime, link target, owner, content hash) are the same, with a trim that dropped non-English .lproj folders
  modes      regular files carry no write bit; a sticky, a group-writable folder and a setuid file come out as a non-root pull gives them (plain 0755 and 0644)
  members    the layers hold what the trim keeps: English, Base and only-foreign localisations, symlink, hard link, Developer, the marker file
  other-key  a local root of another key is not used: the pull runs
  no-marker  a local root without .inix-simroot is not used: the pull runs
  writable-after  the local root is writable again after the pack
  partial    a local root without XCTest (a build that stopped) is not used: the pull runs
  forced     INIX_SIMROOT_PACK_FROM=pull pulls although the local root is there, and pushes the same layers
  nolocal-ok a pod with no local root at all (a cache hit) pulls, as before
Set SELFTEST_BULK=N to add N small files (a timing run: the log of each path shows its seconds).
"""
import hashlib, json, os, shutil, subprocess, sys, tarfile, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
CS = os.path.join(HERE, "simroot-cache.sh")
SI = os.path.join(REPO, "scripts/ci/simroot-inputs.sh")
bad = []

FAKE_ORAS = r'''#!/usr/bin/env python3
import hashlib, json, os, re, shutil, sys
reg = os.environ["FAKE_REG"]
a = [x for x in sys.argv[1:] if x != "--plain-http"]
def ref(r):
    m = re.search(r"/ci/([^:@]+)([:@])(.+)$", r)
    return m.group(1), m.group(2), m.group(3)
if a[:2] == ["manifest", "fetch"]:
    n, _, t = ref(a[2]); p = os.path.join(reg, "manifests", n, t)
    if not os.path.exists(p): sys.exit(1)
    sys.stdout.write(open(p).read())
elif a[:2] == ["blob", "fetch"]:
    n, _, d = ref(a[-1]); p = os.path.join(reg, "blobs", d.split(":")[1])
    if not os.path.exists(p): sys.exit(1)
    with open(p, "rb") as f: shutil.copyfileobj(f, sys.stdout.buffer)
elif a[0] == "push":
    n, _, t = ref(a[1]); layers = []
    os.makedirs(os.path.join(reg, "blobs"), exist_ok=True); os.makedirs(os.path.join(reg, "manifests", n), exist_ok=True)
    for x in a[2:]:
        f, mt = x.split(":", 1); data = open(f, "rb").read(); h = hashlib.sha256(data).hexdigest()
        open(os.path.join(reg, "blobs", h), "wb").write(data)
        layers.append({"mediaType": mt, "digest": "sha256:" + h, "size": len(data)})
    open(os.path.join(reg, "manifests", n, t), "w").write(json.dumps({"schemaVersion": 2, "layers": layers}))
    print("pushed", n, t)
elif a[0] == "login": pass
else: sys.exit("fake oras: " + " ".join(a))
'''


def case(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (": " + detail if detail else ""), flush=True)
    if not cond:
        bad.append(name)


def write(p, text="x", mode=None):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    if mode is not None:
        os.chmod(p, mode)


def run(*a, env=None, check=True):
    r = subprocess.run(list(a), capture_output=True, text=True, env=env, timeout=1800)
    if check and r.returncode:
        sys.exit(f"{a}: rc {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def make_root(root, key):
    """A built simroot root/ (what simroot-inputs.sh build leaves): writable files, as a build writes them."""
    rr = os.path.join(root, "RuntimeRoot/System/Library")
    write(os.path.join(root, ".inix-simroot"), f"key {key}\nruntime iOS test\n")
    write(os.path.join(rr, "Caches/com.apple.dyld/dyld_sim_shared_cache_arm64"), "cache" * 100, 0o644)
    write(os.path.join(rr, "CoreServices/SystemVersion.plist"), "plist")
    for fw, locs in {"PrivateFrameworks/Alpha.framework": ["en", "fr", "de", "en_GB"],
                     "PrivateFrameworks/Zulu.framework": ["Base", "ja", "zh_CN"],
                     "PrivateFrameworks/OnlyForeign.framework": ["fr", "de"],
                     "Frameworks/Foundation.framework": ["en", "fr", "English"]}.items():
        for l in locs:
            write(os.path.join(rr, fw, l + ".lproj", "Localizable.strings"), l)
        write(os.path.join(rr, fw, "Info.plist"), fw, 0o664)
    os.symlink("Foundation.framework", os.path.join(rr, "Frameworks/FoundationLink.framework"))
    write(os.path.join(root, "RuntimeRoot/usr/bin/tool"), "#!/bin/sh\n", 0o755)
    write(os.path.join(root, "RuntimeRoot/usr/lib/libfoo.dylib"), "foo")
    os.link(os.path.join(root, "RuntimeRoot/usr/lib/libfoo.dylib"), os.path.join(root, "RuntimeRoot/usr/lib/libfoo.1.dylib"))
    os.makedirs(os.path.join(root, "RuntimeRoot/empty/dir"))
    write(os.path.join(root, "Developer/Library/Frameworks/XCTest.framework/XCTest"), "xctest", 0o755)
    # modes a non-root tar would change on extraction (the pull): sticky, group-writable and setuid
    os.makedirs(os.path.join(rr, "private/var/tmp")); os.chmod(os.path.join(rr, "private/var/tmp"), 0o1777)
    os.makedirs(os.path.join(rr, "private/var/shared")); os.chmod(os.path.join(rr, "private/var/shared"), 0o775)
    write(os.path.join(rr, "usr/bin/suidtool"), "suid", 0o4755)
    for i in range(int(os.environ.get("SELFTEST_BULK", "0"))):
        write(os.path.join(rr, "Frameworks/Bulk%d.framework/Info%d.plist" % (i // 50, i)), "b%d" % i)
        if i % 3 == 0:
            write(os.path.join(rr, "Frameworks/Bulk%d.framework/fr.lproj/S%d.strings" % (i // 50, i)), "fr")
            write(os.path.join(rr, "Frameworks/Bulk%d.framework/en.lproj/S%d.strings" % (i // 50, i)), "en")
    # one fixed mtime on every entry: the pods build their own synthetic roots, and a clock second between them would differ in the layers (a real pull keeps the built mtimes)
    for top, dirs, files in os.walk(root, topdown=False):
        for n in dirs + files:
            os.utime(os.path.join(top, n), (1700000000, 1700000000), follow_symlinks=False)
    os.utime(root, (1700000000, 1700000000))


def members(reg, tag):
    """The layers of ci/inix-simroot-trim:0.0.0-TAG: media types, digests and the members of each layer."""
    m = json.load(open(os.path.join(reg, "manifests", "inix-simroot-trim", "0.0.0-" + tag)))
    out = []
    for l in m["layers"]:
        raw = subprocess.run(["zstd", "-dc", os.path.join(reg, "blobs", l["digest"].split(":")[1])], capture_output=True, check=True).stdout
        tmp = os.path.join(reg, "layer.tar"); open(tmp, "wb").write(raw)
        ms = []
        with tarfile.open(tmp) as t:
            for x in t:
                body = hashlib.sha256(t.extractfile(x).read()).hexdigest() if x.isreg() else ""
                ms.append((x.name.rstrip("/"), x.type, x.mode, x.size, x.mtime, x.linkname, x.uid, x.gid, body))
        os.remove(tmp)
        out.append((l["mediaType"], l["digest"], sorted(ms)))
    return out


def main():
    base = os.environ.get("TMPDIR") or tempfile.gettempdir()
    t = tempfile.mkdtemp(prefix="selftest-simroot-localtrim-", dir=base)
    try:
        return body(t)
    finally:
        subprocess.run(["chmod", "-R", "u+w", t]); shutil.rmtree(t, ignore_errors=True)


def pod(t, name, reg, extra=None):
    """A pod folder (ROOT with the fake oras) and its environment; the registry is the folder reg."""
    root = os.path.join(t, name); os.makedirs(os.path.join(root, "bin"))
    write(os.path.join(root, "bin", "oras"), FAKE_ORAS, 0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "REGISTRY_"))}
    env.update({"ROOT": root, "INIX_SIMROOT_ROOT": root, "INIX_CI_REGISTRY": "fake.invalid:5000", "INIX_CI_REGISTRY_READ": "", "FAKE_REG": reg,
                "CI_SCRATCH": os.path.join(t, name + "-scratch"), "INIX_SIMROOT_CACHE": os.path.join(t, name + "-fullcache"),
                "INIX_SIMROOT_TRIM_CACHE": os.path.join(t, name + "-trimcache"), "INIX_FETCH_STALL": "5", "INIX_UNPACK_EVERY": "1"})
    env.update(extra or {})
    os.makedirs(env["CI_SCRATCH"], exist_ok=True)
    return root, env


def pack(t, name, reg, key, local, extra=None, rootmod=None):
    """simroot-cache.sh pack in a fresh pod; local: the pod holds the built root of the key (rootmod may change it first)."""
    root, env = pod(t, name, reg, extra)
    if local:
        make_root(os.path.join(root, "root"), key)
        if rootmod:
            rootmod(os.path.join(root, "root"))
    t0 = time.time()
    r = run("sh", CS, "pack", env=env, check=False)
    sec = time.time() - t0
    print(f"  {name}: rc {r.returncode}, {sec:.1f} s; {r.stdout.strip().splitlines()[0] if r.stdout.strip() else ''}", flush=True)
    return r, env, sec


def body(t):
    key = run("sh", SI, "key").stdout.strip()
    tag = run("sh", CS, "tag").stdout.strip()
    # the registry after the push of the full runtime (what the build step leaves): simroot-inputs.sh push from a built root, as the workflow's build step does
    reg0 = os.path.join(t, "reg0"); os.makedirs(reg0)
    root, env = pod(t, "builder", reg0)
    make_root(os.path.join(root, "root"), key)
    run("sh", SI, "push", env=env)
    assert os.path.exists(os.path.join(reg0, "manifests", "inix-simroot-inputs", key))
    shutil.rmtree(root + "-fullcache", ignore_errors=True)
    shutil.rmtree(os.path.join(root, "push"), ignore_errors=True)

    def regcopy(n):
        d = os.path.join(t, n); shutil.copytree(reg0, d); return d

    # local path: the pod that built the root (its own copy of the registry)
    regL = regcopy("regL")
    rl, el, secL = pack(t, "podL", regL, key, True)
    case("local", rl.returncode == 0 and "trimming the local root" in rl.stdout and "pulling" not in rl.stdout + rl.stderr and "unpacking" not in rl.stderr
         and not os.path.exists(el["INIX_SIMROOT_CACHE"]) and os.path.exists(os.path.join(regL, "manifests", "inix-simroot-trim", "0.0.0-" + tag)),
         f"rc {rl.returncode}; {rl.stderr.strip()[-300:]}")
    # pull path: a pod that holds nothing (a cache hit); simroot-inputs.sh pull unpacks the pushed layers
    regP = regcopy("regP")
    rp, ep, secP = pack(t, "podP", regP, key, False)
    case("pull", rp.returncode == 0 and "pulling it" in rp.stdout and "unpacking" in rp.stderr and os.path.exists(os.path.join(regP, "manifests", "inix-simroot-trim", "0.0.0-" + tag)),
         f"rc {rp.returncode}; {rp.stderr.strip()[-300:]}")
    print(f"  seconds: local {secL:.1f}, pull {secP:.1f}", flush=True)
    case("nolocal-ok", rp.returncode == 0 and "no usable local root" in rp.stdout)
    if rl.returncode == 0 and rp.returncode == 0:
        a, b = members(regL, tag), members(regP, tag)
        case("same", len(a) == 4 and [x[0] for x in a] == [x[0] for x in b] and [x[2] for x in a] == [x[2] for x in b] and [x[1] for x in a] == [x[1] for x in b],
             "layers: media types %s; digests local %s pull %s; members local %s pull %s" % (len({x[0] for x in a}), [x[1][7:15] for x in a], [x[1][7:15] for x in b],
                                                                                           [len(x[2]) for x in a], [len(x[2]) for x in b])
             + "; first difference " + str(next(((i, [m for m in x[2] if m not in y[2]], [m for m in y[2] if m not in x[2]]) for i, (x, y) in enumerate(zip(a, b)) if x[2] != y[2]), None)))
        names = {m[0] for x in a for m in x[2]}
        types = {m[0]: m[1] for x in a for m in x[2]}
        fw = "RuntimeRoot/System/Library/"
        case("members", all(fw + p in names for p in ["PrivateFrameworks/Alpha.framework/en.lproj", "PrivateFrameworks/Alpha.framework/en_GB.lproj",
                                                       "PrivateFrameworks/Zulu.framework/Base.lproj", "Frameworks/Foundation.framework/English.lproj",
                                                       "PrivateFrameworks/OnlyForeign.framework/fr.lproj", "PrivateFrameworks/OnlyForeign.framework/de.lproj",
                                                       "Caches/com.apple.dyld/dyld_sim_shared_cache_arm64"])
             and not any(fw + p in names for p in ["PrivateFrameworks/Alpha.framework/fr.lproj", "PrivateFrameworks/Zulu.framework/ja.lproj", "Frameworks/Foundation.framework/fr.lproj"])
             and types.get(fw + "Frameworks/FoundationLink.framework") == tarfile.SYMTYPE and ".inix-simroot" in names and ".inix-simroot-trim" in names
             and "Developer/Library/Frameworks/XCTest.framework/XCTest" in names and "RuntimeRoot/empty/dir" in names
             and {types.get("RuntimeRoot/usr/lib/libfoo.dylib"), types.get("RuntimeRoot/usr/lib/libfoo.1.dylib")} == {tarfile.REGTYPE, tarfile.LNKTYPE},
             "English, Base and only-foreign kept; the rest gone; symlink, hard link, empty folder, Developer and the markers there")
        case("modes", all(m[2] & 0o222 == 0 for x in a for m in x[2] if m[1] == tarfile.REGTYPE and m[0] != ".inix-simroot-trim"),
             "regular files of the runtime carry no write bit, as after the pull's chmod a-w")
    # other-key: a local root of another key is not trimmed
    r, e, _ = pack(t, "podK", regcopy("regK"), "0" * 32, True)
    case("other-key", r.returncode == 0 and "pulling it" in r.stdout and "trimming the local root" not in r.stdout, f"rc {r.returncode}; {r.stderr.strip()[-200:]}")
    # partial: no XCTest
    r, e, _ = pack(t, "podQ", regcopy("regQ"), key, True, rootmod=lambda d: shutil.rmtree(os.path.join(d, "Developer/Library/Frameworks/XCTest.framework")))
    case("partial", r.returncode == 0 and "pulling it" in r.stdout and "trimming the local root" not in r.stdout, f"rc {r.returncode}; {r.stderr.strip()[-200:]}")
    # no marker: a build that stopped before it wrote .inix-simroot
    r, e, _ = pack(t, "podM", regcopy("regM"), key, True, rootmod=lambda d: os.remove(os.path.join(d, ".inix-simroot")))
    case("no-marker", r.returncode == 0 and "pulling it" in r.stdout and "trimming the local root" not in r.stdout, f"rc {r.returncode}; {r.stderr.strip()[-200:]}")
    # a later build in the same ROOT can write its marker again: the local root is writable after the pack
    r, e, _ = pack(t, "podW", regcopy("regW"), key, True)
    case("writable-after", r.returncode == 0 and os.access(os.path.join(e["ROOT"], "root", ".inix-simroot"), os.W_OK), "marker file writable again")
    # forced pull
    regF = regcopy("regF")
    r, e, _ = pack(t, "podF", regF, key, True, extra={"INIX_SIMROOT_PACK_FROM": "pull"})
    same = r.returncode == 0 and rp.returncode == 0 and members(regF, tag)[0][1] == members(regP, tag)[0][1] and [x[1] for x in members(regF, tag)] == [x[1] for x in members(regP, tag)]
    case("forced", r.returncode == 0 and "pulling it" in r.stdout and "trimming the local root" not in r.stdout and same, f"rc {r.returncode}; {r.stderr.strip()[-200:]}")
    print("selftest_simroot_localtrim: " + ("FAIL " + ", ".join(bad) if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
