#!/usr/bin/env python3
"""Local RFC 3161 time-stamp authority for the reproducibility proof (2.INIX-112), backed by `openssl ts` and a throwaway key.

  tsa.py WORKDIR PORT        serve http://127.0.0.1:PORT/ until killed (made for a network namespace that has only loopback)
  tsa.py --self-test         start it, send one query, check the reply is a granted response

Every reply carries the server time and, when the client sent a nonce, that nonce, so two builds never share a token. This is the honest
model of Apple's timestamp server: it cannot be made reproducible, only isolated or left out (--timestamp-url none).
"""
import http.server, os, subprocess, sys, tempfile, threading, urllib.request

def setup(w):
    os.makedirs(w, exist_ok=True); p = lambda n: os.path.join(w, n)
    run = lambda *a, **k: subprocess.run(a, check=True, capture_output=True, **k)
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", p("ca.key"), "-out", p("ca.pem"), "-subj", "/O=Throwaway Test/CN=Throwaway TSA Root", "-days", "30")
    run("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", p("tsa.key"), "-out", p("tsa.csr"), "-subj", "/O=Throwaway Test/CN=Throwaway TSA")
    open(p("ext"), "w").write("basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,timeStamping\n")
    run("openssl", "x509", "-req", "-in", p("tsa.csr"), "-CA", p("ca.pem"), "-CAkey", p("ca.key"), "-CAcreateserial", "-days", "30", "-extfile", p("ext"), "-out", p("tsa.pem"))
    open(p("serial"), "w").write("01\n")
    open(p("tsa.cnf"), "w").write(f"[tsa]\ndefault_tsa=t\n[t]\nserial={p('serial')}\nsigner_cert={p('tsa.pem')}\ncerts={p('ca.pem')}\nsigner_key={p('tsa.key')}\n"
                                  "signer_digest=sha256\ndefault_policy=1.2.3.4.1\nother_policies=1.2.3.4.1\ndigests=sha256,sha384,sha512\naccuracy=secs:1\nordering=yes\ntsa_name=yes\ness_cert_id_alg=sha256\n")

def serve(w, port):
    p = lambda n: os.path.join(w, n); lock = threading.Lock()
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            q = self.rfile.read(int(self.headers["Content-Length"]))
            with lock:   # openssl ts keeps a serial file
                r = subprocess.run(["openssl", "ts", "-reply", "-config", p("tsa.cnf"), "-section", "t", "-queryfile", "/dev/stdin", "-out", p("reply.tsr")], input=q, capture_output=True)
                if r.returncode: self.send_error(500, r.stderr.decode()[:200]); return
                body = open(p("reply.tsr"), "rb").read()
            self.send_response(200); self.send_header("Content-Type", "application/timestamp-reply"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H); return s

if __name__ == "__main__":
    if sys.argv[1] == "--self-test":
        w = tempfile.mkdtemp(prefix="inix112-tsa-"); setup(w); s = serve(w, 0); threading.Thread(target=s.serve_forever, daemon=True).start()
        q = subprocess.run(["openssl", "ts", "-query", "-data", "/dev/null", "-sha256", "-cert"], capture_output=True, check=True).stdout
        r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{s.server_address[1]}/", q, {"Content-Type": "application/timestamp-query"})).read()
        t = subprocess.run(["openssl", "ts", "-reply", "-in", "/dev/stdin", "-text"], input=r, capture_output=True).stdout.decode()
        assert "Status: Granted" in t, t; print("0 failures")
    else:
        setup(sys.argv[1]); serve(sys.argv[1], int(sys.argv[2])).serve_forever()
