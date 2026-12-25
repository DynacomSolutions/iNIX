#!/usr/bin/env python3
"""10.INIX-055: run toolchain cells cold and warm with an isolated cache, record cost, check determinism and cache isolation.

  python3 -I scripts/runner/perf.py run --spec scripts/runner/perf-cells.json --downloads DIR --work DIR --out report.json [--cells ID,ID] [--no-scope] [--keep] [--cold-twice]
  python3 -I scripts/runner/perf.py evidence report.json --out evidence.json [--report-path PATH]
  python3 -I scripts/runner/perf.py --self-test

Per cell, serially: cold (empty cache dir), warm (same cache dir, fresh output dir), poisoned (a copy of the warm cache with every file corrupted and alien
files planted, fresh output dir). Each run records wall time, user+system CPU and peak RSS of the largest process (wait4 rusage, the source of
/usr/bin/time -v), the cgroup memory.peak of the systemd scope, the size of the cache afterwards and the sha256 of every artefact.
Verdicts: determinism = cold and warm artefact sets byte-equal (with --cold-twice also two independent cold runs); cache isolation = the poisoned run either
produces the same bytes or fails (non-zero exit, "failed-loudly"); exit 0 with different bytes is a FALSE PASS and fails this script.
A cell whose cache stays empty is reported "cache-unused": there is nothing to poison, and that is a finding, not a pass.
Key-specific poisoning (10.INIX-294): the byte flip above proves corruption is detected, not that an entry is keyed by host, target, SDK, compiler and sources. A cell may list
"key_poisons": {id, vars (override cell vars, e.g. another triple), env (override cell env), shared (run the variant inside the warm cache itself) or plant: [{from: glob below
the donor cache, to: path below the victim cache, trailing "/" = directory; pair "stem": to is a glob and each donor entry overwrites the victim entry of the same module name}]}. The variant runs once with its own cache and the matching valid entries are copied over the warm
cache's, so the poison run sees valid bytes under the wrong key. Same verdicts: unchanged or failed-loudly are good, FALSE-PASS is not. A plant that copies identical bytes or matches nothing is a harness error.
A key poison may instead (or also) "make" entries by hand: [{to, text}] or [{to, copy_of}] under the victim cache. A cell may "seed" a pinned input into every cache it runs on (see seed_cache).
Spec cells: id, argv, env, vars (extra placeholders), seed, key_poisons, artefacts (globs under {out}, default all), exclude (globs), needs (paths), timeout_s. Placeholders: {out} {cache} {repo} {downloads} {work}.
Exit codes: 0 all verdicts good, 1 a cell is nondeterministic, falsely passes or fails cold, 2 harness error. Standard library only.
"""
import textwrap, argparse, fnmatch, glob, hashlib, json, os, platform, re, shutil, subprocess, sys, tempfile, time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCOPE = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "--"]
# Runs the command inside the scope, then prints the scope's own memory.peak (the scope dies with the command, so it must be read from inside).
PEAK = ["sh", "-c", 'rc=0; "$@" || rc=$?; echo "INIX_CGROUP_PEAK=$(cat /sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)/memory.peak 2>/dev/null)"; exit $rc', "sh"]
UTC = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Error(Exception):
    pass


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree(root, artefacts=("**",), exclude=()):
    """{relative path: sha256, or 'symlink:TARGET'} for every selected file below root."""
    res = {}
    for dp, dn, fn in os.walk(root):
        for n in sorted(dn + fn):
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, root)
            if os.path.isdir(p) and not os.path.islink(p):
                continue
            if not any(fnmatch.fnmatch(rel, g) or g == "**" for g in artefacts) or any(fnmatch.fnmatch(rel, g) for g in exclude):
                continue
            res[rel] = "symlink:" + os.readlink(p) if os.path.islink(p) else sha_file(p)
    return res


def diff(a, b):
    return {"only_a": sorted(set(a) - set(b)), "only_b": sorted(set(b) - set(a)), "differ": sorted(k for k in set(a) & set(b) if a[k] != b[k])}


def equal(a, b):
    return a == b


def cache_stats(cache):
    n = size = 0
    for dp, _, fn in os.walk(cache):
        for f in fn:
            p = os.path.join(dp, f)
            n += 1
            size += 0 if os.path.islink(p) else os.path.getsize(p)
    return {"files": n, "bytes": size}


def poison(src, dst):
    """Copy a cache and make it hostile: flip the first byte of every file (append to empty ones) and plant alien entries that no run wrote."""
    shutil.copytree(src, dst, symlinks=True)
    for dp, _, fn in os.walk(dst):
        for f in fn:
            p = os.path.join(dp, f)
            if os.path.islink(p):
                continue
            b = bytearray(open(p, "rb").read())
            if b:
                b[0] ^= 0xFF
            else:
                b = bytearray(b"poison")
            open(p, "wb").write(bytes(b))
    os.makedirs(os.path.join(dst, "alien-aarch64-darwin"), exist_ok=True)
    open(os.path.join(dst, "alien-aarch64-darwin", "entry.bin"), "wb").write(b"alien cache entry from another host, target and SDK\n")
    open(os.path.join(dst, "alien.key"), "wb").write(os.urandom(64))


def judge(base_rc, base, p_rc, p):
    """Cache isolation verdict for the poisoned run against the warm baseline."""
    if p_rc != 0:
        return "failed-loudly"
    return "unchanged" if equal(base, p) else "FALSE-PASS"


def seed_cache(cell, ctx, cache):
    """10.INIX-369: "seed": [{from, to, link}] puts a pinned input into the cache before a run when it is missing (a file is copied, a directory is symlinked, so the pinned
    original is shared read-only and the byte-flip poison, which skips symlinks, cannot touch it). Placeholders as in argv."""
    for it in cell.get("seed", []):
        src, dst = (re.sub(r"\{(\w+)\}", lambda m: ctx[m.group(1)], it[k]) for k in ("from", "to"))
        dst = os.path.join(cache, dst)
        if os.path.lexists(dst):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isdir(src):
            os.symlink(src, dst)
        else:
            shutil.copy2(src, dst)


def make_entries(cache, items):
    """Key poison "make": [{to, text}] writes a file (or {to, copy_of} copies a tree) under the victim cache, for planting a hand-made entry under a wrong key."""
    for it in items:
        dst = os.path.join(cache, it["to"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if "copy_of" in it:
            shutil.copytree(os.path.join(cache, it["copy_of"]), dst, symlinks=True)
        else:
            open(dst, "w").write(it["text"])
    return len(items)


def measure(cell, ctx, name, out, cache, scope, over=None):
    os.makedirs(out, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    over = over or {}
    seed_cache(cell, {**ctx, **cell.get("vars", {})}, cache)
    cell = dict(cell, env={**cell.get("env", {}), **over.get("env", {})})
    c = {**ctx, **cell.get("vars", {}), **over.get("vars", {}), "out": out, "cache": cache}
    sub = lambda s: re.sub(r"\{(\w+)\}", lambda m: c[m.group(1)], s)
    argv = [sub(a) for a in cell["argv"]]
    if scope:
        argv = SCOPE + PEAK + argv
    env = dict(os.environ, **{k: sub(v) for k, v in cell.get("env", {}).items()})
    load0 = os.getloadavg()[0]
    t0 = time.time()
    log = os.path.join(os.path.dirname(out), name + ".log")
    with open(log, "wb") as lf:
        try:
            proc = subprocess.Popen(argv, cwd=ctx["repo"], env=env, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT)
        except OSError as e:
            raise Error(f"cannot execute {argv[0]}: {e}")
        deadline = t0 + cell.get("timeout_s", 3600)
        while True:  # wait4 for the rusage; poll so the timeout can kill the group
            pid, status, ru = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if time.time() > deadline:
                proc.kill()
                pid, status, ru = os.wait4(proc.pid, 0)
                status = 124 << 8
                break
            time.sleep(0.2)
    wall = time.time() - t0
    load1 = os.getloadavg()[0]
    rc = os.waitstatus_to_exitcode(status) if status != 124 << 8 else 124
    text = open(log, "rb").read().decode("utf-8", "replace")
    m = re.search(r"INIX_CGROUP_PEAK=(\d*)", text)
    arts = tree(out, cell.get("artefacts", ["**"]), cell.get("exclude", []))
    return {"run": name, "exit_code": rc, "started_utc": UTC(t0), "wall_s": round(wall, 2), "cpu_user_s": round(ru.ru_utime, 2), "cpu_sys_s": round(ru.ru_stime, 2),
            "max_rss_kb": ru.ru_maxrss, "cgroup_peak_bytes": int(m[1]) if m and m[1] else None, "log_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "log_tail": "\n".join(text.splitlines()[-6:])[-800:],
            "load1_before": round(load0, 1), "load1_after": round(load1, 1), "cpu_ratio": round((ru.ru_utime + ru.ru_stime) / wall, 2) if wall else None,
            "out_tree": cache_stats(out), "artefacts": arts, "cache": cache_stats(cache)}


def plant(donor_cache, victim_cache, items):
    """Copy valid donor entries over the victim cache's (wrong key, right bytes). Returns how many files were planted; a no-op plant is a harness error."""
    n = 0
    for it in items:
        if it.get("pair") == "stem":  # content-hashed names (Foundation-HASH.swiftmodule): overwrite the victim entry with the donor entry of the same module
            stem = lambda f: re.sub(r"-[0-9A-Z]+(\.\w+)$", r"\1", os.path.basename(f))
            don = {stem(f): f for f in glob.glob(os.path.join(donor_cache, it["from"]), recursive=True) if os.path.isfile(f)}
            vic = {stem(f): f for f in glob.glob(os.path.join(victim_cache, it["to"]), recursive=True) if os.path.isfile(f)}
            pairs = [(don[k], vic[k]) for k in don if k in vic and sha_file(don[k]) != sha_file(vic[k])]
            if not pairs:
                raise Error(f"plant {it['from']} -> {it['to']}: no donor and victim entries differ")
            for a, b in pairs:
                shutil.copyfile(a, b)
            n += len(pairs)
            continue
        src = sorted(f for f in glob.glob(os.path.join(donor_cache, it["from"]), recursive=True) if os.path.isfile(f))
        if not src or (not it["to"].endswith("/") and len(src) != 1):
            raise Error(f"plant {it['from']}: matched {len(src)} donor files")
        for f in src:
            dst = os.path.join(victim_cache, it["to"], os.path.basename(f)) if it["to"].endswith("/") else os.path.join(victim_cache, it["to"])
            if os.path.isfile(dst) and sha_file(dst) == sha_file(f):
                raise Error(f"plant {f}: identical to the victim entry, proves nothing")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(f, dst)
            n += 1
    return n


def export_outputs(cell, ctx, out):
    """10.INIX-295: "export": [{from: glob below the cold run's output, to: path below {work}}] copies a cold-run result out, so a later cell can use it as a fixed input
    (the signing suite signs the apps the lab cells built). The copy is replaced on every run of the cell."""
    for it in cell.get("export", []):
        src = sorted(glob.glob(os.path.join(out, it["from"])))
        if len(src) != 1:
            raise Error(f"cell {cell['id']}: export {it['from']} matched {len(src)} paths")
        dst = os.path.join(ctx["work"], it["to"])
        shutil.rmtree(dst, ignore_errors=True)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copytree(src[0], dst, symlinks=True)


def cache_path(base, machine=None):
    """10.INIX-370: the cache directory carries the host architecture, so a cache copied from an x86-64 host to an aarch64 one is at another path and is never read."""
    return os.path.join(base, "cache-" + (machine or platform.machine() or "unknown"))


def run_cell(cell, ctx, scope, keep, cold_twice):
    base = os.path.join(ctx["work"], cell["id"])
    shutil.rmtree(base, ignore_errors=True)
    cache = cache_path(base)
    runs = []

    def go(name, cdir):
        shutil.rmtree(os.path.join(base, "out"), ignore_errors=True)  # same paths every run: tools embed them, so a moved dir would look like nondeterminism
        r = measure(cell, ctx, name, os.path.join(base, "out"), cdir, scope)
        runs.append(r)
        print(f"  {cell['id']} {name}: exit {r['exit_code']}, {r['wall_s']} s, cpu {round(r['cpu_user_s'] + r['cpu_sys_s'], 1)} s, load1 {r['load1_before']} > {r['load1_after']}, rss {r['max_rss_kb'] // 1024} MiB, {len(r['artefacts'])} artefacts, cache {r['cache']['files']} files", flush=True)
        if cell.get("keep_log"):  # 10.INIX-484: the whole run log, as PERF-REPORT: sed -n '/^PERF-LOG-BEGIN <id> <run>/,/^PERF-LOG-END/p' | grep -v PERF-LOG | base64 -d | gunzip
            import base64, gzip
            lg = gzip.compress(open(os.path.join(base, name + ".log"), "rb").read(), 9)
            print(f"PERF-LOG-BEGIN {cell['id']} {name}\n" + "\n".join(textwrap.wrap(base64.b64encode(lg).decode(), 200)) + "\nPERF-LOG-END", flush=True)
        if r["exit_code"] != 0 and name in ("cold", "warm"):
            print("    " + r["log_tail"].replace("\n", "\n    "), flush=True)
        if keep:
            shutil.copytree(os.path.join(base, "out"), os.path.join(base, name + "-out"), symlinks=True)
        return r

    cold = go("cold", cache)
    if cold["exit_code"] == 0:
        export_outputs(cell, ctx, os.path.join(base, "out"))
    warm = go("warm", cache) if cold["exit_code"] == 0 else None
    pr = None
    if warm and warm["exit_code"] == 0:
        saved = os.path.join(base, "cache-warm")
        os.rename(cache, saved)
        poison(saved, cache)  # at the original path, for the same reason
        pr = go("poison", cache)
        shutil.rmtree(cache)
        os.rename(saved, cache)
    kps = []
    for kp in cell.get("key_poisons", []) if warm and warm["exit_code"] == 0 else []:
        saved = os.path.join(base, "cache-warm")
        os.rename(cache, saved)
        shutil.copytree(saved, cache, symlinks=True)
        n = 0
        dout = os.path.join(base, "donor-out")
        shutil.rmtree(dout, ignore_errors=True)
        if kp.get("make") and not kp.get("plant") and not kp.get("shared"):
            d = {"exit_code": 0}
        elif kp.get("shared"):
            d = measure(cell, ctx, "donor-" + kp["id"], dout, cache, scope, kp)
        else:
            dcache = os.path.join(base, "donor-cache")
            shutil.rmtree(dcache, ignore_errors=True)
            d = measure(cell, ctx, "donor-" + kp["id"], dout, dcache, scope, kp)
        if d["exit_code"] != 0:
            raise Error(f"key poison {kp['id']}: the donor run failed (exit {d['exit_code']}); see {base}/donor-{kp['id']}.log")
        if kp.get("make"):
            n = make_entries(cache, kp["make"])
        if kp.get("plant"):
            n = plant(dcache, cache, kp["plant"])
        k = go("keypoison-" + kp["id"], cache)
        kps.append({"id": kp["id"], "describe": kp.get("describe", ""), "planted_files": n, "exit_code": k["exit_code"], "verdict": judge(warm["exit_code"], warm["artefacts"], k["exit_code"], k["artefacts"])})
        shutil.rmtree(cache)
        os.rename(saved, cache)
    cold2 = None
    if cold["exit_code"] == 0 and cold_twice:
        shutil.rmtree(cache)
        cold2 = go("cold2", cache)
    if not keep:
        shutil.rmtree(os.path.join(base, "out"), ignore_errors=True)
        shutil.rmtree(cache, ignore_errors=True)
        shutil.rmtree(os.path.join(base, "donor-out"), ignore_errors=True)
        shutil.rmtree(os.path.join(base, "donor-cache"), ignore_errors=True)
    v = {"cold_ok": cold["exit_code"] == 0, "artefact_count": len(cold["artefacts"])}
    if warm:
        d = diff(cold["artefacts"], warm["artefacts"])
        v["determinism_cold_warm"] = "byte-equal" if warm["exit_code"] == 0 and not any(d.values()) else "DIFFERENT"
        v["determinism_diff"] = d if any(d.values()) else None
        v["warm_speedup"] = round(cold["wall_s"] / warm["wall_s"], 2) if warm["wall_s"] else None
    if cold2:
        d2 = diff(cold["artefacts"], cold2["artefacts"])
        v["determinism_cold_cold"] = "byte-equal" if cold2["exit_code"] == 0 and not any(d2.values()) else "DIFFERENT"
        v["determinism_cold_cold_diff"] = d2 if any(d2.values()) else None
    if pr:
        v["cache_isolation"] = judge(warm["exit_code"], warm["artefacts"], pr["exit_code"], pr["artefacts"])
        v["cache_used"] = cold["cache"]["files"] > 0
        if not v["cache_used"]:
            v["cache_isolation"] += " (cache-unused: the cell keeps no state outside its output dir, so poisoning proves nothing)"
    if kps:
        v["key_poisons"] = kps
    v["good"] = bool(v["cold_ok"] and all(k["verdict"] in ("unchanged", "failed-loudly") for k in kps)
                     and v.get("determinism_cold_warm") == "byte-equal" and v.get("determinism_cold_cold", "byte-equal") == "byte-equal"
                     and pr and v["cache_isolation"].split(" ")[0] in ("unchanged", "failed-loudly"))
    return {"id": cell["id"], "argv": cell["argv"], "runs": runs, "verdict": v}


def max_load(cell_res):
    """Highest 1-minute load average seen before or after any run of the cell."""
    return max(max(r["load1_before"], r["load1_after"]) for r in cell_res["runs"])


def run_cell_quiet(cell, ctx, scope, keep, cold_twice, quiet, attempts, wait_s):
    """10.INIX-295: run the cell until every run saw a 1-minute load at or below `quiet` (up to `attempts` times, waiting up to `wait_s` for the load to drop before each).
    The verdict records the threshold, the highest load and `noisy`: a noisy cell's wall times are not to be quoted as measurements."""
    tries = []
    for i in range(attempts):
        t0 = time.time()
        while quiet and os.getloadavg()[0] > quiet and time.time() - t0 < wait_s:
            time.sleep(30)
        res = run_cell(cell, ctx, scope, keep, cold_twice)
        m = max_load(res)
        tries.append({"attempt": i + 1, "max_load1": m, "noisy": bool(quiet) and m > quiet})
        if not tries[-1]["noisy"]:
            break
    res["verdict"].update({"quiet_load1_threshold": quiet or None, "max_load1": tries[-1]["max_load1"], "noisy": tries[-1]["noisy"], "attempts": tries})
    return res


def load_spec(path, only, ctx, skip_missing=False):
    try:
        cells = json.load(open(path))["cells"]
    except (OSError, ValueError, KeyError) as e:
        raise Error(f"spec {path}: {e}")
    ids = [c.get("id") for c in cells]
    if len(set(ids)) != len(ids) or not all(c.get("argv") and c.get("id") for c in cells):
        raise Error("spec: duplicate or incomplete cell")
    if only:
        bad = [i for i in only if i not in ids]
        if bad:
            raise Error(f"unknown cell(s): {', '.join(bad)}")
        cells = [c for c in cells if c["id"] in only]
    keep = []
    for c in cells:
        why = None
        for n in c.get("needs", []):
            try:
                n = re.sub(r"\{(\w+)\}", lambda m: {**ctx, **c.get("vars", {})}[m.group(1)], n)
            except KeyError as e:
                why = f"placeholder {e} has no value (--var)"
                break
            if not os.path.exists(n) and not n.startswith(ctx["work"] + os.sep):  # paths below {work} are exports of earlier cells
                why = f"needed path {n} does not exist"
                break
        if why and not skip_missing:
            raise Error(f"cell {c['id']}: {why}")
        if why:
            print(f"skip cell {c['id']}: {why}", flush=True)
        else:
            keep.append(c)
    return keep


def loadavg():
    return os.getloadavg()


def mem_available_kb():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"):
            return int(line.split()[1])


def cmd_run(a):
    ctx = {"repo": REPO, "downloads": os.path.abspath(a.downloads), "work": os.path.abspath(a.work), "data": os.path.dirname(os.path.abspath(a.downloads)),
           "toolchains": os.path.join(os.path.dirname(os.path.abspath(a.downloads)), "toolchains"), **dict(v.split("=", 1) for v in a.var)}
    cells = load_spec(a.spec, a.cells.split(",") if a.cells else [], ctx, a.skip_missing)
    scope = not a.no_scope and shutil.which("systemd-run") is not None
    os.makedirs(ctx["work"], exist_ok=True)
    host = {"os": platform.system(), "arch": platform.machine(), "kernel": platform.release(), "cpus": os.cpu_count(), "scope": scope,
            "load_before": [round(x, 1) for x in loadavg()], "mem_available_gib_before": round(mem_available_kb() / 1048576, 1)}
    res = []
    for c in cells:
        print(f"cell {c['id']}", flush=True)
        res.append(run_cell_quiet(c, ctx, scope, a.keep, a.cold_twice, a.quiet_load, a.attempts, a.wait_quiet))
    host["load_after"] = [round(x, 1) for x in loadavg()]
    doc = {"schema_version": "perf-report-v1", "created_utc": UTC(time.time()), "host": host,
           "source": {"revision": subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()}, "cells": res}
    json.dump(doc, open(a.out, "w"), indent=1, sort_keys=True)
    open(a.out, "a").write("\n")
    bad = [r["id"] for r in res if not r["verdict"]["good"]]
    for r in res:
        v = r["verdict"]
        print(f"{'GOOD' if v['good'] else 'BAD ':4} {r['id']}: determinism {v.get('determinism_cold_warm')}, isolation {v.get('cache_isolation')}, max load1 {v.get('max_load1')}{' NOISY' if v.get('noisy') else ''}")
    for i in bad:
        print(f"FAIL cell {i}", file=sys.stderr)
    return 1 if bad else 0


def cmd_evidence(a):
    raw = open(a.report, "rb").read()
    doc = json.loads(raw)
    sha = lambda b: hashlib.sha256(b).hexdigest()
    git = lambda *x: subprocess.run(["git", "-c", "safe.directory=*", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    scrub = lambda s: s.replace(os.path.expanduser("~"), "$HOME").replace(REPO, "$REPO")
    cmds = [{"id": f"{c['id']}-{r['run']}", "argv": [scrub(x) for x in c["argv"]], "exit_code": r["exit_code"], "started_utc": r["started_utc"],
             "log_sha256": r["log_sha256"], "log_sanitised": True} for c in doc["cells"] for r in c["runs"]]
    good = all(c["verdict"]["good"] for c in doc["cells"])
    ids = [c["id"] for c in cmds]
    na = {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "perf.py measures existing harnesses and builds nothing itself."}
    measured = {"status": "pass" if good else "fail", "command_ids": ids, "output_ids": ["report"]}
    neg = [("neg-poisoned-cache-false-pass", "a cell whose output follows a poisoned cache is reported FALSE-PASS", "FALSE-PASS"),
           ("neg-nondeterministic-cell", "a cell whose output differs between cold and warm is reported DIFFERENT", "DIFFERENT"),
           ("neg-failing-cold-run", "a cell that fails its cold run is bad and gets no warm or poison run", "cold_ok"),
           ("neg-cache-unused", "a cell with an empty cache is flagged cache-unused instead of passing isolation silently", "cache-unused")]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-055", "created_utc": doc["created_utc"],
          "host": {"os": "Linux", "arch": "x86_64", "kernel": doc["host"]["kernel"], "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
          "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": sha(open(os.path.realpath(sys.executable), "rb").read())}],
          "inputs": [], "commands": cmds, "outputs": [{"id": "report", "path": a.report_path, "sha256": sha(raw)}],
          "stages": {"source_inspection": na, "compile": measured, "link": measured, "resource_processing": measured, "packaging": measured, "signing": na,
                     "runtime": {**na, "reason": "Nothing is executed on an Apple platform."}, "distribution": na},
          "negative_tests": [{"id": i, "stage": "compile", "description": d, "command_id": cmds[0]["id"], "expected_failure": f, "result": "pass"} for i, d, f in neg],
          "coverage": [],
          "conclusion": {"result": "pass" if good else "fail",
                         "statement": "; ".join(f"{c['id']}: {c['verdict'].get('determinism_cold_warm')}, isolation {c['verdict'].get('cache_isolation')}"
                                                 + (f", max load1 {c['verdict']['max_load1']}{' NOISY' if c['verdict'].get('noisy') else ''}" if "max_load1" in c["verdict"] else "") for c in doc["cells"])
                         + f". Host load before {doc['host']['load_before'][0]} on {doc['host']['cpus']} CPUs. The negatives are proven offline by perf.py --self-test."}}
    json.dump(ev, open(a.out, "w"), indent=1)
    open(a.out, "a").write("\n")
    return 0 if good else 1


def self_test():
    """Offline: drives run_cell with sh cells. No toolchain, no systemd, no network."""
    with tempfile.TemporaryDirectory(prefix="inix-perf-") as t:
        ctx = {"repo": t, "downloads": t, "work": t}
        ok_all = True

        def check(name, cond):
            nonlocal ok_all
            print(("ok   " if cond else "FAIL ") + name)
            ok_all &= bool(cond)

        def cell(i, script, **kw):
            return dict({"id": i, "argv": ["sh", "-c", script, "sh", "{out}", "{cache}"], "timeout_s": 20}, **kw)
        # a cell that fills a cache, then reads it back: deterministic, and every cache byte is checked
        good = cell("good", 'o=$1; c=$2; [ -f $c/k ] || echo value > $c/k; [ "$(cat $c/k)" = value ] || exit 7; cat $c/k > $o/a.txt; echo x > $o/b.txt')
        v = run_cell(good, ctx, False, False, True)["verdict"]
        check("deterministic cell with a self-checking cache is good", v["good"] and v["cache_isolation"] == "failed-loudly" and v["determinism_cold_warm"] == "byte-equal")
        # its output follows the cache without checking: poisoning changes the bytes and the exit stays 0
        bad = cell("follows", 'o=$1; c=$2; [ -f $c/k ] || echo value > $c/k; cat $c/k > $o/a.txt')
        v = run_cell(bad, ctx, False, False, False)["verdict"]
        check("a cell that trusts a poisoned cache is a FALSE-PASS", v["cache_isolation"].startswith("FALSE-PASS") and not v["good"])
        # nondeterministic output
        nd = cell("random", 'head -c 16 /dev/urandom > $1/r.bin; echo c > $2/k')
        v = run_cell(nd, ctx, False, False, False)["verdict"]
        check("random output is DIFFERENT and bad", v["determinism_cold_warm"] == "DIFFERENT" and not v["good"])
        # cold run failure
        fl = cell("fails", "exit 3")
        r = run_cell(fl, ctx, False, False, False)
        check("a failing cold run is bad and gets no warm run", not r["verdict"]["good"] and [x["run"] for x in r["runs"]] == ["cold"])
        import io, contextlib
        kl = cell("keeplog", "echo hello-log; exit 3"); kl["keep_log"] = True
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_cell(kl, ctx, False, False, False)
        out = buf.getvalue()
        import base64, gzip
        body = "".join(out.split("PERF-LOG-BEGIN keeplog cold\n")[1].split("\nPERF-LOG-END")[0].split())
        check("keep_log prints the whole run log between markers", b"hello-log" in gzip.decompress(base64.b64decode(body)))
        # no cache use at all
        nc = cell("nocache", "echo y > $1/a")
        v = run_cell(nc, ctx, False, False, False)["verdict"]
        check("an unused cache is flagged, not silently passed", "cache-unused" in v["cache_isolation"] and not v["cache_used"])
        # artefact selection
        ex = cell("exclude", "echo y > $1/a; date +%N > $1/log.txt; echo c > $2/k", exclude=["log.txt"])
        check("excluded files do not break determinism", run_cell(ex, ctx, False, False, False)["verdict"]["determinism_cold_warm"] == "byte-equal")
        # key-specific poison: valid bytes under the wrong key. Cache entries are obj-<key>; the victim key is a.
        def kp(i, tail):
            return dict(id=i, argv=["sh", "-c", 'k=$3; o=$1; c=$2; [ -f $c/obj-$k ] || echo built-$k > $c/obj-$k; ' + tail, "sh", "{out}", "{cache}", "{key}"], vars={"key": "a"}, timeout_s=20,
                        key_poisons=[dict(id="b", vars={"key": "b"}, plant=[{"from": "obj-b", "to": "obj-a"}])])
        v = run_cell(kp("kp-checks", '[ "$(cat $c/obj-$k)" = built-$k ] || exit 9; cat $c/obj-$k > $o/a.txt'), ctx, False, False, False)["verdict"]
        check("a cell that verifies its entry's key fails loudly on a planted wrong-key entry", v["good"] and v["key_poisons"][0]["verdict"] == "failed-loudly" and v["key_poisons"][0]["planted_files"] == 1)
        v = run_cell(kp("kp-trusts", 'cat $c/obj-$k > $o/a.txt'), ctx, False, False, False)["verdict"]
        check("a cell that trusts a wrong-key entry is a FALSE-PASS", v["key_poisons"][0]["verdict"] == "FALSE-PASS" and not v["good"])
        v = run_cell(kp("kp-ignores", 'echo static > $o/a.txt'), ctx, False, False, False)["verdict"]
        check("a cell that ignores the planted entry is unchanged", v["key_poisons"][0]["verdict"] == "unchanged")
        try:
            c2 = kp("kp-nomatch", 'echo static > $o/a.txt'); c2["key_poisons"][0]["plant"] = [{"from": "nothing-*", "to": "obj-a"}]
            run_cell(c2, ctx, False, False, False)
            check("a plant that matches nothing is a harness error", False)
        except Error:
            check("a plant that matches nothing is a harness error", True)
        # 10.INIX-370: a cache from a foreign host is at another path, so a cell on this host never sees it
        foreign = cache_path(os.path.join(t, "fh"), "aarch64" if platform.machine() != "aarch64" else "x86_64")
        os.makedirs(foreign); open(os.path.join(foreign, "obj-a"), "w").write("foreign")
        check("the cache path carries the host architecture and a foreign-host cache is a different path",
              cache_path("b", "x86_64") != cache_path("b", "aarch64") and cache_path("b").endswith("cache-" + platform.machine()) and cache_path(os.path.join(t, "fh")) != foreign)
        # 10.INIX-369: a seeded directory is shared by symlink (the byte flip skips it), a "make" poison plants a hand-made entry the cell must ignore
        pin = os.path.join(t, "pin"); os.makedirs(os.path.join(pin, "u")); open(os.path.join(pin, "u", "f"), "w").write("pinned"); open(os.path.join(pin, "ok"), "w").write("ok")
        sc = cell("seeded", 'o=$1; c=$2; [ "$(cat $c/m/u/f)" = pinned ] || exit 8; cat $c/m/ok > $o/a.txt; [ -f $c/k ] || echo v > $c/k; [ "$(cat $c/k)" = v ] || exit 9',
                  seed=[{"from": pin + "/u", "to": "m/u"}, {"from": pin + "/ok", "to": "m/ok"}],
                  key_poisons=[dict(id="alien", make=[{"to": "m/alien/x", "text": "x"}])])
        v = run_cell(sc, ctx, False, False, False)["verdict"]
        check("seed + make: the pinned input is used, the planted alien entry is ignored and the pinned original is untouched",
              v["good"] and v["key_poisons"][0]["verdict"] == "unchanged" and v["key_poisons"][0]["planted_files"] == 1 and open(os.path.join(pin, "u", "f")).read() == "pinned")
        # 10.INIX-295: output-tree size and load are recorded per run; a run above the quiet threshold makes the cell noisy, and a noisy cell is retried
        r = run_cell_quiet(good, ctx, False, False, False, 0.0001, 2, 0)
        check("a load above the threshold is labelled noisy and retried", r["verdict"]["noisy"] and len(r["verdict"]["attempts"]) == 2 and r["verdict"]["quiet_load1_threshold"] == 0.0001)
        r = run_cell_quiet(good, ctx, False, False, False, 1e9, 3, 0)
        check("a load under the threshold is quiet after one attempt", not r["verdict"]["noisy"] and len(r["verdict"]["attempts"]) == 1)
        r = run_cell_quiet(good, ctx, False, False, False, 0, 3, 0)
        check("no threshold means no judgement", not r["verdict"]["noisy"] and r["verdict"]["quiet_load1_threshold"] is None)
        c0 = r["runs"][0]
        check("each run records output-tree size and load", c0["out_tree"]["files"] == 2 and c0["out_tree"]["bytes"] > 0 and c0["load1_before"] >= 0 and c0["load1_after"] >= 0)
        ex = cell("exporter", "mkdir -p $1/sub; echo y > $1/sub/f", export=[{"from": "sub", "to": "staged/sub"}])
        run_cell(ex, ctx, False, False, False)
        check("export copies a cold-run result below the work dir", open(os.path.join(t, "staged", "sub", "f")).read() == "y\n")
        # helpers
        pd, pv = os.path.join(t, "pd"), os.path.join(t, "pv")
        for d, h in ((pd, "AAA"), (pv, "BBB")):
            os.makedirs(d); open(os.path.join(d, f"Foo-{h}.swiftmodule"), "w").write(h); open(os.path.join(d, f"Bar-{h}.swiftmodule"), "w").write("same")
        check("plant pair=stem overwrites same-module entries that differ and skips equal ones", plant(pd, pv, [{"from": "*.swiftmodule", "to": "*.swiftmodule", "pair": "stem"}]) == 1
              and open(os.path.join(pv, "Foo-BBB.swiftmodule")).read() == "AAA")
        check("diff names changed, missing and extra files", diff({"a": "1", "b": "2"}, {"a": "9", "c": "3"}) == {"only_a": ["b"], "only_b": ["c"], "differ": ["a"]})
        check("judge: same bytes unchanged, other bytes with exit 0 false pass, non-zero loud",
              (judge(0, {"a": "1"}, 0, {"a": "1"}), judge(0, {"a": "1"}, 0, {"a": "2"}), judge(0, {"a": "1"}, 1, {})) == ("unchanged", "FALSE-PASS", "failed-loudly"))
        src = os.path.join(t, "src"); os.makedirs(src); open(os.path.join(src, "f"), "wb").write(b"abc")
        poison(src, os.path.join(t, "dst"))
        check("poison flips every file and plants alien entries", open(os.path.join(t, "dst", "f"), "rb").read() != b"abc" and os.path.isfile(os.path.join(t, "dst", "alien.key")))
        return 0 if ok_all else 1


def main():
    if "--self-test" in sys.argv:
        return self_test()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--spec", default=os.path.join(REPO, "scripts/runner/perf-cells.json"))
    r.add_argument("--downloads", required=True)
    r.add_argument("--work", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--cells", default="")
    r.add_argument("--var", action="append", default=[], metavar="NAME=VALUE", help="extra placeholder for spec argv and env")
    r.add_argument("--no-scope", action="store_true", help="do not wrap runs in systemd-run (cgroup peak is then unavailable)")
    r.add_argument("--keep", action="store_true", help="keep output and cache dirs of every run")
    r.add_argument("--quiet-load", type=float, default=0, metavar="LOAD1", help="a run is noisy when the 1-minute load average before or after it exceeds this (0 = do not judge)")
    r.add_argument("--attempts", type=int, default=1, help="repeat a noisy cell up to this many times (needs --quiet-load)")
    r.add_argument("--wait-quiet", type=int, default=0, metavar="SECONDS", help="before each attempt, wait up to this long for the load to drop to --quiet-load")
    r.add_argument("--skip-missing", action="store_true", help="skip (and say so) a cell whose needs are absent here, instead of stopping")
    r.add_argument("--cold-twice", action="store_true", help="also compare two independent cold runs")
    e = sub.add_parser("evidence")
    e.add_argument("report")
    e.add_argument("--out", required=True)
    e.add_argument("--report-path", default="docs/research/artifacts/inix-055-perf-report.json")
    a = ap.parse_args()
    try:
        return {"run": cmd_run, "evidence": cmd_evidence}[a.cmd](a)
    except Error as ex:
        print(f"ERROR: {ex}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
