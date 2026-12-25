#!/usr/bin/env python3
"""10.INIX-738 / 14.INIX-808 (render plan R2): compare the Mac's rbs738.sh record with the Linux lane's (rbs738_linux.sh).

  python3 -I scripts/darwinuser/rbs738_eq.py MAC.txt LINUX.txt

The gate of 14.INIX-808: runningboardd stays up (no crash, no service exit) with launchd's attrs answer (0x2c8) sent, it launches the app
(RBLaunch: execute ok, handle app<bundle id>), and RunningBoard's view of the app's own process is the Mac's: identity, bundle identifier,
pid, and the job's properties as LASSProperties4RB reads them. The attrs reply launchd sends (wire: 0x2c8) has the Mac's keys and types.
Paths, pids, addresses and the label's 4-hex instance tag are normalised. launchd's refusals to the
unentitled app are compared too (14.INIX-826: copyJobsManagedBy and 0x3f0, error 144). KNOWN, not compared (reasons printed): the app's
task state and endowments (14.INIX-809: SpringBoard's FrontBoard assertions), and 0x2ce (an app's own job: error 113 on both, 10.INIX-694). Exits 1 on any DIFF.
"""
import re
import sys


def lines(path):
    t = open(path, errors="replace").read()
    i, j = t.find("===== RBS738 BEGIN ====="), t.find("===== RBS738 END =====")
    return t[i:j].splitlines() if i >= 0 else []


def facts(ls):
    f = {}
    for l in ls:
        m = re.match(r"^(rbs|osl|wire|rblaunch): (.*)$", l)
        if not m:
            continue
        k, v = m.groups()
        # key: the words before the value
        if k == "osl" and v.startswith("prop "):
            n, _, val = v[5:].partition(" ")
            f["prop " + n] = val
        elif k == "wire":
            m2 = re.match(r"^(0x[0-9a-f]+) rc (-?\d+) reply (.*)$", v)
            if m2:
                f["wire " + m2.group(1)] = (m2.group(2), m2.group(3))
        elif k == "osl" and v.startswith("managed error "):
            f["osl managed error"] = v[len("managed error "):]
        else:
            n = v.split(" ", 1)
            f["%s %s" % (k, n[0])] = n[1] if len(n) > 1 else ""
    return f


def norm(s):
    s = re.sub(r"0x[0-9a-f]{6,}", "ADDR", s)
    s = re.sub(r"\[[0-9a-f]{4}\]\[rb-legacy\]", "[TAG][rb-legacy]", s)
    s = re.sub(r":\d+\]", ":PID]", s)
    s = re.sub(r"[^ \"']*RBSProbe\.app/RBSProbe", "APP/RBSProbe", s)
    return s


def xpc_keys(desc):
    """the keys and types of the attrs dictionary in an xpc description: [(key, type)]"""
    i = desc.find('"attrs" =>')
    body = desc[i:] if i >= 0 else desc
    return sorted(set(re.findall(r'"([A-Za-z-]+)" => <(\w+)', body)) - {("attrs", "dictionary")})


def main(mac, lin):
    A, B = facts(lines(mac)), facts(lines(lin))
    diff = eq = known = 0

    def out(kind, name, msg=""):
        nonlocal diff, eq, known
        print("%-5s %s%s" % (kind, name, (": " + msg) if msg else ""))
        if kind == "DIFF": diff += 1
        elif kind == "EQ": eq += 1
        else: known += 1

    ll = lines(lin)
    crashes = next((l for l in ll if l.startswith("crashes ")), "crashes ?")
    exits = [l for l in ll if l.startswith("lshost: service pid ")]
    out("EQ" if crashes == "crashes 0" and not exits else "DIFF", "runningboardd stays up", "%s, %d service exits" % (crashes, len(exits)))
    attrs = [l for l in ll if "job routine 0x400002c8 answered" in l]
    out("EQ" if attrs else "DIFF", "launchd attrs answer sent (0x2c8)", "%d" % len(attrs))
    ex = B.get("rblaunch execute", "")
    out("EQ" if ex.startswith("ok handle [app<uk.co.dynacom.inix.rbsprobe") and "error none" in ex else "DIFF", "RBLaunchRequest", ex[:160])
    for k in ["rbs currentProcess", "rbs handleForIdentifier", "rbs identity", "rbs bundle", "rbs pid", "osl classes", "osl properties"]:
        a, b = norm(A.get(k, "(missing)")), norm(B.get(k, "(missing)"))
        out("EQ" if a == b else "DIFF", k, "" if a == b else "%r vs %r" % (a, b))
    for k in sorted(x for x in A if x.startswith("prop ")):
        a, b = norm(A[k]), norm(B.get(k, "(missing)"))
        out("EQ" if a == b else "DIFF", k, "" if a == b else "%r vs %r" % (a[:200], b[:200]))
    wa, wb = A.get("wire 0x2c8"), B.get("wire 0x2c8")
    if wa and wb:
        ka, kb = xpc_keys(wa[1]), xpc_keys(wb[1])
        out("EQ" if ka == kb and wa[0] == wb[0] else "DIFF", "wire 0x2c8 attrs keys and types", "" if ka == kb else "%r vs %r" % (ka, kb))
    else:
        out("DIFF", "wire 0x2c8", "no record")
    out("KNOWN", "rbs taskState", "Mac %s, Linux %s: FrontBoard's assertions (14.INIX-809)" % (A.get("rbs taskState"), B.get("rbs taskState")))
    # 14.INIX-826 fails closed: runningboardd (com.apple.private.xpc.launchd.job-manager) is never refused, and every caller's
    # entitlements are read
    rb = next((l.rsplit(" ", 1)[1] for l in ll if re.match(r"^lshost: spawned .*/runningboardd pid \d+$", l)), None)
    ent = [l for l in ll if rb and re.match(r"^lshost: routine 0x400003(ec|f0) from pid %s: entitled" % rb, l)]
    ref = [l for l in ll if rb and re.match(r"^lshost: routine 0x[0-9a-f]+ refused to pid %s:" % rb, l)]
    out("EQ" if rb and ent and not ref else "DIFF", "runningboardd's 0x3ec/0x3f0 entitled", "pid %s: %d entitled, %d refused" % (rb, len(ent), len(ref)))
    unread = [l for l in ll if l.startswith("lshost: entitlements of ")]
    out("EQ" if not unread else "DIFF", "entitlements read for every caller", "%d failures%s" % (len(unread), (": " + unread[0][:160]) if unread else ""))
    # 14.INIX-826: launchd's refusals to an unentitled caller, as on the Mac (error 144)
    def code(v):
        m = re.search(r"Code=(\d+)|\"error\" => <int64: [^>]*>: (\d+)", str(v))
        return (m.group(1) or m.group(2)) if m else None
    a, b = code(A.get("osl managed error")), code(B.get("osl managed error"))
    out("EQ" if a and a == b else "DIFF", "copyJobsManagedBy refused", "Mac %s, Linux %s" % (a, b))
    wa, wb = A.get("wire 0x3f0") or ("?", ""), B.get("wire 0x3f0") or ("?", "")
    a, b = (wa[0], code(wa[1])), (wb[0], code(wb[1]))
    out("EQ" if a == b and a[1] else "DIFF", "wire 0x3f0 refused", "Mac rc %s error %s, Linux rc %s error %s" % (a + b))
    # 10.INIX-694: lshost answers 0x2ce {self, type 6} from its job state: an app job (not an XPC service) gets error 113, as the Mac's
    wa, wb = A.get("wire 0x2ce") or ("?", ""), B.get("wire 0x2ce") or ("?", "")
    a, b = (wa[0], code(wa[1])), (wb[0], code(wb[1]))
    out("EQ" if a == b and a[1] else "DIFF", "wire 0x2ce own job", "Mac rc %s error %s, Linux rc %s error %s" % (a + b))
    print("rbs738: %d EQ, %d KNOWN, %d DIFF" % (eq, known, diff))
    return 1 if diff else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
