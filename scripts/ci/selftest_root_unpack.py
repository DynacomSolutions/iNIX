#!/usr/bin/env python3
"""10.INIX-848: root-unpack.sh against a slow fake registry (python3 -I selftest_root_unpack.py; about a minute, exits 1 on a failure).

A local HTTP server serves an artefact of two zstd tar layers under the registry API (manifest by tag, blobs with Range), throttled, with
per-case faults; root-unpack.sh simroot unpacks it into a temporary node cache, with the real key of simroot-inputs.sh. Scaled down (layers of
0.5 and 3 MB at 400 KB/s, progress every 1 s, stall timeout 2 s), the cases are the ones of consumer CI run 43692112240 (a 6.9 GB layer at 8 MB/s,
no output, cancelled at 10 minutes, the next attempt from zero):
  cold       progress lines while fetching and unpacking; the root has the key, read-only files, .ready, and no blob is left in the cache; 14.INIX-809:
             RuntimeRoot is moved to Runtime.simruntime/Contents/Resources/RuntimeRoot, with a symlink (not with --old)
  warm       a second call prints the same path at once and asks the registry nothing
  stall      the first response of layer 2 sends a third and then nothing: the fetch resumes with a Range request and completes
  cancelled  a job killed while layer 2 is fetched: the next job keeps layer 1 (not fetched again) and goes on with layer 2's part (Range)
  lock       two jobs at once on one node: the second prints how far the first is, then the same path; each layer is fetched once
  corrupt    the first full response of layer 1 has a flipped byte: it is fetched again and the unpack succeeds
  dead       a registry that never sends a byte of layer 1: fails within the attempt limit, no .ready
  optout     setup.sh roots: the default and simulator: true unpack both roots, simulator: false only the Darwin root, another value is refused;
             every SIMROOT, SIMHOME, INIX_SIM_* and INIX_LSHOST line setup.sh writes is skipped without a simulator runtime, and action.yml passes
             the input with the default "true"
  python3 -I selftest_root_unpack.py --old    the same cases against simroot-inputs.sh pull (what the setup action ran before 10.INIX-848)
Needs oras (ORAS, else $CI_SCRATCH/simroot-inputs/bin/oras.real, else oras on PATH), zstd and tar; the runner cell
root-unpack848-selftest (scripts/runner/manifest.json) is skipped with a reason where oras or zstd is missing.
"""
import hashlib, http.server, io, json, os, random, shutil, signal, subprocess, sys, tarfile, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "ci/inix-simroot-inputs"
RATE, STALL = 2 * 1024 * 1024, 2
CUT = 1024 * 1024  # stall case: bytes sent before the stall; the rest (about 7 MB) is never written, so no socket buffer can hold it
fails = []


def key():
    return subprocess.run(["sh", os.path.join(HERE, "simroot-inputs.sh"), "key"], capture_output=True, text=True, check=True).stdout.strip()


def layer(files):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w", format=tarfile.GNU_FORMAT) as t:
        for name, data in files.items():
            i = tarfile.TarInfo("./" + name); i.size = len(data); i.mode = 0o644; t.addfile(i, io.BytesIO(data))
    return subprocess.run(["zstd", "-q", "-1", "-c"], input=b.getvalue(), capture_output=True, check=True).stdout


OLD = "--old" in sys.argv
K = key()
rnd = random.Random(848)
L1 = layer({"System/Library/Caches/cache.bin": rnd.randbytes(512 * 1024)})
L2 = layer({".inix-simroot": ("key %s\n" % K).encode(), "RuntimeRoot/usr/lib/big.bin": rnd.randbytes(8 * 1024 * 1024), "RuntimeRoot/hi.txt": b"hi\n"})
BLOBS = {"sha256:" + hashlib.sha256(x).hexdigest(): x for x in (L1, L2)}
D1, D2 = list(BLOBS)
MANIFEST = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json", "artifactType": "application/vnd.inix.simroot",
                       "config": {"mediaType": "application/vnd.oci.empty.v1+json", "digest": "sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a", "size": 2},
                       "layers": [{"mediaType": "application/vnd.inix.simroot.layer.v1.tar+zstd", "digest": d, "size": len(BLOBS[d]),
                                   "annotations": {"org.opencontainers.image.title": t}} for d, t in ((D1, "cache.tar.zst"), (D2, "runtime.tar.zst"))]}).encode()


class State:
    mode = "slow"
    log = []           # (path, Range or None, bytes sent), when a response ends
    arrived = []       # (path, Range or None), when a request arrives (not timing-dependent)
    lock = threading.Lock()
    once = set()


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        p = self.path
        if p == "/v2/" or p == "/v2":
            self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers(); return
        if p.startswith("/v2/%s/manifests/" % REPO):
            tag = p.rsplit("/", 1)[1]
            with State.lock: State.arrived.append((tag, None))
            if tag not in ("0.0.0-" + K, "sha256:" + hashlib.sha256(MANIFEST).hexdigest()):
                self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", "application/vnd.oci.image.manifest.v1+json")
            self.send_header("Docker-Content-Digest", "sha256:" + hashlib.sha256(MANIFEST).hexdigest())
            self.send_header("Content-Length", str(len(MANIFEST))); self.end_headers()
            if not head: self.wfile.write(MANIFEST)
            with State.lock: State.log.append((tag, None, 0))
            return
        dg = p.rsplit("/", 1)[1]
        if not p.startswith("/v2/%s/blobs/" % REPO) or dg not in BLOBS:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        body = BLOBS[dg]; rg = self.headers.get("Range"); start = 0
        if rg and rg.startswith("bytes="):
            start = int(rg[6:].split("-")[0])
        part = body[start:]
        with State.lock: State.arrived.append((dg, rg))
        mode = State.mode; first = (mode, dg) not in State.once
        with State.lock: State.once.add((mode, dg))
        if mode == "dead" and dg == D1:
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            with State.lock: State.log.append((dg, rg, 0))
            time.sleep(STALL * 3); return
        if mode == "corrupt" and dg == D1 and first:
            part = bytearray(part); part[len(part) // 2] ^= 1; part = bytes(part)
        self.send_response(206 if start else 200)
        if start: self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(body) - 1, len(body)))
        self.send_header("Content-Length", str(len(part))); self.end_headers()
        cut = CUT if (mode == "stall" and dg == D2 and first) else len(part)
        sent = 0
        try:
            while sent < cut:
                n = min(RATE // 10, cut - sent); self.wfile.write(part[sent:sent + n]); sent += n; time.sleep(0.1)
            if cut < len(part):
                time.sleep(STALL * 3); return
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with State.lock: State.log.append((dg, rg, sent))


def run(env, cache, wait=True, timeout=120):
    e = dict(env, INIX_SIMROOT_CACHE=cache)
    cmd = ["sh", os.path.join(HERE, "simroot-inputs.sh"), "pull"] if OLD else ["sh", os.path.join(HERE, "root-unpack.sh"), "simroot"]
    p = subprocess.Popen(cmd, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    if not wait:
        return p
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL); out, err = p.communicate()
        return "timeout", out.strip(), err
    return p.returncode, out.strip(), err


def check(case, ok, why):
    print("%-9s %s%s" % (case, "ok" if ok else "FAIL", "" if ok else ": " + why), flush=True)
    if not ok: fails.append(case)


def fetches(dg):
    """Requests for a blob as they arrived: (digest, Range or None). Recorded when the request comes in, so a check never races the end of a
    response (the server can still be in its last write when the client is done)."""
    return [x for x in State.arrived if x[0] == dg]


def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = "127.0.0.1:%d" % srv.server_address[1]
    tmp = tempfile.mkdtemp(prefix="inix-848-")
    oras = os.environ.get("ORAS") or next((x for x in (os.path.join(os.environ.get("CI_SCRATCH", "/tmp/ci"), "simroot-inputs", "bin", "oras.real"),
                                                       shutil.which("oras.real"), shutil.which("oras")) if x and os.path.isfile(x)), None)
    if not oras:
        print("root-unpack self-test: no oras (ORAS, $CI_SCRATCH/simroot-inputs/bin/oras.real or oras on PATH)"); return 2
    root = os.path.join(tmp, "simroot-inputs"); os.makedirs(os.path.join(root, "bin"))
    shutil.copy(oras, os.path.join(root, "bin", "oras.real")); shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(root, "bin", "oras"))
    os.chmod(os.path.join(root, "bin", "oras"), 0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("REGISTRY_USER", "REGISTRY_PASSWORD", "INIX_CI_PR_PREFIX")}
    env.update(INIX_CI_REGISTRY=host, INIX_CI_REGISTRY_READ="", INIX_SIMROOT_ROOT=root, INIX_UNPACK_EVERY="1", INIX_FETCH_STALL=str(STALL),
               INIX_FETCH_STALL_RATE="1024", INIX_FETCH_TRIES="2", HOME=tmp)
    path = lambda c: os.path.join(c, K, "root")

    # cold, then warm
    c = os.path.join(tmp, "c-cold"); State.mode = "slow"; State.log = []; State.arrived = []
    rc, out, err = run(env, c)
    files = os.path.join(path(c), "RuntimeRoot/hi.txt")
    check("cold", rc == 0 and out == path(c) and os.path.isfile(os.path.join(c, K, ".ready")) and open(files).read() == "hi\n"
          and not os.access(files, os.W_OK) and (OLD or (os.path.isdir(os.path.join(path(c), "Runtime.simruntime/Contents/Resources/RuntimeRoot"))
                                                        and os.path.islink(os.path.join(path(c), "RuntimeRoot")))) and "MB/s" in err and "unpacking layer 2 of 2" in err and not os.listdir(os.path.join(c, ".blobs")),
          "rc %s out %r\n%s" % (rc, out, err[-1500:]))
    State.log = []; State.arrived = []
    t = time.time(); rc, out, err = run(env, c)
    check("warm", rc == 0 and out == path(c) and not State.arrived and time.time() - t < 10, "rc %s requests %s" % (rc, State.arrived))

    # a stalled response: resumed with Range
    c = os.path.join(tmp, "c-stall"); State.mode = "stall"; State.log = []; State.arrived = []
    rc, out, err = run(env, c, timeout=90)
    a2 = [x for x in State.arrived if x[0] == D2]
    # the first request gets CUT bytes and then nothing: blob-fetch's stall timeout ends it, and the next request asks for the rest from CUT on
    check("stall", rc == 0 and out == path(c) and len(a2) >= 2 and a2[0][1] is None and any(x[1] == "bytes=%d-" % CUT for x in a2[1:])
          and "resuming" in err, "rc %s layer 2 requests as they arrived %s\n%s" % (rc, a2, err[-1500:]))

    # a job cancelled while layer 2 is fetched: the next goes on
    c = os.path.join(tmp, "c-cancel"); State.mode = "slow"; State.log = []; State.arrived = []
    p = run(env, c, wait=False)
    part = os.path.join(c, ".blobs", D2[7:] + ".part")
    t = time.time()
    while time.time() - t < 60 and not (os.path.exists(part) and os.path.getsize(part) > 300 * 1024):
        time.sleep(0.1)
    os.killpg(p.pid, signal.SIGKILL); p.wait()
    had = os.path.getsize(part) if os.path.exists(part) else 0
    n1 = len(fetches(D1)); State.log = []; State.arrived = []
    rc, out, err = run(env, c)
    f2 = fetches(D2)
    check("cancelled", rc == 0 and out == path(c) and had > 0 and n1 == 1 and not fetches(D1) and "layer 1 of 2 (cache.tar.zst) already in" in err
          and "already fetched by a job before" in err and any(x[1] and x[1] != "bytes=0-" for x in f2) and not any(x[1] is None for x in f2),
          "rc %s part %d, layer 1 fetched %d then %d, layer 2 requests %s\n%s" % (rc, had, n1, len(fetches(D1)), f2, err[-1500:]))

    # two jobs at once
    c = os.path.join(tmp, "c-lock"); State.mode = "slow"; State.log = []; State.arrived = []
    a = run(env, c, wait=False); time.sleep(1.5); b = run(env, c, wait=False)
    try:
        oa, ea = a.communicate(timeout=120); ob, eb = b.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        for x in (a, b): os.killpg(x.pid, signal.SIGKILL)
        oa, ea = a.communicate(); ob, eb = b.communicate()
    check("lock", a.returncode == 0 and b.returncode == 0 and oa.strip() == ob.strip() == path(c) and "waiting" in eb and "of 2" in eb
          and len(fetches(D1)) == 1 and len(fetches(D2)) == 1,
          "rc %s %s, layer 1 %s layer 2 %s\nsecond job:\n%s" % (a.returncode, b.returncode, fetches(D1), fetches(D2), eb[-1500:]))

    # a corrupt response
    c = os.path.join(tmp, "c-corrupt"); State.mode = "corrupt"; State.log = []; State.arrived = []
    rc, out, err = run(env, c)
    check("corrupt", rc == 0 and out == path(c) and len(fetches(D1)) >= 2 and "does not match its digest" in err, "rc %s\n%s" % (rc, err[-1500:]))

    # a registry that never sends layer 1
    c = os.path.join(tmp, "c-dead"); State.mode = "dead"; State.log = []; State.arrived = []
    t = time.time(); rc, out, err = run(env, c, timeout=100)
    check("dead", rc != 0 and not os.path.exists(os.path.join(c, K, ".ready")) and time.time() - t < 120 and "could not be fetched" in err,
          "rc %s after %d s\n%s" % (rc, time.time() - t, err[-1500:]))

    # the simulator: false opt-out of the setup action
    setup = os.path.join(os.path.dirname(HERE), "..", ".github", "actions", "setup")
    def roots(v):
        e = dict(env); e.pop("INIX_SIMULATOR", None)
        if v is not None: e["INIX_SIMULATOR"] = v
        r = subprocess.run(["sh", os.path.join(setup, "setup.sh"), "roots"], env=e, capture_output=True, text=True)
        return r.returncode, r.stdout.strip()
    got = {v: roots(v) for v in (None, "true", "false", "maybe")}
    src = open(os.path.join(setup, "setup.sh")).read().splitlines()
    unguarded = [l.strip() for l in src if 'echo "' in l and any(k in l for k in ('SIMROOT=', 'SIMHOME=', 'INIX_SIM_', 'INIX_LSHOST=')) and '[ -z "$simroot" ] ||' not in l]
    act = open(os.path.join(setup, "action.yml")).read()
    check("optout", got[None] == (0, "dxroot simroot") and got["true"] == (0, "dxroot simroot") and got["false"] == (0, "dxroot") and got["maybe"][0] != 0
          and not unguarded and "INIX_SIMULATOR: ${{ inputs.simulator }}" in act and 'default: "true"' in act.split("simulator:", 1)[1].split("tauri-cli:")[0],
          "roots %s; unguarded %s" % (got, unguarded))

    srv.shutdown()
    subprocess.run(["chmod", "-R", "u+w", tmp]); shutil.rmtree(tmp, ignore_errors=True)
    print("root-unpack self-test: %s" % ("%d failed: %s" % (len(fails), ", ".join(fails)) if fails else "all passed"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
