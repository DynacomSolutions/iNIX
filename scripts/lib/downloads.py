#!/usr/bin/env python3
"""10.INIX-946: resolve one entry of the iNIX downloads folder for a local run.

The downloads folder (about 40 GB: Swift, LLVM, the Xcode 27 SDKs) can be archived on a remote host (set INIX_DOWNLOADS_HOST).
A local run asks for the one file or folder it reads. A local entry is used as it is. A missing entry comes from the archive host with rsync over ssh
into the local downloads folder, so the next run finds it. Nothing fetches the whole folder.

  python3 -I scripts/lib/downloads.py resolve REL [--sha256 HEX] [--root DIR]   print the local path of REL, fetch it when missing
  python3 -I scripts/lib/downloads.py ensure  REL... [--root DIR]               fetch each missing REL, print nothing
  python3 -I scripts/lib/downloads.py --self-test                                 no network, a fake rsync

REL is relative to the downloads folder, for example swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr (a folder) or rcodesign-0.29.0/rcodesign (a file).
--sha256 checks a fetched file (a folder has no single checksum). A folder entry with --sha256 stops before the fetch starts.
A fetch ends with an atomic rename and a completion marker (ROOT/.complete/<encoded REL>). A parent folder that a fetch of a child made (no marker, a marker below it)
counts as missing, so `ensure xcode-27-cirrus/sdks` fetches the whole folder after `ensure xcode-27-cirrus/sdks/MacOSX.platform`. An entry with no marker below it is trusted.

Local root: --root, else $INIX_DOWNLOADS, else $INIX_DATA/downloads, else ~/.inix/downloads.
Environment: INIX_DOWNLOADS_HOST (default empty; required to fetch missing entries remotely), INIX_DOWNLOADS_REMOTE / INIX_DOWNLOADS_REMOTE_DIR (default empty), INIX_DOWNLOADS_RSYNC (default rsync),
INIX_DOWNLOADS_SSH (default ssh -o BatchMode=yes -o ConnectTimeout=10).
CI never fetches: CI runs (CI or GITHUB_ACTIONS set) get their downloads from the toolchain-cache bundle. There `ensure` does nothing and never exits,
and `resolve` of a missing entry is an error.
"""
import hashlib, os, re, shlex, shutil, subprocess, sys
from urllib.parse import quote

DEFAULT_DATA = os.path.expanduser("~/.inix")
DEFAULT_HOST = ""
DEFAULT_REMOTE = ""
DEFAULT_SSH = "ssh -o BatchMode=yes -o ConnectTimeout=10"


def downloads_root(env=None):
    env = os.environ if env is None else env
    return env.get("INIX_DOWNLOADS") or os.path.join(env.get("INIX_DATA") or DEFAULT_DATA, "downloads")


SEG = re.compile(r"[A-Za-z0-9._+@=,-]+")   # the only characters a path segment may hold: no space, quote, ;, $, *, ? or %


def check_rel(rel):
    parts = rel.rstrip("/").split("/") if rel else [""]
    if (not rel or rel.startswith("/") or any(p in ("", ".", "..", ".fetch", ".complete") or p.startswith("-") or not SEG.fullmatch(p) for p in parts)):
        sys.exit(f"downloads: {rel!r} is not a relative path inside the downloads folder (allowed in a segment: letters, digits and . _ + @ = , -)")
    return rel.rstrip("/")


def enc(rel):
    """One file name for one REL. A REL never holds a percent sign, so the encoding cannot collide."""
    return quote(rel, safe="")


def in_ci(env):
    return bool(env.get("CI") or env.get("GITHUB_ACTIONS"))


def is_complete(root, rel, dest):
    """An entry is present when it exists and is not only a parent that a fetch of a child made."""
    if not os.path.exists(dest):
        return False
    cdir = os.path.join(root, ".complete")
    if os.path.exists(os.path.join(cdir, enc(rel))):
        return True
    pre = enc(rel) + "%2F"
    return not (os.path.isdir(cdir) and any(n.startswith(pre) for n in os.listdir(cdir)))


def merge_move(src, dst):
    """Move src to dst. A folder that already exists at dst takes the entries of src (a parent that a fetch of a child made)."""
    if os.path.isdir(src) and not os.path.islink(src) and os.path.isdir(dst) and not os.path.islink(dst):
        for n in os.listdir(src):
            merge_move(os.path.join(src, n), os.path.join(dst, n))
        os.rmdir(src)
    else:
        if os.path.isdir(dst) and not os.path.islink(dst):
            shutil.rmtree(dst)
        os.replace(src, dst)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def rsync_fail(r, rsync, rel, host, remote):
    tail = " ".join(r.stderr.split())[-300:]
    if r.returncode in (23, 24) and ("No such file" in r.stderr or "link_stat" in r.stderr):
        sys.exit(f"downloads: {rel} is not in {host}:{remote} ({tail})")
    sys.exit(f"downloads: {host} is not reachable or the transfer failed (rsync exit {r.returncode}): {tail}\n"
             f"downloads: {rel} was not fetched. Check that `ssh {host}` works, then run again")


def resolve(rel, root=None, sha256=None, env=None):
    """Return the local path of rel under root. Fetch it from the archive host when it is missing. Stop with a message on failure."""
    env = os.environ if env is None else env
    rel = check_rel(rel); root = os.path.abspath(root or downloads_root(env)); dest = os.path.join(root, rel)
    if is_complete(root, rel, dest):
        return dest
    if in_ci(env):
        sys.exit(f"downloads: {dest} is missing. A CI run takes its downloads from the toolchain-cache bundle and never fetches remotely")
    host = env.get("INIX_DOWNLOADS_HOST") or DEFAULT_HOST
    if not host:
        sys.exit(f"downloads: {dest} is missing. Populate INIX_DOWNLOADS ({root}) locally or set INIX_DOWNLOADS_HOST (and INIX_DOWNLOADS_REMOTE_DIR) to fetch it")
    remote = (env.get("INIX_DOWNLOADS_REMOTE") or env.get("INIX_DOWNLOADS_REMOTE_DIR") or DEFAULT_REMOTE).rstrip("/")
    rsync = shlex.split(env.get("INIX_DOWNLOADS_RSYNC") or "rsync"); ssh = env.get("INIX_DOWNLOADS_SSH") or DEFAULT_SSH
    src = f"{host}:{remote}/{rel}" if remote else f"{host}:{rel}"
    base = rsync + ["-s", "-e", ssh]   # -s (--protect-args): the remote shell never splits or expands the path
    if sha256:   # a checksum needs a single file: ask for the remote type before any data moves
        try:
            r = subprocess.run(base + ["--timeout=120", "--list-only", src], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except FileNotFoundError:
            sys.exit(f"downloads: {rsync[0]} is not installed, so {rel} cannot be fetched from {host}")
        if r.returncode != 0:
            rsync_fail(r, rsync, rel, host, remote)
        if r.stdout.lstrip().startswith("d"):
            sys.exit(f"downloads: {rel} is a folder on {host}, a checksum needs a single file. Nothing was fetched")
    stage = os.path.join(root, ".fetch", enc(rel))   # a stable folder: rsync --partial resumes a cut fetch there
    os.makedirs(stage, exist_ok=True)
    cmd = base + ["-a", "--partial", "--delete", "--timeout=120", src, stage + "/"]   # --delete: nothing stale from an earlier fetch stays in the stage
    print(f"downloads: fetching {rel} from {host}:{remote}", file=sys.stderr, flush=True)
    try:
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    except FileNotFoundError:
        sys.exit(f"downloads: {rsync[0]} is not installed, so {rel} cannot be fetched from {host}")
    if r.returncode != 0:
        rsync_fail(r, rsync, rel, host, remote)
    got = os.path.join(stage, os.path.basename(rel))
    if not os.path.exists(got):
        sys.exit(f"downloads: rsync ended without {rel} in {stage}")
    if sha256:
        if os.path.isdir(got):
            sys.exit(f"downloads: {rel} is a folder, a checksum needs a single file")
        have = sha256_file(got)
        if have != sha256:
            shutil.rmtree(stage, ignore_errors=True)
            sys.exit(f"downloads: checksum of {rel} from {host} is {have}, expected {sha256}. The fetched copy is deleted")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    try:
        merge_move(got, dest)
    except OSError:
        if not is_complete(root, rel, dest):   # a parallel run that fetched the same entry first is fine
            raise
    os.makedirs(os.path.join(root, ".complete"), exist_ok=True)
    open(os.path.join(root, ".complete", enc(rel)), "w").close()   # written after the rename: a marker means the entry is whole
    shutil.rmtree(stage, ignore_errors=True)
    return dest


def ensure(root, rels, env=None):
    """Fetch each missing entry. In CI it does nothing and never exits: the toolchain-cache bundle holds what CI needs, and the caller may name more."""
    env = os.environ if env is None else env
    if in_ci(env):
        return []
    return [resolve(r, root=root, env=env) for r in rels]


def self_test():
    import stat, tempfile
    env0 = {}   # a clean environment: the self-test also runs inside CI, where CI is set
    with tempfile.TemporaryDirectory() as t:
        root, arch = f"{t}/dl", f"{t}/archive"
        os.makedirs(f"{arch}/tool/bin"); open(f"{arch}/tool/bin/cc", "w").write("cc\n"); open(f"{arch}/blob.bin", "wb").write(b"blob\n")
        good = hashlib.sha256(b"blob\n").hexdigest()
        # a tree like the Xcode SDK folder: a parent with two children
        for plat in ("MacOSX", "iPhoneOS"):
            os.makedirs(f"{arch}/sdk/sdks/{plat}.platform/Dev"); open(f"{arch}/sdk/sdks/{plat}.platform/Dev/{plat}.txt", "w").write(plat)
        # a tree with three files, for the cut fetch
        os.makedirs(f"{arch}/big/d"); [open(f"{arch}/big/d/f{i}", "w").write(f"f{i}\n") for i in (1, 2, 3)]
        # a fake rsync: copies HOST:PATH from the archive folder into the last argument, and logs its arguments
        fake = f"{t}/fake-rsync"
        open(fake, "w").write(f"""#!/bin/sh
echo "$@" >> {t}/calls
[ -n "$FAKE_DOWN" ] && {{ echo "ssh: connect to host archive port 22: Connection timed out" >&2; exit 255; }}
for a; do last=$a; done
src=""; for a; do case "$a" in archive:*) src=$a ;; esac; done
p={arch}/${{src#archive:/downloads/}}
[ -e "$p" ] || {{ echo "rsync: link_stat \\"$p\\" failed: No such file or directory (2)" >&2; exit 23; }}
case " $* " in *" --list-only "*) if [ -d "$p" ]; then echo "drwxr-xr-x          4,096 2026/11/28 00:00:00 ${{p##*/}}"; else echo "-rw-r--r--              5 2026/11/28 00:00:00 ${{p##*/}}"; fi; exit 0 ;; esac
if [ -n "$FAKE_CUT" ]; then mkdir -p "$last/${{p##*/}}/d"; cp -a "$p/d/f1" "$last/${{p##*/}}/d/f1"; echo "rsync: connection unexpectedly closed" >&2; exit 12; fi
cp -a "$p" "$last"
""")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
        env = {"INIX_DOWNLOADS_HOST": "archive", "INIX_DOWNLOADS_REMOTE_DIR": "/downloads", "INIX_DOWNLOADS_RSYNC": fake}
        calls = lambda: open(f"{t}/calls").read().splitlines() if os.path.exists(f"{t}/calls") else []
        fetches = lambda: [c for c in calls() if "--list-only" not in c]

        # 0. missing entry with no INIX_DOWNLOADS_HOST fails fast with a clear message
        try:
            resolve("blob.bin", root=root, env=env0); raise AssertionError("missing host must stop")
        except SystemExit as e:
            assert "INIX_DOWNLOADS_HOST" in str(e) and calls() == [], e
        # 1. a local hit: no rsync call, the local file is returned
        os.makedirs(f"{root}/local"); open(f"{root}/local/f", "w").write("x")
        assert resolve("local/f", root=root, env=env) == f"{root}/local/f" and calls() == [], "a local hit must not call rsync"
        # 2. a remote fetch of one file, with its checksum: one fetch for that file only, the file lands in the local folder
        p = resolve("blob.bin", root=root, sha256=good, env=env)
        assert p == f"{root}/blob.bin" and open(p, "rb").read() == b"blob\n" and len(fetches()) == 1, calls()
        assert "archive:/downloads/blob.bin" in fetches()[0] and "tool" not in fetches()[0], "only the one entry is requested"
        assert os.path.exists(f"{root}/.complete/blob.bin"), "a fetch writes a completion marker"
        n = len(calls()); resolve("blob.bin", root=root, env=env); assert len(calls()) == n, "the second call is a local hit"
        # 3. a nested folder entry
        p = resolve("tool/bin", root=root, env=env); assert open(f"{p}/cc").read() == "cc\n" and not os.path.exists(f"{root}/.fetch/{enc('tool/bin')}")
        assert os.path.exists(f"{root}/.complete/tool%2Fbin")
        # 4. a wrong checksum deletes the fetched copy and stops
        os.makedirs(f"{arch}/bad"); open(f"{arch}/bad/f", "w").write("other")
        try:
            resolve("bad/f", root=root, sha256=good, env=env); raise AssertionError("a wrong checksum must stop")
        except SystemExit as e:
            assert "checksum" in str(e) and not os.path.exists(f"{root}/bad/f"), e
        # 5. archive host not reachable: a clear message, nothing is left in the folder
        os.environ["FAKE_DOWN"] = "1"
        try:
            resolve("x/y", root=root, env=env); raise AssertionError("an unreachable host must stop")
        except SystemExit as e:
            assert "archive is not reachable" in str(e) and "exit 255" in str(e) and "ssh archive" in str(e) and not os.path.exists(f"{root}/x"), e
        finally:
            del os.environ["FAKE_DOWN"]
        # 6. an entry that is not on archive
        try:
            resolve("nope/f", root=root, env=env); raise AssertionError("a missing entry must stop")
        except SystemExit as e:
            assert "is not in archive:/downloads" in str(e), e
        # 7. a CI run never fetches. resolve of a missing entry stops, ensure does nothing and never exits (even a missing entry that archive lacks)
        n = len(calls())
        try:
            resolve("never", root=root, env=dict(env, CI="true")); raise AssertionError("CI must not fetch")
        except SystemExit as e:
            assert "toolchain-cache" in str(e) and len(calls()) == n, e
        for ci in ({"CI": "true"}, {"GITHUB_ACTIONS": "true"}):
            assert ensure(root, ["never", "swift-6.4.1/usr/lib/x86_64-linux-gnu"], env=dict(env, **ci)) == [] and len(calls()) == n, "ensure in CI is a no-op"
        r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "ensure", "--root", root, "never"], env={"CI": "true", "PATH": os.environ.get("PATH", "")},
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert r.returncode == 0 and len(calls()) == n, ("ensure under CI=true must not exit", r.returncode, r.stderr)
        # 8. bad paths never reach rsync: traversal, shell metacharacters, a leading dash, the helper folders
        for bad in ("../x", "/etc/passwd", "a/../b", "", "a;rm -rf x", "a b", "a$(id)", "a`id`", "a*", "a?", "a%2Fb", "a'b", 'a"b', "a|b", "a&b", "-rf", "a/-e", "a\nb", ".fetch/x", "a/.complete", "a//b"):
            try:
                resolve(bad, root=root, env=env); raise AssertionError(repr(bad))
            except SystemExit as e:
                assert "relative path" in str(e), (bad, e)
        assert len(calls()) == n, "a bad path must not call rsync"
        for good_rel in ("swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", "a/b+c@d=e,f_g-h.i"):
            assert check_rel(good_rel) == good_rel
        assert enc("a/b") != enc("a%b") and "/" not in enc("a/b")
        # 9. rsync gets -s (--protect-args), --delete on the stage, and a stage name from the encoded path
        c = fetches()[0].split()
        assert "-s" in c and "--delete" in c and "--partial" in c, c
        # 10. the order from the review: a fetch of a child must not make the parent look complete
        n = len(fetches())
        resolve("sdk/sdks/MacOSX.platform", root=root, env=env); assert len(fetches()) == n + 1
        assert os.path.isdir(f"{root}/sdk/sdks") and not os.path.exists(f"{root}/sdk/sdks/iPhoneOS.platform")
        resolve("sdk/sdks/MacOSX.platform", root=root, env=env); assert len(fetches()) == n + 1, "the fetched child is a local hit"
        resolve("sdk/sdks", root=root, env=env); assert len(fetches()) == n + 2, "the parent is not complete: it must fetch"
        assert open(f"{root}/sdk/sdks/iPhoneOS.platform/Dev/iPhoneOS.txt").read() == "iPhoneOS" and open(f"{root}/sdk/sdks/MacOSX.platform/Dev/MacOSX.txt").read() == "MacOSX"
        assert os.path.exists(f"{root}/.complete/sdk%2Fsdks")
        resolve("sdk/sdks", root=root, env=env); assert len(fetches()) == n + 2, "now the parent is a local hit"
        resolve("sdk/sdks/iPhoneOS.platform", root=root, env=env); assert len(fetches()) == n + 2, "a child of a complete parent is a local hit"
        #    old local data without markers stays trusted, even a parent
        os.makedirs(f"{root}/legacy/sub"); n = len(fetches()); resolve("legacy", root=root, env=env); assert len(fetches()) == n
        # 11. a folder entry with --sha256 stops before the fetch starts (one list-only call, no data call)
        n = len(fetches())
        try:
            resolve("tool", root=root, sha256=good, env=env); raise AssertionError("a folder with a checksum must stop")
        except SystemExit as e:
            assert "is a folder" in str(e) and "Nothing was fetched" in str(e) and len(fetches()) == n and not os.path.exists(f"{root}/.fetch/{enc('tool')}"), e
        # 12. a cut fetch resumes in the same stage, then lands whole with a marker
        os.environ["FAKE_CUT"] = "1"
        try:
            resolve("big", root=root, env=env); raise AssertionError("a cut fetch must stop")
        except SystemExit as e:
            assert "transfer failed" in str(e) and "exit 12" in str(e), e
        finally:
            del os.environ["FAKE_CUT"]
        stage = f"{root}/.fetch/{enc('big')}"
        assert os.path.exists(f"{stage}/big/d/f1") and not os.path.exists(f"{root}/big") and not os.path.exists(f"{root}/.complete/big"), "the partial stays in the stage, nothing lands"
        resolve("big", root=root, env=env)
        assert all(open(f"{root}/big/d/f{i}").read() == f"f{i}\n" for i in (1, 2, 3)) and os.path.exists(f"{root}/.complete/big") and not os.path.exists(stage)
        cut, resumed = [c for c in fetches() if "/big" in c][-2:]
        assert cut.split()[-1] == resumed.split()[-1] == stage + "/", (cut, resumed)
        # 13. a stale stage: the stage rsync deletes what the source does not hold (a real rsync, when installed)
        if shutil.which("rsync"):
            real = f"{t}/real-rsync"
            open(real, "w").write(f"""#!/bin/sh
for a; do case "$a" in archive:/downloads/*) a={arch}/${{a#archive:/downloads/}} ;; esac; set -- "$@" "$a"; shift; done
exec rsync "$@"
""")
            os.chmod(real, os.stat(real).st_mode | stat.S_IXUSR)
            st = f"{root}/.fetch/{enc('tool/bin')}"; os.makedirs(f"{st}/bin/stale-dir"); open(f"{st}/bin/stale-file", "w").write("old"); open(f"{st}/bin/cc", "w").write("half")
            shutil.rmtree(f"{root}/tool"); os.remove(f"{root}/.complete/tool%2Fbin")
            p = resolve("tool/bin", root=root, env={"INIX_DOWNLOADS_HOST": "archive", "INIX_DOWNLOADS_REMOTE_DIR": "/downloads", "INIX_DOWNLOADS_RSYNC": real})
            assert os.listdir(p) == ["cc"] and open(f"{p}/cc").read() == "cc\n", "a stale stage entry must not reach the folder"
        else:
            print("downloads self-test: rsync is not installed, the --delete check ran only as an argument check")
        # 14. the root comes from the environment
        assert downloads_root({"INIX_DOWNLOADS": "/a"}) == "/a" and downloads_root({"INIX_DATA": "/d"}) == "/d/downloads" and downloads_root(env0).endswith("/.inix/downloads")
    print("downloads self-test ok: local hit, one-entry fetch with checksum, folder fetch, bad checksum, unreachable host, missing entry, CI refusal and CI no-op ensure, "
          "bad paths, rsync -s and --delete, child then parent, folder with checksum, resumed cut fetch, stale stage")


def main(argv):
    a = list(argv); root = None; sha = None
    for opt in ("--root", "--sha256"):
        if opt in a:
            i = a.index(opt); val = a[i + 1] if i + 1 < len(a) else sys.exit(__doc__); del a[i:i + 2]
            root, sha = (val, sha) if opt == "--root" else (root, val)
    if a == ["--self-test"]:
        return self_test()
    if len(a) == 2 and a[0] == "resolve":
        print(resolve(a[1], root=root, sha256=sha))
    elif len(a) >= 2 and a[0] == "ensure" and not sha:
        ensure(root or downloads_root(), a[1:])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
