#!/usr/bin/env python3
"""10.INIX-830: name what each thread of a stalled app waits in, from the `dxrun: dump tid ...` lines that SIGPWR makes dxrun print (trap.c dump_entry).

  python3 -I wkhost-dumpsym.py DXLOG [CACHE]     # CACHE = .../dyld_sim_shared_cache_arm64 (scripts/darwinuser/simsym.py names the addresses)
  python3 -I wkhost-dumpsym.py --selftest

Prints, for the last dump of each thread: the call it is in (a negative number is a Mach trap, a positive one a BSD call), pc, lr and the first frames
with their symbol. The frame-pointer chain starts at the caller of the call, so the first frame names the function that waits."""
import os, re, sys

CALLS = {-31: "mach_msg_trap", -32: "mach_msg_overwrite_trap", -47: "mach_msg2_trap", 515: "ulock_wait", 544: "ulock_wait2", 305: "psynch_cvwait", 301: "psynch_mutexwait",
         363: "kevent", 369: "kevent64", 374: "kevent_qos", 375: "kevent_id", 361: "workq_kernreturn", 368: "workq_kernreturn", 334: "semwait_signal"}
LINE = re.compile(r"dxrun: dump tid (\d+) port 0x([0-9a-f]+) call (-?\d+) pc 0x([0-9a-f]+) lr 0x([0-9a-f]+) .*?(?: bt:((?: 0x[0-9a-f]+)*))?\s*$")


def parse(lines):
    """the last dump line of each (order of first appearance, tid): {tid: (call, pc, lr, [frames], full line)}"""
    out = {}
    for ln in lines:
        m = LINE.search(ln)
        if m: out[int(m[1])] = (int(m[3]), int(m[4], 16), int(m[5], 16), [int(x, 16) for x in (m[6] or "").split()], ln.strip())
    return out


def owners(lines):
    """{tid: "pid N prog PATH"} from the watcher's lines `wkhost: SIGPWR to pid N prog PATH tids a b c` (a later line of a pid wins)"""
    o = {}
    for ln in lines:
        m = re.search(r"SIGPWR to pid (\d+) prog (.*?) tids ((?:\d+ ?)*)\s*$", ln)
        if m:
            for t in m[3].split(): o[int(t)] = "pid %s %s" % (m[1], m[2])
    return o


def _rank(owner):
    """Order WkHostProbe and WebKit helpers first, lsd second, other daemons last so head -n 300 keeps the app."""
    if any(k in owner for k in ("WkHostProbe", "WebKit", "WebContent", "Networking", "GPU")): return 0
    if "/lsd" in owner or owner.endswith(" lsd"): return 1
    return 2


def report(lines, name, own=None):
    th = parse(lines); res = []; own = own or {}
    for tid, (call, pc, lr, bt, full) in sorted(th.items(), key=lambda kv: (_rank(own.get(kv[0], "?")), kv[0])):
        res.append("tid %d (%s) call %d %s pc 0x%x lr 0x%x" % (tid, own.get(tid, "?"), call, CALLS.get(call, "?"), pc, lr))
        if pc: res.append("    pc  " + name(pc))
        res.append("    lr  " + name(lr))
        for a in bt[:10]: res.append("    bt  0x%x %s" % (a, name(a)))
    return res


def selftest():
    sample = ["noise", "dxrun: dump tid 11 port 0x103 call -31 pc 0x0 lr 0x1000 x19 0x1 x20 0x2 x21 0x3 x22 0x4 bt: 0x2000 0x3000",
              "dxrun: dump tid 12 port 0x207 call 515 pc 0x0 lr 0x1100 x19 0x1 x20 0x2 x21 0x3 x22 0x4 ulock 0xdead value 0x5 bt: 0x2100",
              "dxrun: dump tid 11 port 0x103 call -47 pc 0x0 lr 0x1010 x19 0x1 x20 0x2 x21 0x3 x22 0x4 bt: 0x2000 0x3000 0x4000",
              "dxrun: dump tid 13 port 0x0 call 0 pc 0x1d7865588 lr 0x5 x19 0x1 x20 0x2 x21 0x3 x22 0x4 bt:"]
    th = parse(sample)
    assert sorted(th) == [11, 12, 13], th
    assert th[11][0] == -47 and th[11][3] == [0x2000, 0x3000, 0x4000], th[11]  # the later dump of a thread wins
    assert th[12][0] == 515 and th[12][3] == [0x2100], th[12]
    assert th[13][1] == 0x1d7865588 and th[13][3] == [], th[13]
    own = owners(["wkhost: SIGPWR to pid 5 prog /usr/libexec/lsd tids 11 12 ", "wkhost: SIGPWR to pid 9 prog /app/WkHostProbe.app/WkHostProbe tids 13 ", "noise"])
    assert own == {11: "pid 5 /usr/libexec/lsd", 12: "pid 5 /usr/libexec/lsd", 13: "pid 9 /app/WkHostProbe.app/WkHostProbe"}, own
    r = report(sample, lambda a: "sym_%x" % a, own)
    assert r[0].startswith("tid 13 (pid 9 /app/WkHostProbe.app/WkHostProbe)"), r
    assert any(x == "tid 11 (pid 5 /usr/libexec/lsd) call -47 mach_msg2_trap pc 0x0 lr 0x1010" for x in r) and "    bt  0x4000 sym_4000" in r, r
    assert any(x.startswith("tid 12 (pid 5 /usr/libexec/lsd) call 515 ulock_wait") for x in r) and "    pc  sym_1d7865588" in r, r
    print("wkhost-dumpsym selftest: ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]: selftest(); sys.exit(0)
    if len(sys.argv) < 2: sys.exit(__doc__)
    lines = open(sys.argv[1], errors="replace").read().splitlines()
    nm = lambda a: "?"
    if len(sys.argv) > 2:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "darwinuser"))
        import simsym; nm = simsym.Cache(sys.argv[2]).name
    print("\n".join(report(lines, nm, owners(lines))) or "no dump lines")
