#!/usr/bin/env python3
"""4.INIX-542: dump what RenderBox does for an .icon bundle (runs on the Mac, stdlib only; the output goes to the job log).
  probe_542.py PROBE...      PROBE: names of make_icons_503.py bundles
For each probe, ictool exports the Default picture (--platform iOS --rendition Default, 1024 px, scale 1) under several RenderBox debug environments, and the text each run prints (stderr and stdout) and the
files it writes (RB_XML_RECORDER, RB_SAVE_ARCHIVES, ...) are printed between markers, long output cut at 300 KB; a PNG is printed (zlib, base64) for the runs named `png`."""
import base64, glob, os, shutil, subprocess, sys, tempfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import make_icons_503

ENVS = {  # name -> environment of the run
    "plain": {}, "tree": {"RB_PRINT_TREE": "1"}, "tasks": {"RB_PRINT_TASKS": "1", "RB_PRINT_QUEUE": "1", "RB_VERBOSE": "1"}, "xml": {"RB_XML_RECORDER": "1", "RB_XML_FLAGS": "255"},
    "cpu": {"RB_DISABLE_GPU": "1"}, "exact": {"RB_EXACT_BLUR": "1"}, "nouber": {"RB_UBER_SHADER": "0"}, "archives": {"RB_SAVE_ARCHIVES": "1"}, "interp": {"RB_PRINT_INTERPOLATORS": "1", "RB_PRINT_SYMBOLS": "1"},
}

def find_ictool():
    dev = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True).stdout.strip()
    for c in (os.path.join(dev, "..", "Applications", "Icon Composer.app", "Contents", "Executables", "ictool"), os.path.join(dev, "usr", "bin", "ictool")):
        if os.path.exists(c): return os.path.normpath(c)
    r = subprocess.run(["xcrun", "--find", "ictool"], capture_output=True, text=True).stdout.strip()
    print("ictool search:", dev, "->", r or "none"); return r or "ictool"

def run(name, env, bundle, work, ic, extra=(), rendition="Default"):
    tag = os.path.basename(os.path.dirname(bundle)) + "-" + name; out = os.path.join(work, f"{tag}.png"); wd = os.path.join(work, f"cwd-{tag}"); os.makedirs(wd)
    e = {**os.environ, **env, "RB_XML_RESOURCE_PATH": wd, "RB_REDIRECT_OUTPUT": ""}; e = {k: v for k, v in e.items() if v != "" or k.startswith("RB_") is False}
    new = b"--export-image" in subprocess.run([ic], capture_output=True).stdout + subprocess.run([ic], capture_output=True).stderr  # Xcode 27's ictool; Xcode 26.0 has `--export-preview platform appearance w h scale png`
    cmd = [ic, bundle, "--export-image", "--output-file", out, "--platform", "iOS", "--rendition", rendition, *extra, "--width", "1024", "--height", "1024", "--scale", "1"] if new else [ic, bundle, "--export-preview", "iOS", "Light", "1024", "1024", "1", out]
    r = subprocess.run(cmd, capture_output=True, env=e, cwd=wd, timeout=300)
    return r, out, wd

def chunked(label, data):
    """zlib + base64 in lines of 3000 characters (the runner's log drops very long lines)."""
    z = base64.b64encode(zlib.compress(data, 9)).decode(); n = (len(z) + 2999) // 3000
    for k in range(n): print("B64", label, k, n, z[k * 3000:(k + 1) * 3000])

def actool_trees(probes):
    """The render of the car's flattened pictures happens in actool's agent (an XPC service started by launchd), which does not inherit this shell's environment: set RenderBox's debug variables in the user's launchd
    environment (launchctl setenv), compile each bundle with actool like the icon503 job and print what the agent wrote."""
    t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p")); log = os.path.join(t, "rb"); os.makedirs(log)
    envs = {"RB_PRINT_TREE": "1", "RB_REDIRECT_OUTPUT": os.path.join(log, "out.txt"), "RB_XML_RECORDER": "1", "RB_XML_FLAGS": "255", "RB_XML_RESOURCE_PATH": log, "RB_PRINT_TASKS": "1"}
    for k, v in envs.items(): subprocess.run(["launchctl", "setenv", k, v])
    penv = {**os.environ, **envs, **{"SIMCTL_CHILD_" + k: v for k, v in envs.items()}}  # Xcode 26.0 renders in AssetCatalogSimulatorAgent inside the simulator runtime: simctl passes SIMCTL_CHILD_* on
    subprocess.run(["killall", "AssetCatalogAgent", "AssetCatalogSimulatorAgent", "IconServicesAgent"], capture_output=True)
    try:
        for pr in probes:
            out = os.path.join(t, "o-" + pr); os.makedirs(out); open(os.path.join(log, "out.txt"), "w").close()
            r = subprocess.run(["xcrun", "actool", "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--target-device", "ipad", "--app-icon", "AppIcon",
                                "--output-format", "human-readable-text", "--output-partial-info-plist", os.path.join(out, "p.plist"), os.path.join(t, "p", pr, "AppIcon.icon")], capture_output=True, text=True, env=penv)
            print(f"=====ACTOOL {pr} rc={r.returncode} car={os.path.exists(os.path.join(out, 'Assets.car'))}"); print(r.stderr[-1500:]); print(r.stdout[-800:])
            for f in sorted(glob.glob(os.path.join(log, "**", "*"), recursive=True)):
                if os.path.isfile(f):
                    d = open(f, "rb").read(); print(f"--- file {os.path.relpath(f, log)} ({len(d)} bytes)"); print(d[:400000].decode("utf-8", "replace"))
            sys.stdout.flush()
    finally:
        for k in envs: subprocess.run(["launchctl", "unsetenv", k])

def variants(probes):
    """Xcode 27's ictool only: the display list and the picture per --design-generation (26, 27) and rendition, since actool's pictures match the generation 26 look in places (4.INIX-509)."""
    ic = find_ictool(); t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p"))
    for pr in probes:
        bundle = os.path.join(t, "p", pr, "AppIcon.icon")
        for gen in ("26", "27"):
            for rend in ("Default", "Dark", "TintedLight"):
                r, out, wd = run(f"gen{gen}-{rend}", {"RB_PRINT_TREE": "1"}, bundle, t, ic, ("--design-generation", gen), rend)
                print(f"=====RUN {pr} gen{gen} {rend} rc={r.returncode} png={os.path.exists(out) and os.path.getsize(out)}")
                if r.stderr: print(f"--- stderr ({len(r.stderr)} bytes)"); print(r.stderr[:300000].decode("utf-8", "replace"))
                if os.path.exists(out): chunked(f"png gen{gen}-{rend}", open(out, "rb").read())
                sys.stdout.flush()

def hw_filter():
    """Hardware linear filtering of the GPU the runner exposes (probe_542_filter.swift): the weight a bilinear sample gives the second of two texels as a function of the fractional position."""
    t = tempfile.mkdtemp(); exe = os.path.join(t, "filter")
    r = subprocess.run(["xcrun", "swiftc", "-O", os.path.join(HERE, "probe_542_filter.swift"), "-o", exe], capture_output=True, text=True); print("swiftc", r.returncode, r.stderr[-3000:])
    r = subprocess.run([exe], capture_output=True, text=True); print(r.stdout[-600000:]); print(r.stderr[-3000:])

def variants(probes):
    """Xcode 27's ictool only: the display list and the picture per --design-generation (26, 27) and rendition, since actool's pictures match the generation 26 look in places (4.INIX-509)."""
    ic = find_ictool(); t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p"))
    for pr in probes:
        bundle = os.path.join(t, "p", pr, "AppIcon.icon")
        for gen in ("26", "27"):
            for rend in ("Default", "Dark", "TintedLight"):
                r, out, wd = run(f"gen{gen}-{rend}", {"RB_PRINT_TREE": "1"}, bundle, t, ic, ("--design-generation", gen), rend)
                print(f"=====RUN {pr} gen{gen} {rend} rc={r.returncode} png={os.path.exists(out) and os.path.getsize(out)}")
                if r.stderr: print(f"--- stderr ({len(r.stderr)} bytes)"); print(r.stderr[:300000].decode("utf-8", "replace"))
                if os.path.exists(out): chunked(f"png gen{gen}-{rend}", open(out, "rb").read())
                sys.stdout.flush()

def agents(probes):
    """4.INIX-558: which process renders the car's pictures and with which environment. actool is started in the background while this samples the process list (ps with environment) and the simulator devices;
    then the same with RenderBox's debug variables set where the agent can see them: in the launchd of the simulator (simctl spawn DEVICE launchctl setenv) and in the user's launchd; output goes to files (RB_REDIRECT_OUTPUT)."""
    import time
    t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p")); log = os.path.join(t, "rb"); os.makedirs(log)
    def sh(cmd, n=6000):
        r = subprocess.run(cmd, capture_output=True, text=True, shell=isinstance(cmd, str)); print("$", cmd if isinstance(cmd, str) else " ".join(cmd)); print((r.stdout + r.stderr)[-n:]); sys.stdout.flush()
    sh("xcrun simctl list devices | head -40"); sh("xcrun simctl list runtimes | head")
    for pr in probes:
        for variant in ("plain", "simenv", "hostenv"):
            out = os.path.join(t, f"o-{pr}-{variant}"); os.makedirs(out); f = os.path.join(log, f"{variant}.txt"); open(f, "w").close()
            envs = {"RB_PRINT_TREE": "1", "RB_REDIRECT_OUTPUT": f, "RB_PRINT_TASKS": "1"}
            if variant == "simenv":
                devs = subprocess.run("xcrun simctl list devices booted", shell=True, capture_output=True, text=True).stdout
                print("booted:", devs)
                for k, v in envs.items(): sh(["xcrun", "simctl", "spawn", "booted", "launchctl", "setenv", k, v])
            if variant == "hostenv":
                for k, v in envs.items(): subprocess.run(["launchctl", "setenv", k, v])
                subprocess.run(["killall", "AssetCatalogAgent", "AssetCatalogSimulatorAgent"], capture_output=True)
            p = subprocess.Popen(["xcrun", "actool", "--compile", out, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--app-icon", "AppIcon",
                                  "--output-format", "human-readable-text", "--output-partial-info-plist", os.path.join(out, "p.plist"), os.path.join(t, "p", pr, "AppIcon.icon")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            seen = set(); t0 = time.time()
            while p.poll() is None and time.time() - t0 < 300:
                r = subprocess.run("ps -axwwE -o pid,ppid,command | grep -i 'AssetCatalog\\|IconServ\\|ictool\\|launchd_sim\\|CoreSimulator' | grep -v grep", shell=True, capture_output=True, text=True).stdout
                for line in r.splitlines():
                    key = line.split()[0] if line.split() else line
                    if key not in seen: seen.add(key); print(f"[{variant} {time.time() - t0:.1f}s]", line[:2500])
                time.sleep(0.3)
            o, e = p.communicate(); print(f"=====AGENTS {pr} {variant} rc={p.returncode} car={os.path.exists(os.path.join(out, 'Assets.car'))}"); print(e[-800:])
            d = open(f, "rb").read(); print(f"--- redirect file {variant} ({len(d)} bytes)"); print(d[:200000].decode("utf-8", "replace"))
            sys.stdout.flush()
    for k in ("RB_PRINT_TREE", "RB_REDIRECT_OUTPUT", "RB_PRINT_TASKS"): subprocess.run(["launchctl", "unsetenv", k])

WRAPPER_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
int main(int c, char **v) {
  FILE *f = fopen(LOG, "a"); if (f) { fprintf(f, "wrapper started: %s (%d args)\n", v[0], c); for (int i = 1; i < c && i < 4; i++) fprintf(f, "  arg %s\n", v[i]); fclose(f); }
  setenv("RB_PRINT_TREE", "1", 1); setenv("RB_REDIRECT_OUTPUT", OUT, 1); setenv("RB_PRINT_TASKS", "1", 1);
  execv(REAL, v); perror("execv"); return 127;
}
"""

def shadow(dev, rel, wrapper, dest):
    """A directory tree like `dev` made of symlinks, except the file `rel`, which is the compiled wrapper: actool starts its agent from DEVELOPER_DIR/rel, and the agent's own environment is built by actool (RB_* is dropped)."""
    parts = rel.split("/"); src, dst = dev, dest
    for i, part in enumerate(parts):
        os.makedirs(dst, exist_ok=True)
        for e in os.listdir(src):
            if e != part: os.symlink(os.path.join(src, e), os.path.join(dst, e))
        src, dst = os.path.join(src, part), os.path.join(dst, part)
    shutil.copy(wrapper, dst)

def shim(probes):
    """4.INIX-558: capture RenderBox's tree inside the agent that renders the car: DEVELOPER_DIR points at a shadow of the Xcode developer directory in which the agent is a small wrapper that sets RB_* and execs the real agent."""
    import time
    t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p")); dev = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True).stdout.strip(); print("developer dir", dev)
    for rel in ("Library/Xcode/Agents/AssetCatalogAgent-AssetRuntime", "Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Overlays/AssetCatalogSimulatorAgent"):
        real = os.path.join(dev, rel)
        if not os.path.exists(real): print("no", rel); continue
        log = os.path.join(t, "wrapper.log"); out = os.path.join(t, "rb.txt"); open(out, "w").close(); open(log, "w").close()
        c = os.path.join(t, "wrap.c"); open(c, "w").write(WRAPPER_C); w = os.path.join(t, "wrap")
        r = subprocess.run(["xcrun", "clang", "-O1", f'-DLOG="{log}"', f'-DOUT="{out}"', f'-DREAL="{real}"', c, "-o", w], capture_output=True, text=True); print("clang", r.returncode, r.stderr[-1000:])
        sd = os.path.join(t, "Dev-" + str(abs(hash(rel)) % 1000)); shadow(dev, rel, w, sd)
        for pr in probes:
            o = os.path.join(t, "o-" + pr + str(abs(hash(rel)) % 1000)); os.makedirs(o)
            env = {**os.environ, "DEVELOPER_DIR": sd}
            p = subprocess.Popen([os.path.join(sd, "usr/bin/actool"), "--compile", o, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--app-icon", "AppIcon",
                                  "--output-format", "human-readable-text", "--output-partial-info-plist", os.path.join(o, "p.plist"), os.path.join(t, "p", pr, "AppIcon.icon")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            t0 = time.time(); seen = set()
            while p.poll() is None and time.time() - t0 < 300:
                for line in subprocess.run("ps -axww -o pid,ppid,command | grep -i 'AssetCatalog' | grep -v grep", shell=True, capture_output=True, text=True).stdout.splitlines():
                    k = line.split()[0]
                    if k not in seen: seen.add(k); print("[ps]", line[:400])
                time.sleep(0.3)
            so, se = p.communicate(); print(f"=====SHIM {rel} {pr} rc={p.returncode} car={os.path.exists(os.path.join(o, 'Assets.car'))}"); print(se[-1500:]); print(so[-500:])
            print("--- wrapper.log"); print(open(log).read()[-3000:]); d = open(out, "rb").read(); print(f"--- rb output ({len(d)} bytes)"); print(d[:400000].decode("utf-8", "replace"))
            sys.stdout.flush()

def discovery():
    """What the path of the render agent depends on (4.INIX-563b): the real path of actool, its dependencies, the executable path and parent of ibtoold and the agent while actool runs."""
    import time
    dev = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True).stdout.strip(); a = os.path.join(dev, "usr", "bin", "actool")
    for cmd in (f"ls -l '{a}'; python3 -c \"import os;print(os.path.realpath('{a}'))\"", f"file '{a}'; otool -L \"$(python3 -c \\\"import os;print(os.path.realpath('{a}'))\\\")\" | head -30", f"df -h '{dev}' /tmp | cat", f"du -sk '{dev}/..' | cat"):
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True); print("$", cmd); print((r.stdout + r.stderr)[-3000:])
    t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p")); o = os.path.join(t, "o"); os.makedirs(o)
    p = subprocess.Popen([a, "--compile", o, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--app-icon", "AppIcon", "--output-format", "human-readable-text", "--output-partial-info-plist", os.path.join(o, "p.plist"), os.path.join(t, "p", "sq-base", "AppIcon.icon")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    seen = set(); t0 = time.time()
    while p.poll() is None and time.time() - t0 < 300:
        for line in subprocess.run("ps -axww -o pid,ppid,comm | grep -i 'ibtoold\\|AssetCatalog\\|actool\\|ictool' | grep -v grep", shell=True, capture_output=True, text=True).stdout.splitlines():
            k = line.split()[0]
            if k not in seen:
                seen.add(k); print("[ps]", line[:400])
                r = subprocess.run(f"lsof -p {k} 2>/dev/null | grep -i 'txt\\|cwd' | head -12", shell=True, capture_output=True, text=True); print(r.stdout[-1500:])
        time.sleep(0.2)
    p.communicate(); sys.stdout.flush()

def copied(probes):
    """4.INIX-563: a full copy of Xcode.app (ditto keeps the signatures) in the job's temp directory, DEVELOPER_DIR pointing at it, so that ibtoold, which resolves the agent from its own bundle path, starts the agent from a path we control;
    the agent is replaced there by a wrapper that sets RB_* and execs the renamed original. The copy is removed at the end."""
    import time
    discovery()
    tmp = os.environ.get("RUNNER_TEMP") or tempfile.gettempdir(); dev = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True).stdout.strip(); app = os.path.normpath(os.path.join(dev, "..", ".."))
    st = shutil.disk_usage(tmp); size = int(subprocess.run(["du", "-sk", app], capture_output=True, text=True).stdout.split()[0]) * 1024
    print(f"app {app} size {size / 2**30:.1f} GiB, free in {tmp}: {st.free / 2**30:.1f} GiB"); sys.stdout.flush()
    if st.free < size * 1.3: print("not enough space for a full copy"); return
    work = tempfile.mkdtemp(dir=tmp); cp = os.path.join(work, "Xcode.app")
    try:
        t0 = time.time()
        try: r = subprocess.run(["ditto", app, cp], capture_output=True, text=True, timeout=3000); print("ditto", r.returncode, r.stderr[-500:], f"{time.time() - t0:.0f}s"); sys.stdout.flush()
        except subprocess.TimeoutExpired:
            du = subprocess.run(["du", "-sk", cp], capture_output=True, text=True).stdout.split()[:1]; print(f"ditto timed out after 3000 s, copied {du} KiB of {size // 1024} KiB (the first run, 40989980178, was cancelled by the 90 minute job limit in this step)"); return
        cdev = os.path.join(cp, "Contents", "Developer"); t = tempfile.mkdtemp(dir=work); make_icons_503.write(os.path.join(t, "p"))
        for rel in ("Library/Xcode/Agents/AssetCatalogAgent-AssetRuntime", "Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Overlays/AssetCatalogSimulatorAgent"):
            real = os.path.join(cdev, rel)
            if not os.path.exists(real): print("no", rel); continue
            print(subprocess.run(["codesign", "-dvv", real], capture_output=True, text=True).stderr[-700:])
            os.rename(real, real + ".real"); log = os.path.join(t, "wrapper.log"); out = os.path.join(t, "rb.txt"); open(out, "w").close(); open(log, "w").close()
            c = os.path.join(t, "wrap.c"); open(c, "w").write(WRAPPER_C)
            r = subprocess.run(["xcrun", "clang", "-O1", f'-DLOG="{log}"', f'-DOUT="{out}"', f'-DREAL="{real}.real"', c, "-o", real], capture_output=True, text=True); print("clang", r.returncode, r.stderr[-500:])
            subprocess.run(["codesign", "-f", "-s", "-", real], capture_output=True)
            for pr in probes:
                o = os.path.join(t, "o-" + pr + str(abs(hash(rel)) % 1000)); os.makedirs(o)
                env = {**os.environ, "DEVELOPER_DIR": cdev}
                p = subprocess.Popen([os.path.join(cdev, "usr/bin/actool"), "--compile", o, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--app-icon", "AppIcon",
                                      "--output-format", "human-readable-text", "--output-partial-info-plist", os.path.join(o, "p.plist"), os.path.join(t, "p", pr, "AppIcon.icon")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
                t1 = time.time(); seen = set()
                while p.poll() is None and time.time() - t1 < 600:
                    for line in subprocess.run("ps -axww -o pid,ppid,command | grep -i 'AssetCatalog\\|ibtoold' | grep -v grep", shell=True, capture_output=True, text=True).stdout.splitlines():
                        k = line.split()[0]
                        if k not in seen: seen.add(k); print("[ps]", line[:300])
                    time.sleep(0.3)
                so, se = p.communicate(); print(f"=====COPY {rel} {pr} rc={p.returncode} car={os.path.exists(os.path.join(o, 'Assets.car'))}"); print(se[-1500:])
                print("--- wrapper.log"); print(open(log).read()[-3000:]); d = open(out, "rb").read(); print(f"--- rb output ({len(d)} bytes)"); print(d[:600000].decode("utf-8", "replace")); sys.stdout.flush()
            os.remove(real); os.rename(real + ".real", real)
    finally:
        shutil.rmtree(work, True); print("copy removed", not os.path.exists(work))

def partial(probes):
    """4.INIX-563c: the partial copy. discover (runs 41064041323, 41064047006) showed: actool starts ibtoold, ibtoold starts the render agent, all from the real path of the running binary (a symlinked directory resolves to the real path). So the
    tree built here has REAL COPIES (cp keeps the embedded signatures) of usr/bin/actool, usr/bin/ibtoold and a wrapper in place of the agent, and symlinks for everything else (frameworks load through @rpath relative to the copy of ibtoold). Total
    size under 1 MB. DEVELOPER_DIR points into it. Every wait is bounded; the processes started are killed by PID at the end."""
    import time, signal
    dev = subprocess.run(["xcode-select", "-p"], capture_output=True, text=True).stdout.strip(); app = os.path.normpath(os.path.join(dev, "..", ".."))
    work = tempfile.mkdtemp(dir=os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()); t = os.path.join(work, "t"); make_icons_503.write(os.path.join(t, "p"))
    agents = ("Contents/Developer/Library/Xcode/Agents/AssetCatalogAgent-AssetRuntime", "Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/Library/Xcode/Overlays/AssetCatalogSimulatorAgent")
    real_files = ["Contents/Developer/usr/bin/actool", "Contents/Developer/usr/bin/ibtoold"]
    def tree(root, replace):
        for rel in replace:
            parts = rel.split("/"); src, dst = app, root
            for i, part in enumerate(parts):
                os.makedirs(dst, exist_ok=True)
                for e in os.listdir(src):
                    d = os.path.join(dst, e)
                    if e != part and not os.path.lexists(d): os.symlink(os.path.join(src, e), d)
                src, dst = os.path.join(src, part), os.path.join(dst, part)
    log = os.path.join(work, "wrapper.log"); out = os.path.join(work, "rb.txt"); pids = []
    try:
        for ag in agents:
            if not os.path.exists(os.path.join(app, ag)): print("no agent", ag); continue
            root = os.path.join(work, "Xcode-" + str(abs(hash(ag)) % 1000) + ".app"); tree(root, real_files + [ag])
            for rel in real_files + [ag]:  # tree() links every entry but the one it is working on, so earlier targets can be links: never write through a link into the real Xcode
                if os.path.islink(os.path.join(root, rel)): os.unlink(os.path.join(root, rel))
            for rel in real_files: shutil.copy2(os.path.join(app, rel), os.path.join(root, rel))
            open(log, "w").close(); open(out, "w").close(); c = os.path.join(work, "wrap.c"); open(c, "w").write(WRAPPER_C)
            assert not os.path.islink(os.path.join(root, ag))
            r = subprocess.run(["xcrun", "clang", "-O1", f'-DLOG="{log}"', f'-DOUT="{out}"', f'-DREAL="{os.path.join(app, ag)}"', c, "-o", os.path.join(root, ag)], capture_output=True, text=True, timeout=300); print("clang", r.returncode, r.stderr[-300:])
            cdev = os.path.join(root, "Contents", "Developer"); print("tree", root, "copied", [os.path.getsize(os.path.join(root, f)) for f in real_files])
            for rel in real_files: print(subprocess.run(["codesign", "-dv", os.path.join(root, rel)], capture_output=True, text=True, timeout=60).stderr[-300:])
            for pr in probes:
                o = os.path.join(work, "o-" + pr + str(abs(hash(ag)) % 1000)); os.makedirs(o)
                p = subprocess.Popen([os.path.join(cdev, "usr/bin/actool"), "--compile", o, "--platform", "iphoneos", "--minimum-deployment-target", "26.0", "--target-device", "iphone", "--app-icon", "AppIcon", "--output-format", "human-readable-text",
                                      "--output-partial-info-plist", os.path.join(o, "p.plist"), os.path.join(t, "p", pr, "AppIcon.icon")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "DEVELOPER_DIR": cdev}, start_new_session=True)
                pids.append(p.pid); t1 = time.time(); seen = set()
                while p.poll() is None and time.time() - t1 < 600:
                    for line in subprocess.run("ps -axww -o pid,ppid,command | grep -i 'AssetCatalog\\|ibtoold\\|/actool' | grep -v grep", shell=True, capture_output=True, text=True, timeout=30).stdout.splitlines():
                        k = line.split()[0]
                        if k not in seen: seen.add(k); print("[ps]", line[:300])
                    time.sleep(0.3)
                if p.poll() is None:
                    print("actool still running after 600 s: killing", p.pid); os.killpg(p.pid, signal.SIGKILL)
                so, se = p.communicate(timeout=60); print(f"=====PARTIAL {ag} {pr} rc={p.returncode} car={os.path.exists(os.path.join(o, 'Assets.car'))}"); print(se[-1500:])
                print("--- wrapper.log"); print(open(log).read()[-3000:]); d = open(out, "rb").read(); print(f"--- rb output ({len(d)} bytes)"); print(d[:600000].decode("utf-8", "replace")); sys.stdout.flush()
    finally:
        for pid in pids:
            try: os.killpg(pid, signal.SIGKILL)
            except OSError: pass
        shutil.rmtree(work, True); print("work removed", not os.path.exists(work))

def main(probes):
    if probes[:1] == ["actool"]: return actool_trees(probes[1:])
    if probes[:1] == ["variants"]: return variants(probes[1:])
    if probes[:1] == ["agents"]: return agents(probes[1:])
    if probes[:1] == ["shim"]: return shim(probes[1:])
    if probes[:1] == ["copy"]: return copied(probes[1:])
    if probes[:1] == ["discover"]: return discovery()
    if probes[:1] == ["partial"]: return partial(probes[1:])
    if probes[:1] == ["filter"]: return hw_filter()
    if probes[:1] == ["variants"]: return variants(probes[1:])
    if probes[:1] == ["agents"]: return agents(probes[1:])
    if probes[:1] == ["shim"]: return shim(probes[1:])
    if probes[:1] == ["copy"]: return copied(probes[1:])
    if probes[:1] == ["discover"]: return discovery()
    if probes[:1] == ["partial"]: return partial(probes[1:])
    ic = find_ictool(); t = tempfile.mkdtemp(); make_icons_503.write(os.path.join(t, "p"))
    for pr in probes:
        bundle = os.path.join(t, "p", pr, "AppIcon.icon")
        for name, env in ENVS.items():
            r, out, wd = run(name, env, bundle, t, ic)
            print(f"=====RUN {pr} {name} rc={r.returncode} png={os.path.exists(out) and os.path.getsize(out)}")
            for label, b in (("stderr", r.stderr), ("stdout", r.stdout)):
                if b: print(f"--- {label} ({len(b)} bytes)"); print(b[:300000].decode("utf-8", "replace"))
            for f in sorted(glob.glob(os.path.join(wd, "**", "*"), recursive=True)):
                if os.path.isfile(f):
                    d = open(f, "rb").read(); print(f"--- file {os.path.relpath(f, wd)} ({len(d)} bytes)")
                    if f.endswith((".xml", ".txt", ".json", ".plist", ".log")): print(d[:300000].decode("utf-8", "replace"))
                    else: chunked("b64 " + f, d[:3000000])
            if os.path.exists(out) and name in ("plain", "cpu", "exact", "nouber"): chunked("png " + name, open(out, "rb").read())
            sys.stdout.flush()

if __name__ == "__main__": main(sys.argv[1:]) if len(sys.argv) > 1 else sys.exit(__doc__)
