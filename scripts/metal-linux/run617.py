#!/usr/bin/env python3
"""4.INIX-617: run the corpus plan on a real GPU under the 4.INIX-613 safety rules.

  python3 -I scripts/metal-linux/run617.py RUNNER PLAN LIBDIR WORK > LOG

Cases run in chunks of 5, each in its own process, with a fence timeout on every submit and a time limit per chunk. A chunk that times out, dies or shows a ring timeout or GPU page fault
in the kernel log counts as a device loss, and its cases go on WORK/deny.txt, which every later run reads, so they never run again. The count of losses is kept in WORK/losses.txt; at 3 the run stops.
"""
import datetime, os, subprocess, sys

runner, plan, libs, work = sys.argv[1:5]
os.makedirs(work, exist_ok=True)
deny_p, loss_p, plan2 = os.path.join(work, "deny.txt"), os.path.join(work, "losses.txt"), os.path.join(work, "plan.txt")
deny = set(open(deny_p).read().split()) if os.path.exists(deny_p) else set()
losses = int(open(loss_p).read()) if os.path.exists(loss_p) else 0


def synced(path, text, mode="a"):
    with open(path, mode) as fh: fh.write(text); fh.flush(); os.fsync(fh.fileno())


blocks, cur = [], []
for line in open(plan):
    w = line.split()
    if w and w[0] == "case": cur = [line]
    elif cur:
        cur.append(line)
        if w and w[0] == "end": blocks.append(cur); cur = []
blocks = [b for b in blocks if b[0].split()[1] not in deny]
synced(plan2, "".join(l for b in blocks for l in b), "w")
env = dict(os.environ, INIX_MTL_FENCE_TIMEOUT_MS="5000", MESA_SHADER_CACHE_DISABLE="true")


def kernel_trouble(since):
    r = subprocess.run(["journalctl", "-k", "--since", since, "--no-pager"], capture_output=True, text=True, timeout=60)
    return [l for l in r.stdout.splitlines() if "amdgpu" in l and ("ring" in l and "timeout" in l or "page fault" in l or "GPU reset" in l)]


for i in range(0, len(blocks), 5):
    if losses >= 3: print(f"STOPPED after {losses} device losses at case {i}", flush=True); sys.exit(3)
    since = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"CHUNK {i}", flush=True)
    try:
        p = subprocess.run([runner, plan2, libs, str(i), "5"], env=env, capture_output=True, text=True, timeout=240)
        out, rc = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), "timeout"
    sys.stdout.write("\n".join(l for l in out.splitlines() if l.startswith(("CASE ", "HEX ", "ERROR", "DEVICE", "SUMMARY", "SKIP"))) + "\n"); sys.stdout.flush()
    trouble = kernel_trouble(since)
    timed = "(timed out)" in out or "(device lost)" in out
    if rc not in (0, 1) or trouble or timed:
        losses += 1; synced(loss_p, str(losses), "w")
        ids = " ".join(b[0].split()[1] for b in blocks[i:i + 5])
        synced(deny_p, "\n".join(ids.split()) + "\n")
        print(f"LOSS {losses} rc={rc} chunk {i}: {trouble[:2]}", flush=True)
print("DONE", flush=True)
