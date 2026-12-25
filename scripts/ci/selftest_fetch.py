#!/usr/bin/env python3
"""13.INIX-638 self-test: the curl of the input recipes (fetch() and get() in scripts/ci/common.sh) retries transient errors, with a bound.

Offline, stdlib only. A local server answers a connection reset, then a 503, then the file: get() must succeed with the right bytes after three
requests. A server that always answers 503 must make get() fail after exactly six requests (one try and five retries). Every curl in common.sh
and scripts/ci/*-inputs.sh must be the one inside fetch(), so no recipe downloads without the retry bound.
"""
import glob, hashlib, os, re, socket, socketserver, struct, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
BODY = b"inix-638 payload\n" * 64


def serve(plan):
    """A TCP server on 127.0.0.1 whose n-th request gets plan[n] (the last entry repeats): 'reset', a status code, or 200 with BODY."""
    seen = []

    class H(socketserver.BaseRequestHandler):
        def handle(self):
            buf = b""
            while b"\r\n\r\n" not in buf:
                c = self.request.recv(4096)
                if not c:
                    return
                buf += c
            seen.append(buf.split(b"\r\n", 1)[0])
            what = plan[min(len(seen) - 1, len(plan) - 1)]
            if what == "reset":  # SO_LINGER 0: close() sends a RST, as a dropped connection does
                self.request.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                self.request.close()
                return
            body = BODY if what == 200 else b"busy\n"
            self.request.sendall(b"HTTP/1.1 %d X\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (what, len(body)) + body)

    class S(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    s = S(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, seen


def get(url, sha, out):
    env = dict(os.environ, INIX_FETCH_RETRY_DELAY="1", INIX_FETCH_MAX_TIME="20", COMMON=os.path.join(HERE, "common.sh"), URL=url, SHA=sha, OUT=out)
    return subprocess.run(["sh", "-c", 'set -eu; . "$COMMON"; get "$URL" "$SHA" "$OUT"'], env=env, capture_output=True, text=True, timeout=120)


def main():
    t = tempfile.mkdtemp(prefix="inix-fetch-st-", dir=os.environ.get("INIX_TEST_TMPDIR"))
    sha = hashlib.sha256(BODY).hexdigest()

    # 1. two transient failures (a reset, then a 5xx), then the file
    s, seen = serve(["reset", 503, 200])
    out = os.path.join(t, "ok.bin")
    p = get(f"http://127.0.0.1:{s.server_address[1]}/blob", sha, out)
    s.shutdown()
    assert p.returncode == 0, ("get failed after two transient errors", p.returncode, p.stderr)
    assert open(out, "rb").read() == BODY and not os.path.exists(out + ".part"), "wrong bytes or a stale .part file"
    assert len(seen) == 3, ("expected 3 requests (reset, 503, 200)", seen)

    # 2. the bound: a server that never recovers ends the call after one try and five retries
    s, seen = serve([503])
    t0 = time.time()
    p = get(f"http://127.0.0.1:{s.server_address[1]}/blob", sha, os.path.join(t, "never.bin"))
    s.shutdown()
    assert p.returncode != 0, "get succeeded against a server that only answers 503"
    assert len(seen) == 6, ("expected exactly 6 requests", len(seen))
    assert time.time() - t0 < 60, "the retries took longer than their bound"

    # 3. no curl outside fetch() in the recipes
    for f in [os.path.join(HERE, "common.sh")] + sorted(glob.glob(os.path.join(HERE, "*-inputs.sh"))):
        for n, line in enumerate(open(f), 1):
            code = line.split("#", 1)[0] if not line.lstrip().startswith("curl") else line
            if re.search(r"\bcurl\b", code):
                assert f.endswith("common.sh") and "--retry 5 --retry-all-errors" in code and "--max-time" in code, f"{os.path.basename(f)}:{n}: curl outside fetch()"
    print("fetch self-test ok: reset and 503 retried, 6 tries at most, every recipe curl bounded")


if __name__ == "__main__":
    main()
