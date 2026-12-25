#!/usr/bin/env python3
"""10.INIX-874: parallel oras shims log in to the replica without a shared Docker config (python3 -I selftest_oras_login.py [ORAS]; about 1 min, exits 1 on a failure).

Main consumer setup 44240854690: six oras-replica.sh shims ran at the same moment, each `oras login` to the replica, all writing one ~/.docker/config.json,
while common.sh's primary logins wrote the same file. inix-rust-inputs then found no credential for the replica ("basic credential not found"), logged
"replica ... could not serve" and pulled 158 s from the primary: cold setup 187 s > 180 s. Here, with the real oras (ORAS, or oras on PATH; skipped, exit
0, when there is none) as oras.real: two local fake registries (the "primary" and the "replica") serve one small image with Basic auth. The primary is
logged in once in HOME's ~/.docker/config.json, as common.sh does. Each round starts 6 shims that pull from the primary's address (so the shim sends them
to the replica) and 6 primary logins beside them (common.sh's, one for each recipe root). Every pull must come from the replica: no "could not serve"
line, the replica serves 6 manifests, the primary none. The shared config must still hold the primary's credential at the end (a lost update of it
fails later primary reads), and the replica's password must not be in it (the shim keeps it in a file of its own).
"""
import base64, hashlib, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
USER, PASSWORD = "u874", "p874"
LAYER = b"inix-874\n" * 64
LDG = "sha256:" + hashlib.sha256(LAYER).hexdigest()
CFG = b"{}"
CDG = "sha256:" + hashlib.sha256(CFG).hexdigest()
MANIFEST = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                       "config": {"mediaType": "application/vnd.oci.empty.v1+json", "digest": CDG, "size": len(CFG)},
                       "layers": [{"mediaType": "application/octet-stream", "digest": LDG, "size": len(LAYER),
                                   "annotations": {"org.opencontainers.image.title": "f874"}}]}).encode()
MDG = "sha256:" + hashlib.sha256(MANIFEST).hexdigest()
REPO, TAG = "ci/inix-rust-inputs", "0.0.0-874"
ROUNDS, PAR = 8, 6


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode():
            return self.reply(401, headers=[("WWW-Authenticate", 'Basic realm="inix-874"')])
        if self.path == "/v2/" or self.path == "/v2":
            return self.reply(200, b"{}", [("Content-Type", "application/json")])
        if self.path in (f"/v2/{REPO}/manifests/{TAG}", f"/v2/{REPO}/manifests/{MDG}"):
            if self.command == "GET":
                with self.server.lock:
                    self.server.manifests += 1
            return self.reply(200, MANIFEST, [("Content-Type", "application/vnd.oci.image.manifest.v1+json"), ("Docker-Content-Digest", MDG)])
        for dg, body in ((LDG, LAYER), (CDG, CFG)):
            if self.path == f"/v2/{REPO}/blobs/{dg}":
                return self.reply(200, body, [("Content-Type", "application/octet-stream"), ("Docker-Content-Digest", dg)])
        self.reply(404)


def server():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler); s.daemon_threads = True; s.manifests = 0; s.lock = threading.Lock()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def main():
    oras = sys.argv[1] if len(sys.argv) > 1 else shutil.which("oras")
    if not oras or not os.access(oras, os.X_OK):
        print("selftest_oras_login: SKIP (no oras binary)")
        return 0
    tmp = tempfile.mkdtemp(prefix="selftest-oras-login-")
    home = os.path.join(tmp, "home"); b = os.path.join(tmp, "root", "bin"); os.makedirs(home); os.makedirs(b)
    shutil.copy(os.path.join(HERE, "oras-replica.sh"), os.path.join(b, "oras")); os.chmod(os.path.join(b, "oras"), 0o755)
    os.symlink(os.path.realpath(oras), os.path.join(b, "oras.real"))
    prim, repl = server(), server()
    P, R = f"127.0.0.1:{prim.server_address[1]}", f"127.0.0.1:{repl.server_address[1]}"
    ch = os.path.join(tmp, "registry-choice")
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKER_") and k != "INIX_CI_PR_PREFIX"}
    env.update({"HOME": home, "INIX_CI_REGISTRY": P, "INIX_CI_REGISTRY_READ": R, "INIX_REGISTRY_CHOICE": ch, "CI_SCRATCH": tmp, "TMPDIR": tmp,
                "REGISTRY_USER": USER, "REGISTRY_PASSWORD": PASSWORD})

    def login():
        return subprocess.Popen([os.path.join(b, "oras"), "login", "--plain-http", "-u", USER, "--password-stdin", P], env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    p = login(); err = p.communicate(PASSWORD.encode(), timeout=60)[1]
    if p.returncode:
        print(f"FAIL setup: primary login rc {p.returncode} {err.decode()[-300:]}"); return 1
    bad = []
    for n in range(ROUNDS):
        with open(ch, "w") as f:   # 872's choice: the replica, fresh (no probe; the race is the logins)
            f.write(f"{R} 900000000 1 {int(time.time())}\n")
        prim.manifests = repl.manifests = 0
        outs = [os.path.join(tmp, f"o{n}-{i}") for i in range(PAR)]
        ps = [subprocess.Popen([os.path.join(b, "oras"), "pull", "--plain-http", f"{P}/{REPO}:{TAG}", "-o", o], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for o in outs]
        ls = [login() for _ in range(PAR)]
        for l in ls:
            l.stdin.write(PASSWORD.encode()); l.stdin.close()
        errs = [x.communicate(timeout=120)[1].decode() for x in ps]
        for l in ls:
            l.wait(timeout=120)
        got = [os.path.exists(os.path.join(o, "f874")) and open(os.path.join(o, "f874"), "rb").read() == LAYER for o in outs]
        fell = [e for e in errs if "could not serve" in e]
        ok = all(got) and not fell and repl.manifests == PAR and prim.manifests == 0 and all(x.returncode == 0 for x in ps)
        if not ok:
            why = next((l for e in fell for l in e.splitlines() if "credential" in l.lower() or "unauthor" in l.lower()), fell[0].splitlines()[0] if fell else "")
            bad.append(f"round {n}: {sum(got)} of {PAR} pulled, {len(fell)} fell back to the primary, replica manifests {repl.manifests}, "
                       f"primary manifests {prim.manifests}: {why[:160]}")
    cfg = open(os.path.join(home, ".docker", "config.json")).read() if os.path.exists(os.path.join(home, ".docker", "config.json")) else ""
    try:
        auths = json.loads(cfg).get("auths", {})
    except ValueError:
        auths = {}
    if P not in auths:
        bad.append(f"the shared config lost the primary's credential: {sorted(auths)}")
    if R in auths:
        bad.append("the replica's credential is in the shared config (the shim must keep it in a file of its own)")
    left = [x for x in os.listdir(tmp) if x.startswith("oras-replica-auth")]
    if left:
        bad.append(f"auth files left behind: {left}")
    prim.shutdown(); repl.shutdown(); shutil.rmtree(tmp)
    for x in bad[:12]:
        print("FAIL " + x)
    print(f"selftest_oras_login: {ROUNDS} rounds of {PAR} shim pulls beside {PAR} primary logins: " + (f"FAIL ({len(bad)})" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
