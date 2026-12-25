"""drive613.py CORPUS TXDIR STAGES.json RUNNER RESDIR WORK DENY ORACLE: the INIX-540 corpus on RADV, one process and one library at a time.
Safety, from the row (<ci-node> had 25 ring resets in INIX-612, 21 from a resume loop that re-ran a hanging kernel):
- the deny-list file is read by every process; a function that hung or crashed is added, and synced, before anything else runs, so it can never run again;
- each submit has a fence timeout; a timed-out or lost device ends the process;
- the batch stops after 3 device losses, counted in a file that a restart keeps; kernel ring timeouts count too, even when no process noticed them;
- a library is resumed after the culprit only, from the next function."""
import hashlib, json, os, re, signal, subprocess, sys, time
corpus, tx, stages_p, runner, res, work, deny, oracle = sys.argv[1:9]
MAX_LOSSES, FENCE_MS, PROC_S = 3, 5000, 1200
stages = json.load(open(stages_p))
for d in (res, work, os.path.join(res, "inix"), os.path.join(work, "journal")): os.makedirs(d, exist_ok=True)
losses_p = os.path.join(res, "losses.txt"); log_p = os.path.join(res, "drive.log")

def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(map(str, a))
    print(line, flush=True); open(log_p, "a").write(line + "\n")

def synced_append(path, line):
    with open(path, "a") as fh: fh.write(line + "\n"); fh.flush(); os.fsync(fh.fileno())

def rows():
    """oracle-sha256.txt has "<xcode> <path> <sdk> <sha256>", but its rows for the 7 paths with spaces lost the words after the first space and the SDK, so those hashes are only
    good as members of the file. oracle-xcode26.txt, the Mac's own output, names every path and SDK. A library must be in both."""
    listed = {l.split()[-1] for l in open(oracle) if l.startswith("26 ")}
    named = {}
    for l in open(os.path.join(os.path.dirname(oracle), "oracle-xcode26.txt"), errors="replace"):
        m = re.match(r"RESULT (.+) (macosx|iphoneos) metal=\S+ metallib=\S+ sha256=(\S+) ", l)
        if m: named[(m.group(1), m.group(2))] = m.group(3)
    return {k: v for k, v in named.items() if v in listed}
want = rows(); index = {}; bad = 0
libs = sorted(f for f in os.listdir(corpus) if f.endswith("@macosx.metallib"))
for f in libs:
    sha = hashlib.sha256(open(os.path.join(corpus, f), "rb").read()).hexdigest()
    index[sha] = os.path.join(tx, f)
    if want.get((f[:-len("@macosx.metallib")].replace("__", "/"), "macosx")) != sha: bad += 1; log("sha256 differs", f)
log(f"sha256: {len(libs) - bad} of {len(libs)} libraries equal oracle-sha256.txt")
if bad or len(libs) != 176: sys.exit(2)
idx_p = os.path.join(work, "tx-index.json"); json.dump(index, open(idx_p, "w"))

def losses(): return sum(1 for _ in open(losses_p)) if os.path.exists(losses_p) else 0
def rings(since, pid):
    """Ring timeouts in the kernel log for this process. The line after the timeout names it, and a later process can overlap the log window."""
    r = subprocess.run(["journalctl", "-k", "--since", since, "--no-pager"], capture_output=True, text=True, timeout=60)
    return len(re.findall(r"ring \S+ timeout[^\n]*\n[^\n]*Process \S+ pid " + str(pid) + r"\b", r.stdout))
def fn_lines(p): return sum(1 for l in open(p, errors="replace") if l.startswith("FN ")) if os.path.exists(p) else 0
proj = lambda k: k.split("__")[0]
verts = {}
for k, fs in stages.items():
    if any(t == 0 for _, t in fs): verts.setdefault(proj(k), []).append(k)
env0 = dict(os.environ, INIX_AIR2SPV=os.path.join(os.path.dirname(os.path.abspath(__file__)), "cached.py"), INIX_613_TX_INDEX=idx_p, INIX_613_DENY=deny, INIX_MTL_KEEP="1",
            INIX_MTL_FENCE_TIMEOUT_MS=str(FENCE_MS), MESA_SHADER_CACHE_DISABLE="true")
for k in stages:                # a batch killed from outside: its function in flight counts as hung
    j = os.path.join(work, "journal", k + ".log")
    if os.path.exists(j) and not os.path.exists(os.path.join(res, "inix", k + ".txt.done")):
        w = open(j, errors="replace").read().splitlines()
        if w and w[-1].startswith("BEGIN "): synced_append(deny, f"{k} {w[-1].split()[-1]}"); log("DENIED after a killed batch", k, w[-1].split()[-1])
checked = False
for k in sorted(stages, key=lambda k: len(stages[k])):
    out = os.path.join(res, "inix", k + ".txt"); done = out + ".done"
    if os.path.exists(done): continue
    extra = [v for v in verts.get(proj(k), []) if v != k] if any(t == 1 for _, t in stages[k]) else []
    paths = [os.path.join(corpus, x) for x in [k] + extra]
    journal = os.path.join(work, "journal", k + ".log")
    for attempt in range(1 + MAX_LOSSES + 16):
        start = fn_lines(out)
        if os.path.exists(journal): os.unlink(journal)
        since = time.strftime("%Y-%m-%d %H:%M:%S")
        wd = os.path.join(work, "w", k); subprocess.run(["rm", "-rf", wd]); os.makedirs(wd)
        env = dict(env0, INIX_613_JOURNAL=journal, INIX_613_FROM=str(start))
        with open(out, "a") as fh, open(out + ".err", "a") as eh:
            p = subprocess.Popen([runner, wd] + paths, stdout=fh, stderr=eh, env=env, start_new_session=True)
            try: rc = p.wait(PROC_S)
            except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL); p.wait(); rc = "timeout"
        subprocess.run(["rm", "-rf", wd])
        if not checked:
            if "RADV" not in open(out + ".err", errors="replace").read(): log("not RADV: stopping"); sys.exit(2)
            checked = True
        open_fn, last = None, None
        if os.path.exists(journal):
            for l in open(journal, errors="replace"):
                w = l.split()
                if w[0] == "BEGIN": open_fn = w[-1]
                elif w[0] == "END": open_fn = None; last = w[-1]
        lost = rc == 4 or rc == "timeout"
        time.sleep(0.2)
        rc_rings = rings(since, p.pid)
        if (lost or rc_rings) and not open_fn and last:    # the reset showed only after the function had been reported as run
            open_fn = last
            lines = open(out, errors="replace").read().splitlines(True)
            with open(out, "w") as fh: fh.writelines(l for l in lines if not (l.startswith("FN ") and f" {last} " in l.split(" compile=")[0]))
        if open_fn:
            synced_append(deny, f"{k} {open_fn}")
            with open(out, "a") as fh: fh.write(f"FN {k} {open_fn} Kernel compile=ok run=hung | | exit {rc}, {rc_rings} ring timeouts in the kernel log\n")
            log("DENIED", k, open_fn, "exit", rc, "rings", rc_rings)
        if lost or rc_rings:
            synced_append(losses_p, f"{k} {open_fn} exit {rc} rings {rc_rings}")
            log("LOSS", losses(), "of", MAX_LOSSES, k, open_fn)
            time.sleep(30)
        if losses() >= MAX_LOSSES: log("stopping the batch: device-loss limit reached"); sys.exit(3)
        if rc == 0 and not open_fn and not lost: open(done, "w").write("ok\n"); break
        if not open_fn: log("no culprit; library left unfinished", k, "exit", rc); open(done, "w").write(f"unfinished exit {rc}\n"); break
    else: log("too many restarts", k); sys.exit(3)
log("batch finished; losses", losses())
