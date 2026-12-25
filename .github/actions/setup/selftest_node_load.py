#!/usr/bin/env python3
"""10.INIX-910: node-load.sh and the timing job's verdict (python3 -I selftest_node_load.py; about 5 s, exits 1 on a failure).

A fake /proc (stat and pressure files) is read twice; the wait command between the reads swaps in the second snapshot. Cases:
  free       CPU 10% busy, no IO stall: "idle"
  cpu-busy   CPU 98% busy (main run 45236258892: node at 100%): "busy", and the CPU share is named
  io-before  IO stalled 70% of the window before the cold run: busy (limit 50%); the same 70% after the run is idle (limit 80%: the job's own unpacking)
  io-after   IO stalled 90% after the run: busy
  no-psi     a node with no pressure files and a busy CPU: the CPU alone decides; with neither file: idle
  decide     inside the limits: pass on a busy node as on a free one; over the cold limit: free node fail, busy node not-measured; over the warm limit alike
  real       the real /proc: a well-formed line
10.INIX-935 (the cold time is the download, the bytes are the regression check):
  rx, rxwatch, net   the bytes of a fake /proc/net/dev (lo left out), the sampler's lines, the download seconds of a fake sampler file
  verdict    the PR #1041/#1044/#1057/#1060 shape (cold 300 to 520 s, the download taking all of it, a free-looking node): pass
             an extra download (cold bytes over the budget), a lost cache hit (warm bytes), an extra step with the network idle (cold 300 s, 60 s of download),
             a cold run over the limit on a busy node (not-measured), a missing counter (the old rule: the whole cold time)
"""
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SH = os.path.join(HERE, "node-load.sh")
fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (" " + detail if detail and not cond else ""))
    if not cond:
        fails.append(name)


def write_proc(root, busy, total, io_total, with_psi=True):
    # /proc/stat: user nice system idle iowait irq softirq steal; busy jiffies in user, the rest idle
    with open(os.path.join(root, "stat"), "w") as f:
        f.write("cpu  %d 0 0 %d 0 0 0 0 0 0\ncpu0 1 2 3 4 5 6 7 8 9 10\n" % (busy, total - busy))
    if with_psi:
        os.makedirs(os.path.join(root, "pressure"), exist_ok=True)
        with open(os.path.join(root, "pressure", "io"), "w") as f:
            f.write("some avg10=12.50 avg60=3.00 avg300=1.00 total=%d\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n" % io_total)
        with open(os.path.join(root, "pressure", "cpu"), "w") as f:
            f.write("some avg10=77.00 avg60=3.00 avg300=1.00 total=5\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n")


def sample(label, cpu_pct, io_pct, with_psi=True):
    """A sample over a 1 s window in which the node was cpu_pct busy and IO stalled io_pct of the time."""
    with tempfile.TemporaryDirectory() as d:
        a, b = os.path.join(d, "a"), os.path.join(d, "b")
        proc = os.path.join(d, "proc"); os.makedirs(a); os.makedirs(b); os.makedirs(proc)
        write_proc(a, 1000, 10000, 5_000_000, with_psi)
        write_proc(b, 1000 + cpu_pct * 10, 11000, 5_000_000 + io_pct * 10000, with_psi)
        # the wait command copies the second snapshot over the first: the script then reads the later counters
        wait = "cp -r %s/. %s/" % (b, proc)
        subprocess.run(["cp", "-r", a + "/.", proc + "/"], check=True)
        env = dict(os.environ, INIX_LOAD_PROC=proc, INIX_LOAD_WINDOW="1", INIX_LOAD_WAIT_CMD=wait)
        return subprocess.run(["sh", SH, "sample", label], env=env, capture_output=True, text=True, check=True).stdout.strip()


def judge(lines):
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write("\n".join(lines) + "\n"); f.flush()
        return subprocess.run(["sh", SH, "judge", f.name], capture_output=True, text=True, check=True).stdout.strip()


def decide(cold, warm, lines):
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write("\n".join(lines) + "\n"); f.flush()
        return subprocess.run(["sh", SH, "decide", str(cold), str(warm), f.name], capture_output=True, text=True, check=True).stdout.strip()


free = [sample("before-cold", 10, 0), sample("after-cold", 12, 5), sample("after-warm", 8, 0)]
print("\n".join(free))
check("sample line format", all(re.fullmatch(r"node load [a-z-]+: cpu_busy=\d+% io_stall=\d+% io_avg10=12.50 cpu_avg10=77.00 window=1s", l) for l in free), repr(free))
check("sample reads the CPU share", "cpu_busy=10%" in free[0] and "io_stall=5%" in free[1], repr(free))
check("free: idle", judge(free) == "idle", judge(free))

cpu = [sample("before-cold", 98, 0), sample("after-cold", 12, 0)]
v = judge(cpu); check("cpu-busy: busy, named", v.startswith("busy") and "CPU 98% busy at before-cold" in v, v)
check("cpu just under the limit is idle", judge([sample("before-cold", 89, 0)]) == "idle")
check("cpu at the limit is busy", judge([sample("after-warm", 90, 0)]).startswith("busy"))

check("io-before 70%: busy", judge([sample("before-cold", 10, 70)]).startswith("busy"))
check("io-before 49%: idle", judge([sample("before-cold", 10, 49)]) == "idle")
check("io after 70%: idle (own unpacking)", judge([sample("after-cold", 10, 70)]) == "idle")
v = judge([sample("after-cold", 10, 90)]); check("io-after 90%: busy", v.startswith("busy") and "IO stalled 90%" in v, v)

nopsi = sample("before-cold", 97, 0, with_psi=False)
check("no-psi: shows na", "io_stall=na%" in nopsi and "io_avg10=na" in nopsi, nopsi)
check("no-psi: the CPU decides", judge([nopsi]).startswith("busy"))
check("no-psi, free CPU: idle", judge([sample("before-cold", 5, 0, with_psi=False)]) == "idle")
check("no data at all: idle (the limit applies)", judge(["node load before-cold: cpu_busy=na% io_stall=na% io_avg10=na cpu_avg10=na window=3s"]) == "idle")

busy, idle = cpu, free
check("decide: inside the limits on a busy node: pass", decide(120, 12, busy) == "pass")
check("decide: inside the limits on a free node: pass", decide(180, 30, idle) == "pass")
check("decide: cold 199 s on a free node: fail", decide(199, 12, idle) == "fail")
d = decide(199, 12, busy); check("decide: cold 199 s on a busy node: not-measured with the reason", d.startswith("not-measured ") and "CPU 98%" in d, d)
check("decide: warm 45 s on a free node: fail", decide(100, 45, idle) == "fail")
check("decide: warm 45 s on a busy node: not-measured", decide(100, 45, busy).startswith("not-measured"))


# ---- 10.INIX-935: bytes and download seconds -----------------------------------------------------------------------------------------------------------
MB = 1_000_000
EXPECTED = 12_691 * MB          # layer bytes of the PR runs (12003 MB blob-fetch + 688 MB oras)


def nd(root, eth0, lo=999):
    os.makedirs(os.path.join(root, "net"), exist_ok=True)
    with open(os.path.join(root, "net", "dev"), "w") as f:
        f.write("Inter-|   Receive                                                |  Transmit\n face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n")
        f.write("    lo: %d 1 0 0 0 0 0 0 %d 1 0 0 0 0 0 0\n  eth0: %d 5 0 0 0 0 0 0 77 1 0 0 0 0 0 0\n" % (lo, lo, eth0))


with tempfile.TemporaryDirectory() as d:
    nd(d, 123456789)
    env = dict(os.environ, INIX_LOAD_PROC=d)
    out = subprocess.run(["sh", SH, "rx"], env=env, capture_output=True, text=True, check=True).stdout.strip()
    check("rx: the receive bytes of eth0, lo left out", out == "123456789", out)
    os.remove(os.path.join(d, "net", "dev"))
    out = subprocess.run(["sh", SH, "rx"], env=env, capture_output=True, text=True, check=True).stdout.strip()
    check("rx: na when the node gives no net/dev", out == "na", out)
    nd(d, 5)
    f = os.path.join(d, "watch")
    p = subprocess.Popen(["sh", SH, "rxwatch", f], env=dict(env, INIX_RX_STEP="0.2"))
    import time
    deadline = time.time() + 20
    while time.time() < deadline and (not os.path.exists(f) or len(open(f).read().split("\n")) < 5):
        time.sleep(0.1)
    p.kill(); p.wait()
    lines = open(f).read().split("\n")[:-1]
    check("rxwatch: a line every step, 'EPOCH RX'", len(lines) >= 3 and all(re.fullmatch(r"\d+\.\d+ 5( \S+){5}", l) for l in lines), repr(lines))


def sampler(rows):
    """rows: (epoch, rx_bytes) lines of an rxwatch file."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write("\n".join("%.1f %d" % r for r in rows) + "\n")
        return f.name


def netline(rows, start, end):
    f = sampler(rows)
    try:
        return subprocess.run(["sh", SH, "net", f, str(start), str(end)], capture_output=True, text=True, check=True).stdout.strip()
    finally:
        os.remove(f)


# 100 s at 50 MB/s (5000 MB), then 40 s idle: the download took 100 s
rows = [(1000 + i, i * 50 * MB) for i in range(0, 101)] + [(1100 + i, 5000 * MB) for i in range(1, 41)]
n = netline(rows, 1000, 1140)
check("net: 100 s of download in a 140 s window", n == "bytes=5000000000 active=100 span=140", n)
n = netline(rows, 1050, 1100)
check("net: a window inside the download", n == "bytes=2500000000 active=50 span=50", n)
n = netline(rows, 1100, 1140)
check("net: an idle window", n == "bytes=0 active=0 span=40", n)
n = netline([(1000 + i, i * MB) for i in range(0, 60)], 1000, 1059)
check("net: 1 MB/s is not a download second (limit 2 MB/s)", n == "bytes=59000000 active=0 span=59", n)


def verdict(cold, warm, crx, wrx, active, expected, lines, cwin="", wwin="", **kw):
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write("\n".join(lines) + "\n"); f.flush()
        env = dict(os.environ, **{k: str(v) for k, v in kw.items()})
        return subprocess.run(["sh", SH, "verdict", str(cold), str(warm), str(crx), str(wrx), str(active), str(expected), cwin, wwin, f.name], env=env, capture_output=True, text=True, check=True).stdout.strip()


# a free-looking node (3 s samples under their limits), as on the four failed PR runs
look_free = ["node load before-cold: cpu_busy=57% io_stall=31% io_avg10=26.33 cpu_avg10=15.55 window=3s",
             "node load after-cold: cpu_busy=87% io_stall=1% io_avg10=5.50 cpu_avg10=20.15 window=3s",
             "node load after-warm: cpu_busy=83% io_stall=1% io_avg10=2.10 cpu_avg10=16.70 window=3s"]
OK_RX = 12_800 * MB             # what a good cold run receives: the layers plus a little
for name, cold, active, rx in (("PR 1041", 300, 285, OK_RX), ("PR 1044", 299, 280, OK_RX), ("PR 1057", 375, 360, OK_RX), ("PR 1060", 520, 505, OK_RX)):
    v = verdict(cold, 12, rx, 2 * MB, active, EXPECTED, look_free)
    check("verdict %s: cold %d s, %d s of it download, free-looking node: pass" % (name, cold, active), v.startswith("pass "), v)
v = verdict(111, 11, OK_RX, 2 * MB, 81, EXPECTED, look_free)
check("verdict: a free node (cold 111 s): pass, nothing taken out", v.startswith("pass ") and "0 s of it taken out" in v, v)

# the regressions the old limit was for must still fail, whatever the load
busy = ["node load before-cold: cpu_busy=98% io_stall=70% io_avg10=50.00 cpu_avg10=90.00 window=3s"]
v = verdict(300, 12, 2 * OK_RX, 2 * MB, 285, EXPECTED, look_free)
check("regression: an extra full download (cold bytes 2x): fail", v.startswith("fail ") and "extra download" in v, v)
v = verdict(111, 12, 2 * OK_RX, 2 * MB, 81, EXPECTED, busy)
check("regression: an extra download fails on a busy node too", v.startswith("fail ") and "extra download" in v, v)
v = verdict(111, 12, OK_RX + 2500 * MB, 2 * MB, 81, EXPECTED, look_free)
check("regression: 2.5 GB more than the layers: fail", v.startswith("fail "), v)
v = verdict(111, 12, EXPECTED + 600 * MB, 2 * MB, 81, EXPECTED, look_free)
v = verdict(111, 12, int(EXPECTED * 1.02 + 150 * MB), 2 * MB, 81, EXPECTED, look_free)
check("bytes: exactly at the budget: pass", v.startswith("pass "), v)
v = verdict(111, 12, int(EXPECTED * 1.02 + 150 * MB) + 1, 2 * MB, 81, EXPECTED, look_free)
check("bytes: one byte over the budget: fail", v.startswith("fail "), v)
v = verdict(111, 12, "na", 2 * MB, 81, EXPECTED, look_free)
check("na cold bytes: the note says na, not 0 MB", v.startswith("pass ") and "cold download na MB" in v, v)
check("bytes: 600 MB of small fetches beside the layers: pass", v.startswith("pass "), v)
v = verdict(111, 25, OK_RX, 3000 * MB, 81, EXPECTED, look_free)
check("regression: a lost cache hit (the warm run downloads 3 GB): fail", v.startswith("fail ") and "lost cache hit" in v, v)
v = verdict(111, 25, OK_RX, 3000 * MB, 81, EXPECTED, busy)
check("regression: a lost cache hit fails on a busy node too", v.startswith("fail ") and "lost cache hit" in v, v)
v = verdict(300, 12, OK_RX, 2 * MB, 60, EXPECTED, look_free)
check("regression: 240 s with the network idle (a rebuild, a sleep): fail, nothing taken out", v.startswith("fail ") and "cold 300 s, 0 s of it taken out" in v, v)
v = verdict(300, 12, OK_RX, 2 * MB, 60, EXPECTED, busy)
check("regression: idle-network time on a busy node: not-measured", v.startswith("not-measured "), v)
v = verdict(111, 45, OK_RX, 2 * MB, 81, EXPECTED, look_free)
check("regression: a warm run of 45 s on a free-looking node: fail", v.startswith("fail "), v)
v = verdict(111, 45, OK_RX, 2 * MB, 81, EXPECTED, busy)
check("warm 45 s on a busy node: not-measured", v.startswith("not-measured "), v)
# a download that is slow AND 100 s of own extra work: 285 s download (allowance 85 s, 200 s taken out), cold 400 s: 400 - 200 = 200 s over 180
v = verdict(400, 12, OK_RX, 2 * MB, 285, EXPECTED, look_free)
check("regression: slow download plus 100 s of own extra work (cold 400 s, 285 s download): fail", v.startswith("fail "), v)
# missing data: the old rule on the whole cold time
v = verdict(199, 12, "na", "na", "na", "na", look_free)
check("na counters: the old rule (cold 199 s over 180): fail", v.startswith("fail "), v)
v = verdict(150, 12, "na", "na", "na", "na", look_free)
check("na counters: inside the limits: pass", v.startswith("pass "), v)
v = verdict(300, 12, OK_RX, 2 * MB, "na", EXPECTED, look_free)
check("no sampler: nothing taken out, the bytes still checked: fail on time", v.startswith("fail "), v)
v = verdict(300, 12, OK_RX, 2 * MB, 285, EXPECTED, look_free)
check("the same times pass at the default reference rate (150 MB/s)", v.startswith("pass "), v)
v = verdict(300, 12, OK_RX, 2 * MB, 285, EXPECTED, look_free, INIX_REF_RATE=40_000_000)
check("INIX_REF_RATE is an environment setting: at 40 MB/s the same times fail", v.startswith("fail "), v)



# 10.INIX-935: limits scaled by the pressure of the run itself (the run of PR 1063 head 6286b2d90: cold 192 s, 60 s of download, node CPU 63% waiting, warm 11 s)
W63 = "node_io=14% pod_io=22% node_cpu=63% pod_cpu=5% throttled=25s window=192s"
W5 = "node_io=1% pod_io=2% node_cpu=5% pod_cpu=1% throttled=0s window=111s"
WW = "node_io=1% pod_io=4% node_cpu=33% pod_cpu=1% throttled=5s window=15s"
v = verdict(192, 11, OK_RX, 2 * MB, 60, EXPECTED, look_free, W63, WW)
check("pressure: cold 192 s at 63% pressure: pass (limit 293 s)", v.startswith("pass ") and "cold 293 s (pressure 63%)" in v, v)
v = verdict(192, 11, OK_RX, 2 * MB, 60, EXPECTED, look_free, W5, WW)
check("pressure: the same 192 s on a node at 5% pressure: fail (limit 189 s)", v.startswith("fail "), v)
v = verdict(211, 11, OK_RX, 2 * MB, 60, EXPECTED, look_free, W5, WW)
check("regression: a free node (111 s) plus 100 s of own work: fail", v.startswith("fail "), v)
v = verdict(111, 11, OK_RX, 2 * MB, 60, EXPECTED, look_free, W5, WW)
check("a free node at 111 s: pass", v.startswith("pass "), v)
v = verdict(192, 60, OK_RX, 2 * MB, 60, EXPECTED, look_free, W63, WW)
check("pressure: warm 60 s with 33% pressure (limit 39 s): fail", v.startswith("fail "), v)
v = verdict(900, 11, OK_RX, 2 * MB, 60, EXPECTED, look_free, "node_io=100% pod_io=100% node_cpu=100% pod_cpu=100% window=900s", WW)
check("pressure 100% (limit 360 s): cold 900 s is not measured", v.startswith("not-measured ") and "limits cold 360 s" in v, v)
v = verdict(192, 11, 2 * OK_RX, 2 * MB, 60, EXPECTED, look_free, W63, WW)
check("regression: an extra download fails at any pressure", v.startswith("fail ") and "extra download" in v, v)
v = verdict(192, 11, OK_RX, 2 * MB, 60, EXPECTED, look_free, "node_io=na pod_io=na node_cpu=na pod_cpu=na window=0s", "")
check("pressure na: the plain limits (192 s over 180 s: fail)", v.startswith("fail "), v)

# 10.INIX-935: the measured run 2 of PR 1063 (cold 525 s, node I/O 50%, 13067 MB received, network active 213 s): NOT MEASURED, not a fail
W50 = "node_io=50% pod_io=36% node_cpu=11% pod_cpu=0% throttled=0s window=525s"
v = verdict(525, 13, 13067106029, 33988441, 213, 12879492802, look_free, W50, WW)
check("pressure 50%: cold 525 s is not measured", v.startswith("not-measured ") and "50% node or pod pressure" in v, v)
v = verdict(525, 13, 2 * OK_RX, 33988441, 213, EXPECTED, look_free, W50, WW)
check("pressure 50%: an extra download still fails", v.startswith("fail ") and "extra download" in v, v)
W39 = "node_io=39% pod_io=10% node_cpu=11% pod_cpu=0% throttled=0s window=400s"
v = verdict(400, 13, OK_RX, 2 * MB, 60, EXPECTED, look_free, W39, WW)
check("pressure 39%: cold 400 s (limit 250 s) fails", v.startswith("fail "), v)
v = verdict(111, 80, OK_RX, 2 * MB, 60, EXPECTED, look_free, W5, "node_io=45% pod_io=1% node_cpu=2% pod_cpu=1% window=80s")
check("pressure 45% in the warm window: warm 80 s is not measured", v.startswith("not-measured "), v)

# 10.INIX-935: the in-run pressure window and the disk probe
def window(rows, start, end):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write("\n".join(" ".join(str(x) for x in r) for r in rows) + "\n"); name = f.name
    try:
        return subprocess.run(["sh", SH, "window", name, str(start), str(end)], capture_output=True, text=True, check=True).stdout.strip()
    finally:
        os.remove(name)


# 10 s: the node waited on IO 4 s (40%), on CPU 1 s; the pod waited on IO 3 s; 2 s throttled
w = window([(1000, 0, 0, 0, 0, 0, 0), (1010, 0, 4_000_000, 1_000_000, 3_000_000, 500_000, 2_000_000)], 1000, 1010)
check("window: shares of the span", w == "node_io=40% pod_io=30% node_cpu=10% pod_cpu=5% throttled=2s window=10s", w)
w = window([(1000, 0, 0, 0, "na", "na", "na"), (1010, 0, 4_000_000, 1_000_000, "na", "na", "na")], 1000, 1010)
check("window: na where the pod gives no cgroup files", w == "node_io=40% pod_io=na node_cpu=10% pod_cpu=na throttled=na window=10s", w)
with tempfile.TemporaryDirectory() as d:
    out = subprocess.run(["sh", SH, "diskprobe", d], env=dict(os.environ, INIX_PROBE_MB="4"), capture_output=True, text=True, check=True).stdout.strip()
    check("diskprobe: one well-formed line, no file left", re.fullmatch(r"disk write=(\d+|na) MB/s read=(\d+|na) MB/s( \(4 MB\))?", out) is not None and os.listdir(d) == [], out)

real = subprocess.run(["sh", SH, "sample", "now"], env=dict(os.environ, INIX_LOAD_WINDOW="1"), capture_output=True, text=True, check=True).stdout.strip()
print(real)
check("real /proc: a well-formed line", re.fullmatch(r"node load now: cpu_busy=(\d+|na)% io_stall=(\d+|na)% io_avg10=\S+ cpu_avg10=\S+ window=1s", real) is not None, real)
check("bad usage exits 2", subprocess.run(["sh", SH, "nope"], capture_output=True).returncode == 2)
sys.exit(1 if fails else 0)
