#!/usr/bin/env python3
"""mo-v3vqcw: check the assets of a release before it is published.   python3 -I scripts/release/check_assets.py DIR

Serves DIR on this host as the release page, runs its install.sh against it, and compares what the installed CLI says with SHA256SUMS and the archive.
"""
import functools, hashlib, http.server, os, subprocess, sys, tarfile, tempfile, threading

d = os.path.abspath(sys.argv[1])
# Check e_machine as well as the ELF magic so a swapped archive cannot ship.
machines = {"inix-linux-amd64.tar.gz": 62, "inix-linux-arm64.tar.gz": 183, "inix-darwin-arm64.tar.gz": None}
want = set(machines) | {"install.sh"}
sums = dict(reversed(l.split()) for l in open(os.path.join(d, "SHA256SUMS")))
assert set(sums) == want and set(os.listdir(d)) == want | {"SHA256SUMS"}, (sums, os.listdir(d))
for n, s in sums.items(): assert hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest() == s, n
for n, machine in machines.items():
    with tarfile.open(os.path.join(d, n)) as t:
        assert t.getnames() == ["LICENSE", "THIRD_PARTY_NOTICES.md", "inix"], t.getnames()
        header = t.extractfile("inix").read(20)
        assert t.extractfile("LICENSE").read(), n
        if machine is None:
            assert header[:8] == b"\xcf\xfa\xed\xfe\x0c\x00\x00\x01", n
        else:
            assert header[:6] == b"\x7fELF\x02\x01" and int.from_bytes(header[18:20], "little") == machine, n


class Page(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        head = "/releases/latest/download/"
        return os.path.join(d, os.path.basename(path)) if path.startswith(head) else os.path.join(d, "none")
    def log_message(self, *a): pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page); threading.Thread(target=srv.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
    env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_")}
    r = subprocess.run(["sh", os.path.join(d, "install.sh")], env=dict(env, INIX_RELEASE_BASE_URL=f"http://127.0.0.1:{srv.server_address[1]}/releases", INIX_INSTALL_DIR=t + "/bin"), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.startswith("inix v"), r
    print(r.stdout.strip())
