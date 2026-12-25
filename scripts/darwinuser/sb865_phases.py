#!/usr/bin/env python3
"""Phase markers of the springboard lane (13.INIX-905, 14.INIX-869). Offline, stdlib only.
  python3 -I scripts/darwinuser/sb865_phases.py watch OUT_DIR PHASES_FILE [START_MONOTONIC]   until OUT_DIR/.launched exists
  python3 -I scripts/darwinuser/sb865_phases.py summary PHASES_FILE         one line: where the time from the bridge to the app goes
  python3 -I scripts/darwinuser/sb865_phases.py excerpt OUT_DIR DEST_DIR    the small log excerpt that CI keeps (installd, lsd, simbridge, app lines)
  python3 -I scripts/darwinuser/sb865_phases.py cadence TRACE_DIR PHASES_FILE START_MONOTONIC
  python3 -I scripts/darwinuser/sb865_phases.py --self-test
`watch` reads the device's launch logs (OUT_DIR/sl/*/Logs/launch-*.log) and sim-launch.out (the bridge's `simbridge:` lines) once a second. For each
marker it writes one line `NAME SECONDS` to PHASES_FILE the first time the marker shows. SECONDS is the monotonic time relative to START_MONOTONIC
(or the start of `watch` if omitted). Each backboard-PID marker uses its job start timestamp from lshost. At the scene marker it adds one `memory at scene:` line.
Markers that mark the phases between the bridge and the app: lookup-start, lookup-end (the bridge's LaunchServices lookup), install-start, install-end
(installd's install through the bridge), open-start, open-dispatch and open-end (the open call, its return and SpringBoard's reply), app-submit (the app job from RunningBoard), and installd (the job start)."""
import collections, glob, os, re, struct, subprocess, sys, tempfile, time

# (name, source, pattern). source: "log" is the device's launch logs, "out" is sim-launch.out. Order is the order of the lane log line.
MARKERS = [
    ("log", "log", rb"."),
    ("lsd", "log", rb"job com\.apple\.lsd pid"),
    ("installd", "log", rb"job com\.apple\.installd pid"),
    ("springboard", "log", rb"job com\.apple\.SpringBoard pid"),
    ("frontboard", "log", rb'lshost: check-in "com\.apple\.frontboard\.systemappservices"'),
    ("bridge", "log", rb"job com\.apple\.CoreSimulator\.bridge pid"),
    ("lookup-start", "out", rb"^simbridge: lookup start"),
    ("lookup-end", "out", rb"^simbridge: LaunchServices database ready"),
    ("install-start", "out", rb"^simbridge: install \S"),
    ("install-end", "out", rb"^simbridge: installed "),
    ("open-start", "out", rb"^simbridge: open [A-Za-z0-9.-]+$"),
    ("open-dispatch", "out", rb"^simbridge: open call returned$"),
    ("open-end", "out", rb"^simbridge: open answered after"),
    ("app-submit", "log", rb"^lshost: submit UIKitApplication:uk\.co\.dynacom\.inix\.screenprobe\["),
    ("app", "log", rb"UIKitApplication:uk\.co\.dynacom\.inix\.screenprobe.*spawned"),
    ("scene", "log", rb"screenprobe: connect scene"),
]
BACKBOARD_START = re.compile(rb"^lshost: backboardd job start pid=(\d+) t=(\d+\.\d{9})$", re.M)
LOOKUP_MARKERS = ("lookup-start", "lookup-end")
# the lines CI keeps from the device logs: installd, lsd, the bridge and the app; the noisy lshost lines and frame lines stay out
KEEP = re.compile(r"installd|lsd|simbridge|CoreSimulator\.bridge|screenprobe", re.I)
NOISE = ("lshost: msg id ", "lshost: unknown ", "lshost: look-up ", "sfb[")
MAX_LINES, MAX_CHARS = 3000, 300
TAIL = 1024   # bytes kept from the end of a read, so that a line cut by a read still matches


class Scanner:
    """Read complete new lines from each file and restart at byte zero on a retry."""
    def __init__(self):
        self.pos, self.carry, self.identity = {}, {}, {}
        self.anchors = {}

    def new_text(self, paths):
        out = b""
        for p in paths:
            prefix, tail = self.anchors.get(p, (b"", b""))
            try:
                with open(p, "rb") as f:
                    st = os.fstat(f.fileno())
                    identity = (st.st_dev, st.st_ino)
                    pos = self.pos.get(p, 0)
                    reset = identity != self.identity.get(p) or st.st_size < pos
                    if pos and not reset:
                        # A truncated log can grow past the old offset between polls.
                        reset = f.read(len(prefix)) != prefix
                        if not reset:
                            f.seek(pos - len(tail))
                            reset = f.read(len(tail)) != tail
                    if reset:
                        pos = 0
                    f.seek(pos)
                    d = f.read()
            except OSError:
                continue
            self.identity[p] = identity
            self.pos[p] = pos + len(d)
            if reset:
                self.carry.pop(p, None)
                prefix = tail = b""
            self.anchors[p] = (prefix + d[:256 - len(prefix)], (tail + d[-64:])[-64:])
            if d:
                complete, sep, partial = (self.carry.get(p, b"") + d).rpartition(b"\n")
                out += complete + sep
                self.carry[p] = partial[-TAIL:]
        return out


def sources(out_dir):
    return (sorted(glob.glob(os.path.join(out_dir, "sl", "*", "Logs", "launch-*.log"))), [os.path.join(out_dir, "sim-launch.out")])


def cg_read(name):
    try:
        c = [l[3:].strip() for l in open("/proc/self/cgroup") if l.startswith("0::")][0]
        return open("/sys/fs/cgroup%s/%s" % (c, name)).read()
    except (OSError, IndexError):
        return None


def memory_line():
    cur = (cg_read("memory.current") or "unknown").strip()
    st = cg_read("memory.stat") or ""
    kv = " ".join(l.strip() for l in st.splitlines() if l.split(" ")[0] in ("anon", "file", "shmem"))
    return "memory at scene: current %s %s" % (cur, kv + " " if kv else "")


def proc_label(pid, comm, proc_root="/proc"):
    """Short human-readable process name for a /proc/<pid> entry (unwraps qemu + dxrun command lines)."""
    try:
        raw = open(os.path.join(proc_root, str(pid), "cmdline"), "rb").read()
    except OSError:
        raw = b""
    args = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
    for i, a in enumerate(args):
        if os.path.basename(a) == "dxrun":
            j = i + 1
            while j < len(args):
                if args[j] == "--":
                    if j + 1 < len(args):
                        return os.path.basename(args[j + 1]) or comm
                    break
                if args[j] in ("-r", "-0") and j + 1 < len(args):
                    j += 2
                elif args[j].startswith("-"):
                    j += 1
                else:
                    return os.path.basename(args[j]) or comm
    if "--" in args:
        idx = args.index("--")
        if idx + 1 < len(args):
            return os.path.basename(args[idx + 1]) or comm
    if args:
        return os.path.basename(args[0]) or comm
    return comm


def sample_proc_cpu(proc_root="/proc", limit=8, clk_tck=None):
    """Return up to `limit` (cpu_seconds, pid, label) tuples sorted by descending utime+stime."""
    if clk_tck is None:
        try:
            clk_tck = os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError):
            clk_tck = 100
    if not clk_tck or clk_tck <= 0:
        clk_tck = 100
    rows = []
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return rows
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            st = open(os.path.join(proc_root, entry, "stat")).read()
            lp = st.index("(")
            rp = st.rindex(")")
            comm = st[lp + 1:rp]
            fields = st[rp + 2:].split()
            ticks = int(fields[11]) + int(fields[12])
        except (OSError, ValueError, IndexError):
            continue
        cpu_s = ticks / float(clk_tck)
        if cpu_s > 0.0:
            rows.append((cpu_s, pid, proc_label(pid, comm, proc_root)))
    rows.sort(key=lambda r: (-r[0], r[1]))
    return rows[:limit]


def cpu_line(marker, proc_root="/proc", limit=8, clk_tck=None):
    top = sample_proc_cpu(proc_root=proc_root, limit=limit, clk_tck=clk_tck)
    if not top:
        return "cpu at %s: none" % marker
    return "cpu at %s: %s" % (marker, ", ".join("%s(%d)=%.1fs" % (name, pid, cpu) for cpu, pid, name in top))


def watch(out_dir, phases, poll=1.0, clock=time.monotonic, start=None):
    t0 = clock() if start is None else start
    seen = set()
    log_s, out_s, retry_s = Scanner(), Scanner(), Scanner()
    open(phases, "a").close()
    while True:
        launched = os.path.exists(os.path.join(out_dir, ".launched"))
        logs, outs = sources(out_dir)
        text = {"log": log_s.new_text(logs), "out": out_s.new_text(outs)}
        # The first attempt can move to .attempt1 before the watcher polls its log.
        attempts = glob.glob(os.path.join(out_dir, "sl", "*", "Logs", "launch-*.log.attempt1"))
        for match in BACKBOARD_START.finditer(retry_s.new_text(attempts) + text["log"]):
            name = f"backboard-{int(match[1])}"
            elapsed = float(match[2]) - t0
            if elapsed >= 0 and name not in seen:
                seen.add(name)
                with open(phases, "a") as f:
                    f.write(f"{name} {elapsed:.9f}\n")
        now = clock() - t0
        for name, src, pat in MARKERS:
            if name in seen: continue
            if not re.search(pat, text[src], re.M): continue
            seen.add(name)
            with open(phases, "a") as f:
                stamp = f"{now:.9f}" if name in LOOKUP_MARKERS else str(int(now))
                f.write(f"{name} {stamp}\n")
                if name == "scene": f.write(memory_line() + "\n")
                if name in ("frontboard", "app"): f.write(cpu_line(name) + "\n")
        if launched: return 0   # one more read after the launch ended, then stop
        time.sleep(poll)


def parse(phases):
    d = {}
    for l in open(phases):
        p = l.split()
        if len(p) != 2 or p[0] in ("memory", "cpu"): continue
        if p[1].isdigit():
            d.setdefault(p[0], int(p[1]))
        elif (p[0] in LOOKUP_MARKERS or re.fullmatch(r"backboard(?:-\d+)?", p[0])) and re.fullmatch(r"\d+\.\d{9}", p[1]):
            d.setdefault(p[0], float(p[1]))
    return d


def summary(phases):
    d = parse(phases)
    def span(a, b):
        return "%d s" % (d[b] - d[a]) if a in d and b in d and d[a] <= d[b] else "n/a"

    open_parts = []
    if all(k in d for k in ("open-start", "frontboard", "app")) and d["open-start"] <= d["frontboard"] <= d["app"]:
        open_parts.append("open to FrontBoard " + span("open-start", "frontboard"))
        open_parts.append("FrontBoard to app " + span("frontboard", "app"))
    breakdown = " (" + ", ".join(open_parts) + ")" if open_parts else ""
    call_time = span("open-start", "open-dispatch")
    dispatch = f", open call {call_time}" if call_time != "n/a" else ""
    submit = ""
    if all(k in d for k in ("frontboard", "app-submit", "app")) and d["frontboard"] <= d["app-submit"] <= d["app"]:
        submit = (f", FrontBoard to RunningBoard submit {span('frontboard', 'app-submit')}"
                  f", submit to app {span('app-submit', 'app')}")
    out = (f"sb865: bridge to app {span('bridge', 'app')}: lookup {span('lookup-start', 'lookup-end')}, "
           f"install {span('install-start', 'install-end')}, open to app {span('open-start', 'app')}{breakdown}, "
           f"open to reply {span('open-start', 'open-end')}{dispatch}{submit}; bridge at {d.get('bridge', 'n/a')}, "
           f"frontboard at {d.get('frontboard', 'n/a')}, app at {d.get('app', 'n/a')}, "
           f"scene at {d.get('scene', 'n/a')} (seconds since the launch)")
    cpu_lines = [l.strip() for l in open(phases) if l.startswith("cpu at ")]
    if cpu_lines:
        out += "\n" + "\n".join("sb865: phases " + l for l in cpu_lines)
    return out

# Keep this layout in step with simfb/cadence.h.
CADENCE = {
    "timer": {0: "arms", 1: "wake"},
    "simfb": dict(enumerate(("begins", "render", "reserve", "lock", "stage", "stage-fail",
                            "publish-queue", "publish", "publish-fail"), 2)),
}
CADENCE_WINDOWS = 12
CADENCE_METRICS = sum(len(metrics) for metrics in CADENCE.values())
CADENCE_RECORD = struct.Struct("<Q" + "QQQ" * CADENCE_METRICS * CADENCE_WINDOWS)
COUNT_ONLY = {"arms", "begins", "stage-fail", "publish-fail"}


def cadence(trace_dir, phases, t0):
    markers = parse(phases)
    starts = sorted((start, int(name.removeprefix("backboard-"))) for name, start in markers.items()
                    if re.fullmatch(r"backboard-\d+", name))
    prefix = "sb865-cadence: "
    if not starts:
        return prefix + "backboardd job start unavailable"
    lines = []
    for i, (start, pid) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else float("inf")
        lookup = [f"{markers[key] - start:+.3f}s" if key in markers and start <= markers[key] < end else "unavailable"
                  for key in LOOKUP_MARKERS]
        traces = {}
        status = []
        for source in CADENCE:
            path = os.path.join(trace_dir, f"{source}-{pid}.bin")
            try:
                with open(path, "rb") as f:
                    data = CADENCE_RECORD.unpack(f.read(CADENCE_RECORD.size + 1))
                if abs(data[0] / 1e9 - (t0 + start)) > 1e-6:
                    status.append(f"{source}=start mismatch")
                    continue
                traces[source] = data[1:]
                status.append(f"{source}=available")
            except OSError:
                status.append(f"{source}=missing")
            except struct.error:
                status.append(f"{source}=incomplete")
        lines.append(f"{prefix}pid {pid}, job start +{start:.3f}s from launch, "
                     f"LaunchServices lookup observed at {lookup[0]} to {lookup[1]} from job start, "
                     + ", ".join(status))
        if not traces:
            continue
        lines.append(prefix + "window values are count or count/mean/max (ms). "
                     "Wake measures timer worker deadline lateness. Render measures SwapBegin return to SwapSubmit. "
                     "Stage includes slot reservation, surface lock and copy. Publish includes file writes and retries.")
        for window in range(CADENCE_WINDOWS):
            fields = []
            for source, data in traces.items():
                for metric, label in CADENCE[source].items():
                    i = (window * CADENCE_METRICS + metric) * 3
                    count, total, maximum = data[i:i + 3]
                    value = str(count)
                    if count and label not in COUNT_ONLY:
                        value += f"/{total / count / 1e6:.3f}/{maximum / 1e6:.3f}"
                    fields.append(f"{label}={value}")
            lines.append(f"{prefix}pid {pid} [{window * 5},{(window + 1) * 5})s " + " ".join(fields))
    return "\n".join(lines)



def excerpt(out_dir, dest):
    """Write phases.txt, simbridge.txt and devicelog.txt into dest: only the lines of installd, lsd, the bridge and the app, bounded."""
    os.makedirs(dest, exist_ok=True)
    logs, outs = sources(out_dir)
    def lines(paths, keep):
        head, tail, skipped = [], collections.deque(maxlen=MAX_LINES // 2), 0   # the first and the last MAX_LINES / 2 matches only, the rest is counted
        for p in paths:
            try:
                for l in open(p, "rb"):
                    t = l.decode("utf-8", "replace").rstrip("\r\n")
                    if not keep(t): continue
                    t = ("%s: %s" % (os.path.basename(p), t))[:MAX_CHARS] if len(paths) > 1 else t[:MAX_CHARS]
                    if len(head) < MAX_LINES // 2: head.append(t)
                    else:
                        if len(tail) == tail.maxlen: skipped += 1
                        tail.append(t)
            except OSError:
                pass
        return head + (["(%d more lines left out)" % skipped] if skipped else []) + list(tail)
    def w(name, ls): open(os.path.join(dest, name), "w").write("".join(l + "\n" for l in ls))
    ph = os.path.join(out_dir, "phases.txt")
    w("phases.txt", [l.rstrip("\n") for l in open(ph)] if os.path.exists(ph) else [])
    w("simbridge.txt", lines(outs, lambda t: t.startswith("simbridge: ")))
    w("devicelog.txt", lines(logs, lambda t: KEEP.search(t) is not None and not t.startswith(NOISE)))
    return 0


def self_test():
    bad = []
    def ck(name, ok):
        print("sb865_phases self-test: %s %s" % ("ok" if ok else "FAIL", name))
        if not ok: bad.append(name)
    with tempfile.TemporaryDirectory(prefix="sb865-phases.") as d:
        logs = os.path.join(d, "sl", "UDID", "Logs"); os.makedirs(logs)
        lg = os.path.join(logs, "launch-uk.co.dynacom.inix.screenprobe.log"); so = os.path.join(d, "sim-launch.out"); ph = os.path.join(d, "phases.txt")
        open(lg, "w").write("lshost: job com.apple.lsd pid 5 recorded\nlshost: msg id 1 lsd noise\nlshost: job com.apple.installd pid 9 recorded\n"
                            "lshost: job com.apple.backboardd pid 11 recorded\nlshost: backboardd job start pid=11 t=100.375000000\n"
                            "lshost: job com.apple.SpringBoard pid 12 recorded\nlshost: job com.apple.CoreSimulator.bridge pid 14 recorded\n")
        open(so, "w").write("simbridge: lookup start\nsimbridge: LaunchServices database ready after 2 s\nsimbridge: install /x/ScreenProbe.app\n")
        # The first poll is delayed by several seconds after backboardd starts.
        tick = [107.0]
        def clock(): tick[0] += 1.0; return tick[0]
        # the files grow while watch runs: write the rest in the poll, which also ends the watch with .launched
        def grow(_):
            with open(so, "a") as f: f.write("simbridge: installed uk.co.dynacom.inix.screenprobe after 3 s\nsimbridge: open uk.co.dynacom.inix.screenprobe\n"
                                             "simbridge: open call returned\nsimbridge: open answered after 4 s\nsimbridge: opened pid 77\n")
            with open(lg, "a") as f: f.write('lshost: check-in "com.apple.frontboard.systemappservices"\n'
                                             "lshost: submit UIKitApplication:uk.co.dynacom.inix.screenprobe[x][rb-legacy]\n"
                                             "lshost: job UIKitApplication:uk.co.dynacom.inix.screenprobe[x][rb-legacy]: spawned /a/ScreenProbe pid 77\n"
                                             "screenprobe: connect scene UIWindowScene state -1 windows 1\n")
            open(os.path.join(d, ".launched"), "w").close()
        real_sleep = time.sleep; time.sleep = grow
        try: watch(d, ph, clock=clock, start=100.0)
        finally: time.sleep = real_sleep
        got = parse(ph)
        ck("every marker shows once", set(got) == {m[0] for m in MARKERS} | {"backboard-11"})
        ck("watch uses the supplied monotonic origin", got["lsd"] == 8)
        ck("a delayed poll preserves the exact backboardd start offset", got.get("backboard-11") == 0.375)
        ck("log lines of the first read are marked", got["lsd"] == got["installd"] == got["bridge"] == got["lookup-start"] == got["install-start"])
        ck("lines that come later get a later time or the same second", got["install-end"] >= got["install-start"] and got["open-start"] <= got["open-dispatch"] <= got["open-end"]
           and got["frontboard"] >= got["bridge"])
        ck("noise lines do not mark lsd twice", open(ph).read().count("lsd ") == 1)
        ck("memory line at the scene", sum(1 for l in open(ph) if l.startswith("memory at scene:")) == 1)
        ck("cpu lines at frontboard and app",
           sum(1 for l in open(ph) if l.startswith("cpu at frontboard:")) == 1
           and sum(1 for l in open(ph) if l.startswith("cpu at app:")) == 1)
        # Synthetic /proc tree: verifies utime+stime conversion, qemu+dxrun label unwrapping, descending order and top-8 cap.
        fake_proc = os.path.join(d, "proc")
        os.makedirs(fake_proc)
        procs = [
            (101, "qemu-aarch64", b"/bin/qemu-aarch64\0-cpu\0neoverse-n2\0/inix/bin/dxrun\0-r\0/dx\0--\0/r/SpringBoard\0", 1500, 340),
            (102, "qemu-aarch64", b"/bin/qemu-aarch64\0/inix/bin/dxrun\0-r\0/dx\0/inix/lib/lshost-iphoneos\0/r/cfprefsd\0--\0/r/lsd\0--\0/r/SpringBoard\0", 400, 200),
            (103, "machbroker", b"/inix/bin/machbroker\0-socket\0/tmp/s\0", 250, 50),
        ] + [(200 + i, "worker%d" % i, b"/usr/bin/worker%d\0" % i, 100 - i * 10, 0) for i in range(8)]
        for pid, comm, cmdline, ut, st in procs:
            pdir = os.path.join(fake_proc, str(pid))
            os.makedirs(pdir)
            with open(os.path.join(pdir, "stat"), "w") as f:
                f.write("%d (%s) S 1 1 1 0 -1 0 0 0 0 0 %d %d 0 0 20 0 1 0 0 0 0\n" % (pid, comm, ut, st))
            with open(os.path.join(pdir, "cmdline"), "wb") as f:
                f.write(cmdline)
        top = sample_proc_cpu(proc_root=fake_proc, limit=8, clk_tck=100)
        ck("sample_proc_cpu caps at top 8 sorted descending",
           len(top) == 8 and top[0] == (18.4, 101, "SpringBoard") and top[1] == (6.0, 102, "lshost-iphoneos")
           and top[2] == (3.0, 103, "machbroker"))
        cl = cpu_line("frontboard", proc_root=fake_proc, limit=8, clk_tck=100)
        ck("cpu_line formats top processes",
           cl.startswith("cpu at frontboard: SpringBoard(101)=18.4s, lshost-iphoneos(102)=6.0s, machbroker(103)=3.0s"))
        retry_out = os.path.join(d, "cadence-retry")
        retry_logs = os.path.join(retry_out, "sl", "UDID", "Logs")
        frames = os.path.join(retry_logs, "frames")
        os.makedirs(frames)
        retry_log = os.path.join(retry_logs, "launch-app.log")
        retry_phases = os.path.join(retry_out, "phases.txt")
        retry_bridge = os.path.join(retry_out, "sim-launch.out")
        with open(retry_log, "w") as f:
            f.write("lshost: backboardd job start pid=21 t=100.500000000\n")

        def retry_backboard(_):
            os.replace(retry_log, retry_log + ".attempt1")
            with open(retry_log, "w") as f:
                f.write("lshost: backboardd job start pid=22 t=180.000000000\n")
            with open(retry_bridge, "w") as f:
                f.write("simbridge: lookup start\nsimbridge: LaunchServices database ready after 0 s\n")
            tick[0] = 188.5
            open(os.path.join(retry_out, ".launched"), "w").close()

        time.sleep = retry_backboard
        try:
            watch(retry_out, retry_phases, clock=clock, start=100.0)
        finally:
            time.sleep = real_sleep
        starts = [line.strip() for line in open(retry_phases) if line.startswith("backboard-")]
        ck("watch records one start per PID across the retry",
           starts == ["backboard-21 0.500000000", "backboard-22 80.000000000"])
        first, replacement = cadence(retry_out, retry_phases, 100).splitlines()
        ck("lookup at +89.5s belongs to the replacement that started at +80s",
           "pid 21," in first and "at unavailable to unavailable" in first
           and "pid 22," in replacement and "at +9.500s to +9.500s" in replacement)
        for pid, times in ((21, [101.0, 102.0]), (22, [181.0 + i / 2 for i in range(110)] + [240.0])):
            with open(os.path.join(frames, f"sfbcount-{pid}.txt"), "w") as f:
                f.write(f"submits {len(times)} first {times[0]} last {times[-1]}\n")
            with open(os.path.join(frames, f"sfbtimes-{pid}.txt"), "w") as f:
                f.writelines(f"{stamp}\n" for stamp in times)
        counter = os.path.join(os.path.dirname(__file__), "sb865_frames.py")
        cmd = [sys.executable, "-I", counter, "--enforce", "--t0", "100", "--phases", retry_phases]
        for minimum, expected in ((110, 0), (111, 1)):
            result = subprocess.run(cmd + ["--min", str(minimum), os.path.join(retry_out, "sl")],
                                    capture_output=True, text=True, timeout=10)
            ck(f"the selected retry PID has exactly 110 first-minute submits at minimum {minimum}",
               result.returncode == expected and "job start: 110 submits" in result.stdout)
        fake = os.path.join(d, "fake-phases.txt")
        open(fake, "w").write("bridge 100\nfrontboard 150\nlookup-start 101\nlookup-end 105\ninstall-start 106\ninstall-end 140\nopen-start 141\nopen-end 190\napp 200\nscene 220\nmemory at scene: current 1\n")
        s = summary(fake)
        ck("summary splits the open-to-app time at FrontBoard check-in",
           "open to app 59 s (open to FrontBoard 9 s, FrontBoard to app 50 s), open to reply 49 s" in s)
        with open(fake, "a") as f:
            f.write("open-dispatch 142\napp-submit 197\n")
        ck("the open call is reported alongside the unchanged open-to-app and reply timings",
           "open to app 59 s (open to FrontBoard 9 s, FrontBoard to app 50 s), open to reply 49 s, open call 1 s" in summary(fake))
        ck("the app spawn timing separates the RunningBoard submit and launch",
           "FrontBoard to RunningBoard submit 47 s, submit to app 3 s" in summary(fake))
        with open(fake, "a") as f:
            f.write("cpu at frontboard: SpringBoard(101)=18.4s\ncpu at app: SpringBoard(101)=24.1s\n")
        s_cpu = summary(fake)
        ck("summary includes per-PID cpu breakdown lines when recorded",
           "sb865: phases cpu at frontboard: SpringBoard(101)=18.4s" in s_cpu
           and "sb865: phases cpu at app: SpringBoard(101)=24.1s" in s_cpu)
        with open(fake, "w") as f:
            f.write("open-start 141\nfrontboard 140\napp 200\n")
        ck("FrontBoard ready before open has no wait breakdown",
           "open to app 59 s, open to reply n/a" in summary(fake))
        scanner = Scanner()
        part = os.path.join(d, "partial.txt")
        with open(part, "wb") as f:
            f.write(b"simbridge: open uk.co")
        ck("an incomplete line is held", scanner.new_text([part]) == b"")
        with open(part, "ab") as f:
            f.write(b".dynacom\n")
        ck("the completed line is returned once", scanner.new_text([part]) == b"simbridge: open uk.co.dynacom\n"
           and scanner.new_text([part]) == b"")
        for retry in ("truncation", "regrowth", "replacement"):
            retry_out = os.path.join(d, retry)
            retry_logs = os.path.join(retry_out, "sl", "UDID", "Logs")
            os.makedirs(retry_logs)
            retry_log = os.path.join(retry_logs, "launch-app.log")
            retry_phases = os.path.join(retry_out, "phases.txt")
            prefix = b"same startup line\n" * 20 if retry == "regrowth" else b""
            old = prefix + b"old log\n" * 20 + b"incomplete old line"
            with open(retry_log, "wb") as f:
                f.write(old)
            ino = os.stat(retry_log).st_ino

            def retry_launch(_):
                target = retry_log + ".retry" if retry == "replacement" else retry_log
                with open(target, "wb") as f:
                    f.write(prefix)
                    f.write(b"lshost: submit UIKitApplication:uk.co.dynacom.inix.screenprobe[x][rb-legacy]\n")
                    if retry != "truncation":
                        f.write(b"new log\n" * 30)
                if retry == "replacement":
                    os.replace(target, retry_log)
                elif retry == "regrowth":
                    st = os.stat(retry_log)
                    ck("retry regrows on the same inode", st.st_ino == ino and st.st_size > len(old))
                open(os.path.join(retry_out, ".launched"), "w").close()

            time.sleep = retry_launch
            try:
                watch(retry_out, retry_phases, clock=clock)
            finally:
                time.sleep = real_sleep
            ck("watch detects app-submit after " + retry, parse(retry_phases).get("app-submit") == 2)
        open(os.path.join(d, "short.txt"), "w").write("bridge 5\n")
        ck("summary with missing markers prints n/a", "lookup n/a" in summary(os.path.join(d, "short.txt")))
        # the excerpt keeps the installd, lsd, bridge and app lines and not the noise
        open(lg, "a").write("sfb[1] frame lsd\nlshost: look-up lsd\nunrelated line\n")
        dest = os.path.join(d, "keep"); excerpt(d, dest)
        dl = open(os.path.join(dest, "devicelog.txt")).read()
        ck("excerpt keeps installd and lsd lines", "com.apple.installd pid 9" in dl and "com.apple.lsd pid 5" in dl)
        ck("excerpt leaves out noise and other lines", "msg id" not in dl and "sfb[" not in dl and "look-up" not in dl and "unrelated" not in dl)
        ck("excerpt keeps the bridge's lines", open(os.path.join(dest, "simbridge.txt")).read().count("simbridge: ") == 8)
        ck("excerpt keeps the phase times", "scene" in open(os.path.join(dest, "phases.txt")).read())
        trace = os.path.join(d, "cadence")
        os.mkdir(trace)
        with open(ph, "w") as f:
            f.write("backboard-11 0.375000000\nlookup-start 8\nlookup-end 208\n")
        values = [0] * (CADENCE_WINDOWS * CADENCE_METRICS * 3)
        values[3:6] = [2, 6_000_000, 5_000_000]  # timer wake
        timer = os.path.join(trace, "timer-11.bin")
        with open(timer, "wb") as f:
            f.write(CADENCE_RECORD.pack(100_375_000_000, *values))
        simfb = os.path.join(trace, "simfb-11.bin")
        with open(simfb, "wb") as f:
            f.write(b"incomplete")
        report = cadence(trace, ph, 100)
        ck("cadence aligns lookup with the exact backboardd start and reports incomplete probes",
           "at +7.625s to +207.625s" in report and "timer=available, simfb=incomplete" in report)
        ck("cadence prints exactly twelve windows with a mean and maximum",
           len(report.splitlines()) == 14 and "[0,5)s arms=0 wake=2/3.000/5.000" in report
           and report.endswith("[55,60)s arms=0 wake=0"))
        ck("cadence rejects data from a different launch", "timer=start mismatch" in cadence(trace, ph, 110))
        os.unlink(timer)
        ck("cadence names missing sources", "timer=missing" in cadence(trace, ph, 100))
        # a huge log: the first 1500 and the last 1500 matching lines stay, the middle is counted, not stored
        n = 5000
        open(lg, "w").write("".join("lshost: job com.apple.installd pid %d recorded\n" % k for k in range(n)))
        dest2 = os.path.join(d, "big"); excerpt(d, dest2)
        bl = open(os.path.join(dest2, "devicelog.txt")).read().splitlines()
        left = n - MAX_LINES
        ck("big log keeps 3000 lines and one count line", len(bl) == MAX_LINES + 1)
        ck("big log keeps the first lines", bl[0].endswith("pid 0 recorded") and bl[MAX_LINES // 2 - 1].endswith("pid %d recorded" % (MAX_LINES // 2 - 1)))
        ck("big log keeps the last lines", bl[-1].endswith("pid %d recorded" % (n - 1)) and bl[MAX_LINES // 2 + 1].endswith("pid %d recorded" % (n - MAX_LINES // 2)))
        ck("big log counts the left out lines", bl[MAX_LINES // 2] == "(%d more lines left out)" % left)
        open(lg, "w").write("".join("lshost: job com.apple.installd pid %d recorded\n" % k for k in range(10)))
        dest3 = os.path.join(d, "small"); excerpt(d, dest3)
        sl = open(os.path.join(dest3, "devicelog.txt")).read().splitlines()
        ck("small log keeps all lines and no count line", len(sl) == 10 and "left out" not in "".join(sl))
    print("sb865_phases self-test: %s" % ("FAIL" if bad else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: sys.exit(self_test())
    if len(a) in (3, 4) and a[0] == "watch":
        sys.exit(watch(a[1], a[2], start=float(a[3]) if len(a) == 4 else None))
    if len(a) == 2 and a[0] == "summary": print(summary(a[1])); sys.exit(0)
    if len(a) == 3 and a[0] == "excerpt": sys.exit(excerpt(a[1], a[2]))
    if len(a) == 4 and a[0] == "cadence": print(cadence(a[1], a[2], float(a[3]))); sys.exit(0)
    sys.exit("usage: sb865_phases.py watch OUT PHASES [START_MONOTONIC] | summary PHASES | excerpt OUT DEST | cadence TRACE PHASES START_MONOTONIC | --self-test")
