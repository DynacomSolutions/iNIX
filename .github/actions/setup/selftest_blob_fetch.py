#!/usr/bin/env python3
"""10.INIX-803: blob-fetch.sh against a slow fake registry (python3 -I selftest_blob_fetch.py, exits 1 on a failure).

A local HTTP server serves one blob under the registry API path, throttled, with Range support, Basic auth, and per-case faults. Scaled down (a 3 MB blob
at 400 KB/s, so about 8 s whole; stall timeout 2 s), the cases are the ones seen on a slow node:
  old-cap   the 10.INIX-785 fetch (one stream, a fixed cap per attempt, from zero each time) fails when the whole transfer takes longer than the cap
  slow      blob-fetch.sh, same server and same cap length as its stall timeout: completes, because a slow but moving stream is never cut
  stall     the first response sends half the blob and then nothing: the attempt ends after the stall timeout and the next one resumes with a Range request
  drop      the first response is cut after a third: resumed, not restarted
  corrupt   the first full response has a flipped byte: the digest check deletes it and the blob is fetched again
  norange   the server ignores Range (200 with the whole blob): the part is dropped and the blob fetched whole
  replica   the replica host refuses connections: the primary serves it
  auth      a wrong password: fails within the attempt limit, no hang
10.INIX-858, the host order by a measured read (the cases above run with INIX_FETCH_PROBE=0, so the probe is not their first request):
  far       the replica is slow (a runner on another node than the replica) and the primary fast: the probe picks the primary
  near      the replica is fast: it is used and the primary is not probed at all
  recovery  a slow transfer from the primary resumes on the replica after it recovers
  busy      both hosts stay slow: the primary completes across several windows
  fallback  the replica passes the probe but stalls on the transfer: the primary finishes it
  busy-norange  a slow server ignores Range: the full retry has no recheck window
  failed-full   the primary ignores Range and fails full retries: the replica resumes twice
  busy-stall    a replica stalls after 512 bytes with rechecks active: the primary resumes at 512
  busy-corrupt  corrupt downloads span multiple windows: two digest failures exhaust the budget
  rate      blob-fetch.sh --rate prints the faster host and its rate
152.654, a run with no release login (INIX_CI_PR_PREFIX): a pull request's CI pushed the bundle to dynacomsolutions/inix-pr/NAME, not ci/NAME:
  pr-only   ci/NAME has no such blob (404 to a HEAD): blob-fetch.sh reads it from the prefix repository
  pr-main   ci/NAME has it: that is read, and the prefix repository gets no request
  pr-off    no prefix (a run on main) and the blob only in the prefix repository: fails, nothing reads there
"""
import base64, hashlib, http.server, os, random, socket, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
SIZE, RATE, STALL = 3 * 1024 * 1024, 400 * 1024, 2
BLOB = random.Random(803).randbytes(SIZE)
DIGEST = "sha256:" + hashlib.sha256(BLOB).hexdigest()
REPO = "ci/inix-xcode-trim"
# a pull request run sets INIX_CI_PR_PREFIX for the job; the cases must not inherit it (152.654)
ENV0 = {k: v for k, v in os.environ.items() if k != "INIX_CI_PR_PREFIX"}
USER, PASSWORD = "u803", 'p"w\\d'
PRREPO = "dynacomsolutions/inix-pr/inix-xcode-trim"


class State:
    mode = "slow"
    repos = {REPO}   # the repositories that hold the blob
    paths = []       # every request path of a case (152.654)
    requests = []    # [Range header or None, bytes sent], in arrival order (the main server)
    hits = {}        # port -> requests, every server
    ranges = {}      # port -> Range headers, every server


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        State.paths.append(("HEAD", self.path))
        ok = self.headers.get("Authorization") == "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode() and \
            any(self.path == f"/v2/{r}/blobs/{DIGEST}" for r in State.repos)
        self.send_response(200 if ok else 404); self.send_header("Content-Length", str(SIZE if ok else 0)); self.end_headers()

    def do_GET(self):
        State.paths.append(("GET", self.path))
        want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if self.headers.get("Authorization") != want:
            self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="r"'); self.send_header("Content-Length", "0"); self.end_headers(); return
        if not any(self.path == f"/v2/{r}/blobs/{DIGEST}" for r in State.repos):
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        rng = self.headers.get("Range")
        port = self.server.server_address[1]; State.hits[port] = State.hits.get(port, 0) + 1
        State.ranges.setdefault(port, []).append(rng)
        if getattr(self.server, "refuse_first", False) and State.hits[port] == 1:
            self.send_response(503); self.send_header("Content-Length", "0"); self.end_headers(); return
        if getattr(self.server, "refuse_full", False) and not rng:
            self.send_response(503); self.send_header("Content-Length", "0"); self.end_headers(); return
        probe = rng and not rng.endswith("-")
        stalls = getattr(self.server, "stall_downloads", False) and not probe
        rate = getattr(self.server, "rate", RATE)
        rec = [rng, 0]
        if rate == RATE:
            State.requests.append(rec)
        first = len(State.requests) == 1   # logged on arrival, bytes filled in as sent
        accepts_range = State.mode != "norange" and not getattr(self.server, "refuse_full", False)
        start = int(rng.split("=")[1].split("-")[0]) if rng and accepts_range else 0
        if probe and accepts_range:
            body_end = int(rng.split("-")[1]) + 1                         # a bounded Range (the probe)
        else:
            body_end = SIZE
        if start >= SIZE:
            self.send_response(416); self.send_header("Content-Range", f"bytes */{SIZE}"); self.send_header("Content-Length", "0"); self.end_headers()
            return
        body = bytearray(BLOB[start:body_end])
        if State.mode == "busy-corrupt" and State.ranges[port].count(None) <= 2 and not probe:
            body[-1] ^= 0xFF
        elif State.mode == "corrupt" and first:
            body[len(body) // 2] ^= 0xFF
        self.send_response(206 if start or body_end < SIZE else 200)
        if body_end < SIZE and not start:
            self.send_header("Content-Range", f"bytes 0-{body_end - 1}/{SIZE}")
        if start:
            self.send_header("Content-Range", f"bytes {start}-{body_end - 1}/{SIZE}")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        cut = {"stall": SIZE // 2, "drop": SIZE // 3}.get(State.mode) if first else None
        if start < getattr(self.server, "drop_before", 0):
            cut = start + 64 * 1024
        sent = 0
        try:
            if stalls:
                stall_bytes = getattr(self.server, "stall_bytes", 0 if rng else 16384)
                self.wfile.write(body[:stall_bytes]); self.wfile.flush()
                time.sleep(30)
                self.close_connection = True
                return
            while sent < len(body):
                if cut is not None and start + sent >= cut:
                    if State.mode == "stall":
                        time.sleep(30)      # nothing more; the client must give up on its own
                    break                   # drop: close mid-body
                n = min(16384, len(body) - sent)
                self.wfile.write(body[sent:sent + n]); self.wfile.flush(); sent += n; rec[1] = sent
                time.sleep(n / rate)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def fetch(tmp, host, replica="", password=PASSWORD, tries="5", probe="0", extra=None, timeout=120):
    out = os.path.join(tmp, "blob")
    for f in (out, out + ".part"):
        if os.path.exists(f):
            os.remove(f)
    env = {**ENV0, "REG": host, "INIX_CI_REGISTRY_READ": replica, "REGISTRY_USER": USER, "REGISTRY_PASSWORD": password,
           "INIX_FETCH_STALL": str(STALL), "INIX_FETCH_STALL_RATE": "1024", "INIX_FETCH_TRIES": tries,
           "INIX_FETCH_PROBE": probe, **(extra or {})}
    t = time.time()
    try:
        r = subprocess.run(["sh", os.path.join(HERE, "blob-fetch.sh"), REPO, DIGEST, out],
                           env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        return False, time.time() - t, str(exc)
    ok = r.returncode == 0 and os.path.exists(out) and open(out, "rb").read() == BLOB
    return ok, time.time() - t, r.stderr


def main():
    port = free_port(); host = f"127.0.0.1:{port}"
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    whole = SIZE / RATE; cap = whole / 2           # the old fixed cap, scaled: shorter than one slow transfer, as 300 s was on a busy CI node
    bad = []
    tmp = tempfile.mkdtemp(prefix="selftest-blob-fetch-")

    def case(name, cond, detail):
        print(("PASS " if cond else "FAIL ") + f"{name}: {detail}", flush=True)
        if not cond:
            bad.append(name)

    # old-cap: the 10.INIX-785 loop: 3 attempts, each a fresh stream bounded by a fixed total time
    State.mode, State.requests = "slow", []
    auth = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
    got = None
    for _ in range(3):
        r = subprocess.run(["timeout", str(cap), "curl", "-fsS", "-H", f"Authorization: Basic {auth}", f"http://{host}/v2/{REPO}/blobs/{DIGEST}"],
                           capture_output=True)
        if r.returncode == 0 and hashlib.sha256(r.stdout).hexdigest() == DIGEST[7:]:
            got = r.stdout; break
    case("old-cap", got is None, f"3 attempts capped at {cap:.1f} s each fail on a {whole:.1f} s transfer (expected)")

    State.mode, State.requests = "slow", []
    ok, dt, err = fetch(tmp, host)
    case("slow", ok and dt > cap, f"{dt:.1f} s, longer than the old cap, with a {STALL} s stall timeout; {err.strip()[-160:]}")

    State.mode, State.requests = "stall", []
    ok, dt, err = fetch(tmp, host)
    resumed = any(r and r.startswith(f"bytes={SIZE // 2}") for r, _ in State.requests[1:])
    case("stall", ok and resumed and dt < whole + 4 * STALL + 6, f"{dt:.1f} s, requests {State.requests}")

    State.mode, State.requests = "drop", []
    ok, dt, err = fetch(tmp, host)
    served = sum(s for _, s in State.requests)
    case("drop", ok and len(State.requests) >= 2 and State.requests[1][0] and served <= SIZE + 32768, f"{served} bytes served for {SIZE}, requests {State.requests}")

    State.mode, State.requests = "corrupt", []
    ok, dt, err = fetch(tmp, host)
    case("corrupt", ok and len(State.requests) == 2 and "does not match" in err, f"requests {State.requests}")

    # norange: a part from an earlier attempt, and a server that answers the Range request with the whole blob (200)
    State.mode, State.requests = "norange", []
    out = os.path.join(tmp, "blob3")
    open(out + ".part", "wb").write(BLOB[: SIZE // 4])
    env = {**ENV0, "REG": host, "INIX_CI_REGISTRY_READ": "", "REGISTRY_USER": USER, "REGISTRY_PASSWORD": PASSWORD, "INIX_FETCH_STALL": str(STALL),
           "INIX_FETCH_PROBE": "0"}
    r = subprocess.run(["sh", os.path.join(HERE, "blob-fetch.sh"), REPO, DIGEST, out], env=env, capture_output=True, text=True, timeout=120)
    ok = r.returncode == 0 and open(out, "rb").read() == BLOB
    case("norange", ok, f"rc {r.returncode}, requests {State.requests}")

    State.mode, State.requests = "slow", []
    ok, dt, err = fetch(tmp, host, replica=f"127.0.0.1:{free_port()}")
    case("replica", ok and "could not serve" in err, f"{dt:.1f} s")

    State.mode, State.requests = "slow", []
    ok, dt, err = fetch(tmp, host, password="wrong", tries="2")
    case("auth", not ok and dt < 30, f"failed after {dt:.1f} s: {err.strip().splitlines()[-1] if err.strip() else ''}")

    # 10.INIX-858: a slow server (the replica across the WAN) and a fast one (the primary next to the runner); probe 256 KB, 1 s each
    def server(rate):
        p = free_port(); s = http.server.ThreadingHTTPServer(("127.0.0.1", p), Handler); s.daemon_threads = True; s.rate = rate
        threading.Thread(target=s.serve_forever, daemon=True).start(); return s, f"127.0.0.1:{p}"
    slow, slowh = server(100 * 1024)
    fast, fasth = server(20 * 1024 * 1024)
    probe = {"INIX_FETCH_PROBE_TIME": "1", "INIX_FETCH_GOOD": str(5 * 1024 * 1024)}
    State.mode, State.hits = "slow", {}
    ok, dt, err = fetch(tmp, fasth, replica=slowh, probe=str(256 * 1024), extra=probe)
    case("far", ok and f"fetching from {fasth}" in err and dt < 10, f"{dt:.1f} s; {err.strip().splitlines()[0] if err.strip() else ''}")
    State.mode, State.hits = "slow", {}
    ok, dt, err = fetch(tmp, slowh, replica=fasth, probe=str(256 * 1024), extra=probe)
    case("near", ok and f"fetching from {fasth}" in err and State.hits.get(int(slowh.split(":")[1]), 0) == 0, f"{dt:.1f} s, hits {State.hits}")
    env = {**ENV0, "REG": fasth, "INIX_CI_REGISTRY_READ": slowh, "REGISTRY_USER": USER, "REGISTRY_PASSWORD": PASSWORD,
           "INIX_FETCH_PROBE": str(256 * 1024), **probe}
    r = subprocess.run(["sh", os.path.join(HERE, "blob-fetch.sh"), "--rate", REPO, DIGEST], env=env, capture_output=True, text=True, timeout=60)
    out = r.stdout.split()
    case("rate", r.returncode == 0 and len(out) == 2 and out[0] == fasth and int(out[1]) > 1024 * 1024, f"rc {r.returncode}, {r.stdout.strip()!r}")

    State.mode, State.hits, State.ranges, State.requests = "slow", {}, {}, []
    fast.refuse_first = True
    recovery = {**probe, "INIX_FETCH_RECHECK": "3", "INIX_FETCH_RECHECK_RATE": str(1024 * 1024)}
    ok, dt, err = fetch(tmp, host, replica=fasth, probe=str(256 * 1024), extra=recovery)
    replica_ranges = State.ranges.get(fast.server_address[1], [])
    primary_ranges = State.ranges.get(port, [])
    case("recovery", ok and len(primary_ranges) == 2 and primary_ranges[-1] is None
         and len(replica_ranges) == 3 and replica_ranges[-1]
         and replica_ranges[-1].endswith("-") and replica_ranges[-1] != "bytes=0-"
         and replica_ranges[-2].startswith(replica_ranges[-1]),
         f"{dt:.1f} s, primary ranges {primary_ranges}, replica ranges {replica_ranges}; {err.strip()}")

    State.mode, State.hits, State.ranges, State.requests = "slow", {}, {}, []
    ok, dt, err = fetch(tmp, host, replica=slowh, probe=str(256 * 1024), extra=recovery)
    primary_ranges = State.ranges.get(port, [])
    replica_ranges = State.ranges.get(slow.server_address[1], [])
    case("busy", ok and len(primary_ranges) >= 4 and len(replica_ranges) >= 3
         and all(rng and not rng.endswith("-") for rng in replica_ranges),
         f"{dt:.1f} s, primary ranges {primary_ranges}, replica ranges {replica_ranges}; {err.strip()}")
    srv.rate = 1200 * 1024
    State.mode, State.hits, State.ranges = "slow", {}, {}
    fast.refuse_first = False
    fast.stall_downloads = True
    ok, dt, err = fetch(tmp, host, replica=fasth, probe=str(256 * 1024), tries="2", extra=probe)
    primary_ranges = State.ranges.get(port, [])
    replica_ranges = State.ranges.get(fast.server_address[1], [])
    case("fallback", ok and f"fetching from {fasth}" in err and primary_ranges == ["bytes=16384-"]
         and replica_ranges == ["bytes=0-262143", None],
         f"{dt:.1f} s, primary ranges {primary_ranges}, replica ranges {replica_ranges}; {err.strip()}")

    State.hits, State.ranges = {}, {}
    fast.stall_downloads = False
    fast.drop_before = 128 * 1024
    srv.refuse_full = True
    ok, dt, err = fetch(tmp, host, replica=fasth, tries="2")
    primary_ranges = State.ranges.get(port, [])
    replica_ranges = State.ranges.get(fast.server_address[1], [])
    case("failed-full", ok and primary_ranges == ["bytes=65536-", None, "bytes=131072-", None]
         and replica_ranges == [None, "bytes=65536-", "bytes=131072-"],
         f"{dt:.1f} s, primary ranges {primary_ranges}, replica ranges {replica_ranges}; {err.strip()}")
    del fast.drop_before, srv.refuse_full

    State.hits, State.ranges = {}, {}
    fast.stall_downloads = True
    fast.stall_bytes = 512
    srv.refuse_first = True
    srv.rate = 768 * 1024
    # mo-v3vqcw: the window is far longer than the 1 s stall limit. With 3 s, a busy node reached the window before curl saw the stall.
    stall_windows = {**probe, "INIX_FETCH_STALL": "1", "INIX_FETCH_RECHECK": "30",
                     "INIX_FETCH_GOOD": str(1024**3), "INIX_FETCH_RECHECK_RATE": str(1024**3)}
    ok, dt, err = fetch(tmp, host, replica=fasth, probe=str(256 * 1024), tries="2", extra=stall_windows, timeout=16)
    primary_ranges = State.ranges.get(port, [])
    replica_ranges = State.ranges.get(fast.server_address[1], [])
    case("busy-stall", ok and primary_ranges == ["bytes=0-262143", "bytes=512-"]
         and replica_ranges == ["bytes=0-262143", None],
         f"{dt:.1f} s, primary ranges {primary_ranges}, replica ranges {replica_ranges}; {err.strip()}")
    del fast.stall_bytes, srv.refuse_first
    srv.rate = 1200 * 1024

    windows = {**probe, "INIX_FETCH_RECHECK": "1", "INIX_FETCH_RECHECK_RATE": str(10 * 1024 * 1024)}
    State.mode, State.hits, State.ranges = "norange", {}, {}
    ok, dt, err = fetch(tmp, host, replica=slowh, probe=str(256 * 1024), tries="2", extra=windows, timeout=25)
    primary_ranges = State.ranges.get(port, [])
    case("busy-norange", ok and primary_ranges.count(None) == 2 and primary_ranges[-1] is None
         and any(rng and rng.endswith("-") for rng in primary_ranges),
         f"{dt:.1f} s, primary ranges {primary_ranges}; {err.strip()}")

    State.mode, State.hits, State.ranges = "busy-corrupt", {}, {}
    ok, dt, err = fetch(tmp, host, replica=slowh, probe=str(256 * 1024), tries="2", extra=windows)
    primary_ranges = State.ranges.get(port, [])
    case("busy-corrupt", not ok and not os.path.exists(os.path.join(tmp, "blob"))
         and not os.path.exists(os.path.join(tmp, "blob.part")) and primary_ranges.count(None) == 2
         and sum(bool(rng and rng.endswith("-")) for rng in primary_ranges) >= 2
         and "2 digest failures" in err,
         f"{dt:.1f} s, primary ranges {primary_ranges}; {err.strip()}")
    del srv.rate
    slow.shutdown(); fast.shutdown()

    # 152.654: the blob is only in the pull request repository of the same name, or in both
    pr = {"INIX_CI_PR_PREFIX": "dynacomsolutions/inix-pr"}
    State.mode, State.hits, State.requests, State.repos, State.paths = "slow", {}, [], {PRREPO}, []
    ok, dt, err = fetch(tmp, host, extra=pr)
    case("pr-only", ok and ("GET", f"/v2/{PRREPO}/blobs/{DIGEST}") in State.paths and ("GET", f"/v2/{REPO}/blobs/{DIGEST}") not in State.paths,
         f"{dt:.1f} s, {State.paths[:3]}")
    State.mode, State.requests, State.repos, State.paths = "slow", [], {REPO, PRREPO}, []
    ok, dt, err = fetch(tmp, host, extra=pr)
    case("pr-main", ok and all(PRREPO not in p for _, p in State.paths), f"{dt:.1f} s, {State.paths[:3]}")
    State.mode, State.requests, State.repos, State.paths = "slow", [], {PRREPO}, []
    ok, dt, err = fetch(tmp, host, tries="1")
    case("pr-off", not ok and all(PRREPO not in p for _, p in State.paths), f"failed after {dt:.1f} s as expected, {State.paths[:3]}")

    srv.shutdown()
    subprocess.run(["rm", "-rf", tmp])
    print("selftest_blob_fetch: " + ("FAIL " + ", ".join(bad) if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
