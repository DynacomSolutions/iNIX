#!/usr/bin/env python3
"""10.INIX-590: reproduce Apple's frozen signing verdicts on Linux, with the network off. Python 3.9.

  reproduce.py [--rcodesign BIN] [--verdicts DIR] [--no-network-check]
  reproduce.py --self-test

For every input of docs/research/signing-corpus/inputs.json (rebuilt by inputs.py; its tree hash must match) the Linux verdict is scripts/signing/adhoc.py `verify` (a stand-in for
`codesign --verify --deep --strict`, which needs the identity of the signature to be ad hoc or not), and compared with the verdict Apple gave on each Xcode (verdicts/xcode-26.json,
xcode-27.json: `verify.exit`; 0 means valid). Differences are failures unless the corpus lists them in expected_differences.json with a reason. altool and spctl verdicts are checked
for consistency: a 'client' altool verdict (decided from the IPA alone) must agree with the Linux rule; a 'server' verdict is only checked to be recorded. A run without any Apple verdict
file only checks the inputs. The process refuses to start with network access when --no-network-check is not given: it opens a socket to 192.0.2.1 and fails if that connects.
"""
import argparse, json, os, re, shutil, socket, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "scripts", "signing"))
import inputs, adhoc

CORPUS = os.path.join(REPO, "docs", "research", "signing-corpus")


def offline():
    """True when a TCP connection to a documentation address (RFC 5737) cannot be made: no route, or blocked."""
    s = socket.socket(); s.settimeout(2)
    try: s.connect(("192.0.2.1", 80)); return False
    except OSError: return True
    finally: s.close()


# Linux reject reason -> the class of Apple's message (CLASSES below)
LINUX_CLASS = ((r"no (Contents/)?_CodeSignature/CodeResources|Resources slot differs", "resources"), (r"Info slot differs", "info"), (r"executable pages differ", "signature"),
               (r"sealed (file|nested)|files not sealed|legacy files|sealed nested code", "sealed"), (r"not trusted", "untrusted"))
APPLE_CLASS = ((r"CSSMERR_TP_NOT_TRUSTED", "untrusted"), (r"invalid resource directory|code has no resources", "resources"), (r"invalid Info\.plist", "info"),
               (r"invalid signature \(code or signature", "signature"), (r"sealed resource is missing or invalid|file (added|modified|missing)", "sealed"), (r"internal error", "internal"))


def classify(text, table):
    for rx, c in table:
        if re.search(rx, text): return c
    return "other"


def chained_to_apple(exe, rcodesign):
    """True when the first slice's CMS chains to an Apple root (rcodesign print-signature-info)."""
    r = subprocess.run([rcodesign, "print-signature-info", exe], capture_output=True, text=True)
    return "chains_to_apple_root_ca: true" in r.stdout


def stapled(app):
    root = os.path.join(app, "Contents") if os.path.isdir(os.path.join(app, "Contents")) else app
    return os.path.isfile(os.path.join(root, "CodeResources"))


def linux_verdict(app, rcodesign):
    """{verify, spctl, class, reason}: what `codesign --verify --deep --strict` and `spctl --assess --type execute` would answer. An ad hoc seal is checked as ad hoc, any other as 'a signature';
    a valid identity signature is trusted only when it chains to an Apple root. spctl accepts only a trusted, stapled Developer ID app; an ad hoc or untrusted seal is rejected (exit 3), a broken one is 1."""
    reasons = []
    try: _, exe0 = inputs.layout(app)
    except (SystemExit, OSError, KeyError): exe0 = None
    if exe0 and os.path.isfile(exe0):   # Apple checks the trust of the chain before the seal: an identity that does not chain to an Apple root is 'not trusted' whatever else is wrong
        info = subprocess.run([rcodesign, "print-signature-info", exe0], capture_output=True, text=True).stdout
        if "chains_to_apple_root_ca:" in info and "chains_to_apple_root_ca: true" not in info: return {"verify": 1, "spctl": 1, "class": "untrusted", "reason": "the signature does not chain to an Apple root (not trusted)"}
    for want_adhoc in (True, False):
        try: adhoc.verify(app, None, rcodesign, want_adhoc)
        except adhoc.Reject as e: reasons.append(str(e)); continue
        if want_adhoc: return {"verify": 0, "spctl": 3, "class": None, "reason": "valid, ad hoc"}
        _, exe = inputs.layout(app)
        if not chained_to_apple(exe, rcodesign): return {"verify": 1, "spctl": 1, "class": "untrusted", "reason": "the signature does not chain to an Apple root (not trusted)"}
        return {"verify": 0, "spctl": 0 if stapled(app) else 3, "class": None, "reason": "valid, trusted identity" + (", stapled" if stapled(app) else "")}
    why = next((r for r in reasons if "an identity signature was expected" not in r and "not ad hoc" not in r), reasons[0])
    return {"verify": 1, "spctl": 1, "class": classify(why, LINUX_CLASS), "reason": why}


def compare(frozen, built, rcodesign, expected):
    """[(id, xcode, tool, linux, apple, status, note)]: tools verify (exit), class (message class of a failing verify) and spctl (exit). status same / expected / DIFF."""
    out = []; cache = {}
    for xc, doc in frozen.items():
        for i, v in doc["verdicts"].items():
            if i not in built: out.append((i, xc, "input", None, None, "DIFF", "input not rebuilt")); continue
            lv = cache.setdefault(i, linux_verdict(built[i][0], rcodesign))
            ap = {"verify": v["verify"]["exit"], "spctl": v["spctl"]["exit"], "class": None if v["verify"]["exit"] == 0 else classify(" ".join(v["verify"]["lines"]), APPLE_CLASS)}
            for tool in ("verify", "class", "spctl"):
                if lv[tool] == ap[tool]: out.append((i, xc, tool, lv[tool], ap[tool], "same", "")); continue
                e = expected.get(i + ":" + tool)
                out.append((i, xc, tool, lv[tool], ap[tool], "expected" if e else "DIFF", e["reason"] if e else lv["reason"]))
    return out


def altool_check(altool, expected_rules):
    bad = []
    for v in altool["verdicts"]:
        if v["decided_by"].startswith("client") and v["verdict"] != "REFUSED": bad.append(v["id"])
        if not v["reason"] or not v["source"]: bad.append(v["id"] + " (no reason or source)")
    return bad


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN")); ap.add_argument("--no-network-check", action="store_true"); ap.add_argument("--self-test", action="store_true"); a = ap.parse_args()
    if a.self_test: return self_test()
    if not a.no_network_check:
        if offline(): print("network: off")
        elif os.environ.get("INIX_CORPUS_NETNS") != "1" and shutil.which("unshare") and subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0:
            os.environ["INIX_CORPUS_NETNS"] = "1"; os.execvp("unshare", ["unshare", "-rn", sys.executable, "-I"] + sys.argv)   # an empty network namespace: no interface, no route
        else:
            def refuse(*_a, **_k): raise OSError("network access is refused by the signing-corpus cell")
            socket.socket.connect = refuse; socket.socket.connect_ex = refuse; socket.getaddrinfo = refuse; socket.create_connection = refuse   # no user namespaces in this pod: refuse in-process
            print("network: no namespace available, sockets refused in-process (rcodesign print-signature-info and python make no connections)")
            assert offline(), "the socket guard must stop a connection"
    if not (a.rcodesign and os.access(a.rcodesign, os.X_OK)): sys.exit("INIX_RCODESIGN must name rcodesign")
    frozen_in = json.load(open(os.path.join(CORPUS, "inputs.json")))["inputs"]; tmp = tempfile.mkdtemp(prefix="inix590-")
    try:
        built = inputs.build(tmp); bad = [k for k in frozen_in if k not in built or built[k][1] != frozen_in[k]["tree_sha256"]] + [k for k in built if k not in frozen_in]
        if bad: sys.exit("input trees differ from the frozen ones: %s" % bad[:10])
        print("inputs: %d rebuilt, all tree hashes equal the frozen ones" % len(built))
        frozen = {}
        for xc in ("26", "27"):
            p = os.path.join(CORPUS, "verdicts", "xcode-%s.json" % xc)
            if os.path.isfile(p): frozen[xc] = json.load(open(p))
        expected = json.load(open(os.path.join(CORPUS, "expected_differences.json"))) if os.path.isfile(os.path.join(CORPUS, "expected_differences.json")) else {}
        rows = compare(frozen, built, a.rcodesign, expected) if frozen else []
        for r in rows:
            if r[5] != "same": print("%-8s Xcode %s %-56s %-6s linux=%s apple=%s %s" % (r[5], r[1], r[0], r[2], r[3], r[4], r[6]))
        missing = sorted(set(built) - set(frozen[next(iter(frozen))]["verdicts"])) if frozen else sorted(built)
        if missing: print("no Apple verdict yet for %d input(s): %s" % (len(missing), missing[:6]))
        n = {k: sum(1 for r in rows if r[5] == k) for k in ("same", "expected", "DIFF")}; print("codesign/spctl verdicts:", n, "over", len(frozen), "Xcode(s)")
        ab = altool_check(json.load(open(os.path.join(CORPUS, "altool.json"))), expected); print("altool verdicts recorded:", len(json.load(open(os.path.join(CORPUS, "altool.json")))["verdicts"]), "problems:", ab)
        return 1 if n["DIFF"] or ab or missing or not frozen else 0
    finally: shutil.rmtree(tmp, ignore_errors=True)


def self_test():
    assert compare({"27": {"verdicts": {"x": {"verify": {"exit": 0}, "spctl": {"exit": 3}}}}}, {}, None, {})[0][5] == "DIFF"
    assert classify("file modified: /p/x a sealed resource is missing or invalid", APPLE_CLASS) == "sealed" and classify("sealed file changed: Assets.car", LINUX_CLASS) == "sealed"
    assert classify("x: invalid resource directory (directory or signature have been modified)", APPLE_CLASS) == "resources" == classify("no _CodeSignature/CodeResources", LINUX_CLASS)
    assert altool_check({"verdicts": [{"id": "a", "decided_by": "client", "verdict": "VALID", "reason": "r", "source": "s"}]}, {}) == ["a"]
    assert altool_check({"verdicts": [{"id": "b", "decided_by": "server", "verdict": "VALID", "reason": "r", "source": "s"}]}, {}) == []
    print("signing-corpus reproduce self-test ok")


if __name__ == "__main__": sys.exit(main())
