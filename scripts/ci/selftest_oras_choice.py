#!/usr/bin/env python3
"""10.INIX-872: the oras shim reads from the host blob-fetch measured faster (python3 -I selftest_oras_choice.py; about 20 s, exits 1 on a failure).

Two local fake registries serve one image (a manifest and a 4 MB layer) with Basic auth: the "replica" throttled to 300 KB/s (a runner on another node than
the replica, as on a remote node in main run 44192269386: 1.4-2.6 MB/s), the "primary" not throttled. A fake oras.real logs each call. The shim (oras-replica.sh) and
registry-rate.sh (blob-fetch.sh) sit in a ROOT/bin as oras-replica-install.sh puts them. Cases:
  far       no choice file: the first pull probes, writes the choice file, and calls oras.real on the primary (before 872: always the replica first)
  parallel  6 pulls at once with no choice file: one probe (the replica serves 1 probe read), all 6 on the primary
  fetched   blob-fetch.sh fetched a blob first (its probe chose the primary): the next pull uses that choice with no probe of its own
  stale     a choice file older than INIX_REGISTRY_CHOICE_TTL: probed again
  replica   a fresh choice file naming the replica: the replica as before (the ref rewritten), no probe
  near      the replica fast too: the probe chooses it and the pull goes there
  write     a push is never redirected (writes stay on the primary)
"""
import base64, hashlib, http.server, json, os, random, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
SETUP = os.path.join(HERE, "..", "..", ".github", "actions", "setup")
USER, PASSWORD = "u872", "p872"
LAYER = random.Random(872).randbytes(4 * 1024 * 1024)
LDG = "sha256:" + hashlib.sha256(LAYER).hexdigest()
MANIFEST = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                       "config": {"mediaType": "application/vnd.oci.empty.v1+json", "digest": "sha256:" + "4" * 64, "size": 2},
                       "layers": [{"mediaType": "application/octet-stream", "digest": "sha256:" + "1" * 64, "size": 10},
                                  {"mediaType": "application/octet-stream", "digest": LDG, "size": len(LAYER)}]}).encode()
REPO, TAG = "ci/inix-rust-inputs", "0.0.0-872"


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode():
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return
        srv = self.server
        if self.path == f"/v2/{REPO}/manifests/{TAG}":
            body, code = MANIFEST, 200
        elif self.path == f"/v2/{REPO}/blobs/{LDG}":
            srv.blob_reads += 1
            rng = self.headers.get("Range"); a, b = 0, len(LAYER)
            if rng:
                x, y = rng.split("=")[1].split("-"); a = int(x); b = min(int(y) + 1, len(LAYER)) if y else len(LAYER)
            body, code = LAYER[a:b], 206 if rng else 200
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers()
        try:
            for i in range(0, len(body), 16384):
                self.wfile.write(body[i:i + 16384]); self.wfile.flush()
                if srv.rate:
                    time.sleep(16384 / srv.rate)
        except (BrokenPipeError, ConnectionResetError):
            pass


def server(rate):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler); s.rate = rate; s.blob_reads = 0; s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-oras-choice-")
    b = os.path.join(tmp, "root", "bin"); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras"))
    shutil.copy(os.path.join(SETUP, "blob-fetch.sh"), os.path.join(b, "registry-rate.sh"))
    log = os.path.join(tmp, "calls")
    with open(os.path.join(b, "oras.real"), "w") as f:
        f.write(f'#!/bin/sh\necho "$*" >> {log}\n')
    for x in ("oras", "oras.real"):
        os.chmod(os.path.join(b, x), 0o755)
    slow, fast = server(300 * 1024), server(0)
    P, R = f"127.0.0.1:{fast.server_address[1]}", f"127.0.0.1:{slow.server_address[1]}"
    ch = os.path.join(tmp, "registry-choice")
    env = {**{k: v for k, v in os.environ.items() if k != "INIX_CI_PR_PREFIX"}, "INIX_CI_REGISTRY": P, "INIX_CI_REGISTRY_READ": R, "INIX_REGISTRY_CHOICE": ch, "REGISTRY_USER": USER,
           "REGISTRY_PASSWORD": PASSWORD, "INIX_FETCH_PROBE_TIME": "1", "INIX_FETCH_PROBE": "1048576", "INIX_FETCH_GOOD": "10000000"}
    bad = []

    def pulls(n=1, args=None):
        open(log, "w").close()
        args = args or ["pull", "--plain-http", f"{P}/{REPO}:{TAG}", "-o", tmp]
        ps = [subprocess.Popen([os.path.join(b, "oras")] + args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for _ in range(n)]
        errs = [p.communicate(timeout=120)[1].decode() for p in ps]
        calls = [l for l in open(log).read().splitlines() if not l.startswith("login")]
        return calls, errs

    def case(name, ok, detail):
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
        if not ok:
            bad.append(name)

    def reset(sr=300 * 1024):
        slow.rate = sr; slow.blob_reads = fast.blob_reads = 0
        for x in (ch, ch + ".lock"):
            if os.path.exists(x):
                os.remove(x)

    reset(); calls, errs = pulls()
    choice = open(ch).read().split() if os.path.exists(ch) else []
    case("far", len(calls) == 1 and f"{P}/{REPO}" in calls[0] and choice[:1] == [P], f"oras.real {calls}, choice {choice}")

    reset(); calls, errs = pulls(6)
    case("parallel", len(calls) == 6 and all(f"{P}/{REPO}" in c for c in calls) and slow.blob_reads == 1,
         f"{sum(f'{P}/' in c for c in calls)} of {len(calls)} on the primary, replica probe reads {slow.blob_reads}")

    reset()
    r = subprocess.run(["sh", os.path.join(SETUP, "blob-fetch.sh"), REPO, LDG, os.path.join(tmp, "blob")], env={**env, "REG": P}, capture_output=True, text=True)
    n0 = slow.blob_reads + fast.blob_reads; calls, errs = pulls()
    case("fetched", r.returncode == 0 and len(calls) == 1 and f"{P}/{REPO}" in calls[0] and slow.blob_reads + fast.blob_reads == n0,
         f"blob-fetch rc {r.returncode}, oras.real {calls}, probe reads by the shim {slow.blob_reads + fast.blob_reads - n0}")

    reset(); open(ch, "w").write(f"{P} 1 2 {int(time.time()) - 2000}\n"); calls, errs = pulls()
    case("stale", slow.blob_reads == 1 and int(open(ch).read().split()[3]) > time.time() - 60 and f"{P}/{REPO}" in calls[0], f"replica probe reads {slow.blob_reads}, {calls}")

    reset(); open(ch, "w").write(f"{R} 100000000 -1 {int(time.time())}\n"); calls, errs = pulls()
    case("replica", len(calls) == 1 and f"{R}/{REPO}" in calls[0] and slow.blob_reads == 0, f"oras.real {calls}, probe reads {slow.blob_reads}")

    reset(sr=0); calls, errs = pulls()
    choice = open(ch).read().split() if os.path.exists(ch) else []
    case("near", len(calls) == 1 and f"{R}/{REPO}" in calls[0] and choice[:1] == [R] and fast.blob_reads == 0, f"oras.real {calls}, choice {choice}, primary reads {fast.blob_reads}")

    reset(); calls, errs = pulls(args=["push", "--plain-http", f"{P}/{REPO}:{TAG}", "x"])
    # 10.INIX-894: a write also gets --registry-config of its own (selftest_relogin894.py), so the call is compared by its prefix
    case("write", len(calls) == 1 and calls[0].startswith(f"push --plain-http {P}/{REPO}:{TAG} x") and slow.blob_reads + fast.blob_reads == 0, f"oras.real {calls}")

    slow.shutdown(); fast.shutdown(); shutil.rmtree(tmp)
    print("selftest_oras_choice: " + (f"FAIL ({', '.join(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
