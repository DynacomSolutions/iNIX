#!/usr/bin/env python3
"""10.INIX-872: setup-rate.sh against a fake registry (python3 -I selftest_setup_rate.py; about 30 s, exits 1 on a failure).

A local HTTP server serves manifests and blobs with Basic auth; its bandwidth is one budget shared by every connection (as a remote node in main run 44192269386:
one stream 107 MB/s, 7 streams 12-18 MB/s each). Scaled down: 4 blob-fetch layers of 20 MB, an oras artefact of 4 MB, a limit of 15 s, no overhead.
  shared    a 4 MB/s budget: one stream gets 4 MB/s, which 858's rule (one stream against the runtime's 20 MB in 15 s, 1.3 MB/s) calls fast; the
            aggregate is 4 MB/s too, 80 MB + 4 MB take 21 s: setup-rate.sh says slow
  free      no budget: fast
  fallback  the first blob-fetch artefact is missing, its fallback (the full artefact, 2 layers) is there: measured with the fallback's layers
  missing   an oras artefact is missing: "fail", exit 1
  pr-prefix 152.654: a pull request run (INIX_CI_PR_PREFIX) with no release login: its CI pushed the inputs to dynacomsolutions/inix-pr/NAME, so ci/NAME has none of them.
            The tags and the blobs are served only there (the fake checks the repository of a blob request, as zot does): measured as the setup reads them
  pr-built  10.INIX-876: a PR built the inputs, so only the tag KEY exists, not 0.0.0-KEY (#955). The first blob-fetch artefact is missing, and
            its fallback, the second blob-fetch artefact and the oras artefact have only KEY: measured with them, as the setup reads them
"""
import base64, http.server, json, os, re, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
USER, PASSWORD = "u872", "p872"
MB = 1000 * 1000
BUF = os.urandom(20 * MB)
ART = {  # name:tag -> layer sizes
    "inix-trim:0.0.0-1": [20 * MB, 20 * MB],
    "inix-full:0.0.0-1": [20 * MB, 20 * MB, 20 * MB],
    "inix-root:0.0.0-2": [20 * MB, 20 * MB],
    "inix-rust-inputs:0.0.0-3": [4 * MB],
}
SIZES = {}
BLOB_NAME = {}   # blob digest -> artefact name, so a blob is served only from the repository that holds its artefact
PR = "dynacomsolutions/inix-pr"


def manifest(name):
    layers = []
    for i, s in enumerate(ART[name]):
        dg = "sha256:" + f"{abs(hash((name, i))):064x}"[-64:]
        SIZES[dg] = s; BLOB_NAME[dg] = name.split(":")[0]; layers.append({"mediaType": "application/octet-stream", "digest": dg, "size": s})
    return json.dumps({"schemaVersion": 2, "config": {"mediaType": "application/vnd.oci.empty.v1+json", "digest": "sha256:" + "4" * 64, "size": 2},
                       "layers": layers}).encode()


class Bucket:
    rate = 0; lock = threading.Lock(); next_t = 0.0

    @classmethod
    def take(cls, n):
        if not cls.rate:
            return
        with cls.lock:
            now = time.monotonic(); cls.next_t = max(cls.next_t, now) + n / cls.rate; wait = cls.next_t - now
        time.sleep(max(0.0, wait))


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    missing = set()
    bare = set()   # names a PR built: only the tag KEY, no 0.0.0-KEY
    pronly = set()   # names that only dynacomsolutions/inix-pr/NAME holds (a pull request's CI pushed them there); ci/NAME has none

    def art(self, name, tag):
        if name in self.missing:
            return None
        if name in self.bare:
            return None if tag.startswith("0.0.0-") else f"{name}:0.0.0-{tag}"
        return f"{name}:{tag}"

    def log_message(self, *a):
        pass

    def holds(self, repo, name):
        return repo == (PR if name in self.pronly else "ci") + "/" + name

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode():
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return
        p = self.path.split("/")   # /v2/REPO/manifests/TAG or /v2/REPO/blobs/DIGEST, REPO = ci/NAME or dynacomsolutions/inix-pr/NAME
        body = None
        repo = "/".join(p[2:-2]) if len(p) >= 6 else ""
        name = p[-3] if len(p) >= 6 else ""
        if len(p) >= 6 and p[-2] == "manifests" and self.holds(repo, name) and self.art(name, p[-1]) in ART:
            body, code = manifest(self.art(name, p[-1])), 200
        elif len(p) >= 6 and p[-2] == "blobs" and p[-1] in SIZES and self.holds(repo, BLOB_NAME[p[-1]]):
            if self.command == "HEAD":
                self.send_response(200); self.send_header("Content-Length", str(SIZES[p[-1]])); self.end_headers(); return
            size = SIZES[p[-1]]; a, b = 0, size; rng = self.headers.get("Range")
            if rng:
                x, y = rng.split("=")[1].split("-"); a = int(x); b = min(int(y) + 1, size) if y else size
            self.send_response(206 if rng else 200); self.send_header("Content-Length", str(b - a)); self.end_headers()
            try:
                while a < b:
                    n = min(65536, b - a); Bucket.take(n); self.wfile.write(BUF[a % len(BUF):a % len(BUF) + n]); a += n
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if body is None:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    reg = f"127.0.0.1:{srv.server_address[1]}"
    for a in ART:
        manifest(a)
    tmp = tempfile.mkdtemp(prefix="selftest-setup-rate-")
    arts = "blob inix-trim 0.0.0-1 inix-full 0.0.0-1\nblob inix-root 0.0.0-2\noras inix-rust-inputs 0.0.0-3"
    env = {**{k: v for k, v in os.environ.items() if k != "INIX_CI_PR_PREFIX"}, "REG": reg, "INIX_CI_REGISTRY_READ": "", "REGISTRY_USER": USER, "REGISTRY_PASSWORD": PASSWORD, "INIX_RATE_ARTEFACTS": arts,
           "INIX_SETUP_LIMIT": "15", "INIX_SETUP_OVERHEAD": "0", "INIX_RATE_TIME": "3", "INIX_FETCH_PROBE": "4000000", "INIX_FETCH_PROBE_TIME": "2",
           "INIX_REGISTRY_CHOICE": os.path.join(tmp, "registry-choice"), "INIX_RATE_BYTES_FILE": os.path.join(tmp, "bytes")}
    bad = []

    def run():
        r = subprocess.run(["sh", os.path.join(HERE, "setup-rate.sh")], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, (r.stdout.strip().splitlines() or [""])[-1], r.stderr

    def case(name, ok, detail):
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
        if not ok:
            bad.append(name)

    Bucket.rate = 4 * MB
    one = subprocess.run(["sh", os.path.join(HERE, "blob-fetch.sh"), "--rate", "ci/inix-trim", next(iter(SIZES))], env=env, capture_output=True, text=True).stdout.split()
    old_fast = int(one[1]) >= 20 * MB // 15
    rc, last, err = run()
    case("shared", rc == 0 and last.startswith("slow ") and old_fast,
         f"858's rule: one stream {int(one[1]) // MB} MB/s against {20 * MB // 15 // MB + 1} MB/s needed: {'fast' if old_fast else 'slow'}; setup-rate.sh: {last} {err[-200:]}")
    Bucket.rate = 0
    rc, last, err = run()
    case("free", rc == 0 and last.startswith("fast ") and "4 blob-fetch layers" in last, f"{last} {err[-200:]}")
    # 10.INIX-935: the layer bytes (blob-fetch and oras) go to INIX_RATE_BYTES_FILE, for the timing job's check of the bytes its cold run receives
    m = re.search(r"for (\d+) MB; oras (\d+) MB", last)
    got = open(env["INIX_RATE_BYTES_FILE"]).read().strip()
    case("bytes-file", m is not None and got.isdigit() and abs(int(got) - (int(m.group(1)) + int(m.group(2))) * MB) <= 2 * MB, f"file {got}, line {last}")
    Handler.missing = {"inix-trim"}
    rc, last, err = run()
    case("fallback", rc == 0 and last.startswith("fast ") and "5 blob-fetch layers" in last and " 100 MB" in last, f"{last} {err[-200:]}")
    Handler.missing = {"inix-rust-inputs"}
    rc, last, err = run()
    case("missing", rc == 1 and last.startswith("fail ") and "inix-rust-inputs" in last, f"rc {rc}: {last}")
    Handler.missing = {"inix-trim"}; Handler.bare = {"inix-full", "inix-root", "inix-rust-inputs"}
    rc, last, err = run()
    case("pr-built", rc == 0 and last.startswith("fast ") and "5 blob-fetch layers" in last and " 100 MB" in last and "oras 4 MB" in last,
         f"rc {rc}: {last} {err[-200:]}")
    # 152.654: only dynacomsolutions/inix-pr/NAME holds three of the artefacts. Without the prefix (a run on main) none is found: "fail", exit 1.
    Handler.missing = {"inix-trim"}; Handler.bare = set(); Handler.pronly = {"inix-full", "inix-root", "inix-rust-inputs"}
    rc, last, err = run()
    case("pr-prefix-off", rc == 1 and last.startswith("fail "), f"rc {rc}: {last}")
    env["INIX_CI_PR_PREFIX"] = PR
    rc, last, err = run()
    case("pr-prefix", rc == 0 and last.startswith("fast ") and "5 blob-fetch layers" in last and " 100 MB" in last and "oras 4 MB" in last,
         f"rc {rc}: {last} {err[-200:]}")
    srv.shutdown()
    print("selftest_setup_rate: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
