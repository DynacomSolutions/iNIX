#!/usr/bin/env python3
"""mo-4zvmmv: simdevice.sh without Apple files: its input checks, the device environment, and its answer when a shader executor ends during the run.

The script runs from a copy of its folder. The compiler, the builds of the stand-ins, the executor (mtlhost), sim-launch and xcuitest_run.py are stubs, so this checks the script alone.
"""
import os, plistlib, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PARTS = ("simdevice.sh", "simrun.sh", "coresim_catalogue_watchos.json", "coresim_catalogue_xros.json", "fixtures/lshost.c", "fixtures/notifyhost.c", "fixtures/xcconfig.m", "fixtures/simfw.sh",
         "simbridge", "simfb", "iosurf", "softmtl", "uiready", "../metal-linux/runtime", "../ci/simroot-layout.sh")
CC = """#!/bin/sh
[ "$1" != --version ] || { echo "stub clang"; exit 0; }
while [ $# -gt 0 ]; do [ "$1" != -o ] || { mkdir -p "$(dirname "$2")"; printf '#!/bin/sh\\n' > "$2"; chmod +x "$2"; }; shift; done
"""
BUILD = """#!/bin/sh
for out; do :; done
echo stub > "$out"
"""
HOST = """#!/bin/sh
[ "$1" != --translate ] || { echo "$2" >> "$STUB/translated"; exit 0; }
echo "stub executor in $1"; mkfifo "$1/resp"
case "$STUB_END" in *"$(basename "$1")"*) echo "LLVM ERROR: stub" >&2; exit 134 ;; esac
exec sleep 60
"""
TOOL = """import os, sys, time
time.sleep(0.5)     # the executor that ends has ended by now
open(os.path.join(os.environ["STUB"], "tool"), "w").write("\\n".join([os.path.basename(sys.argv[0])] + sys.argv[1:] + sorted(k + "=" + v for k, v in os.environ.items() if k.startswith(("INIX_", "SIMROOT")))))
sys.exit(int(os.environ.get("STUB_RC", "0")))
"""


def write(path, text, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f: f.write(text)
    os.chmod(path, mode)


def main():
    fails = []; checks = 0
    def check(what, ok, more=""):
        nonlocal checks
        checks += 1
        if not ok: fails.append(what + (": " + more.strip()[-300:] if more else ""))
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as t:
        me = os.path.join(t, "s", os.path.basename(HERE))  # the name of the real folder here would make each file in it an input of this test (scripts/runner/run.py)
        for part in PARTS:
            a, b = os.path.join(HERE, part), os.path.normpath(os.path.join(me, part)); os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copytree(a, b) if os.path.isdir(a) else shutil.copy2(a, b)
        write(t + "/cc", CC); write(t + "/mtlhost", HOST); write(me + "/simlaunch.py", TOOL); write(me + "/xcuitest_run.py", TOOL)
        for part in ("simbridge", "simfb", "iosurf", "softmtl", "uiready"): write("%s/%s/build.sh" % (me, part), BUILD)     # the real ones need an Apple SDK
        for sdk in ("iPhoneSimulator", "WatchSimulator", "XRSimulator"):
            write("%s/sdks/%s.platform/Developer/SDKs/%s.sdk/SDKSettings.json" % (t, sdk, sdk), "{}", 0o644)
        for name, product in (("xros", "xrOS"), ("watchos", "Watch OS")):
            root = "%s/%s.simruntime/Contents/Resources/RuntimeRoot" % (t, name)
            write(root + "/System/Library/CoreServices/SystemVersion.plist", plistlib.dumps({"ProductName": product}).decode(), 0o644)
        write(t + "/xros.simruntime/Contents/Resources/RuntimeRoot/usr/share/wakeboardd.bundle/default.metallib", "", 0o644)
        write(t + "/platform/Library/Frameworks/SimulatorHID.framework/SimulatorHID", "", 0o644)
        base = {"PATH": os.environ["PATH"], "HOME": t, "TMPDIR": t, "STUB": t, "STUB_END": "", "INIX_CLANG": t + "/cc", "INIX_SDK_IPHONESIMULATOR": t + "/sdks/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk",
                "INIX_SIM_KIT": t + "/kit", "DXROOT": t, "DXRUN": t, "INIX_MACHBROKER": t, "INIX_MTLHOST": t + "/mtlhost", "VK_DRIVER_FILES": "/dev/null", "INIX_SIM_RUNTIME": t + "/xros.simruntime"}

        def run(*args, drop=(), **env):
            for f in ("tool", "translated"):
                if os.path.exists(t + "/" + f): os.unlink(t + "/" + f)
            e = {k: v for k, v in dict(base, **env).items() if k not in drop}
            p = subprocess.run(["bash", me + "/simdevice.sh", *args], env=e, capture_output=True, text=True, timeout=120)
            tool = open(t + "/tool").read().splitlines() if os.path.exists(t + "/tool") else None
            return p.returncode, p.stdout, p.stderr, tool

        rc, out, err, _ = run("--help"); check("help", rc == 0 and "INIX_SIM_RUNTIME" in out, err)
        rc, out, err, _ = run("run", "tvos", "A.app"); check("another platform is a usage error", rc == 2 and "watchos or visionos" in err, err)
        rc, out, err, _ = run("run", "visionos", "A.app", drop=("DXRUN",)); check("a missing variable is named", rc == 2 and "DXRUN" in err, err)
        rc, out, err, _ = run("run", "watchos", "A.app"); check("the runtime of the other platform is refused", rc == 2 and "not a watchos one" in err, err)
        rc, out, err, _ = run("build", "visionos"); check("build prints the folder of the stand-ins", rc == 0 and os.access(out.strip() + "/lshost", os.X_OK), err)

        rc, out, err, tool = run("run", "visionos", "--alive", "5", "A.app")
        check("run gives sim-launch its options", rc == 0 and tool and tool[:6] == ["simlaunch.py", "--springboard", "--timeout", "1800", "--alive", "5"] and tool[6] == "A.app", err)
        gpu = [l for l in tool or [] if l.startswith("INIX_JOB_ENV_com_apple_") and "INIX_SOFTMTL_GPU=" in l]
        check("each display daemon has an executor of its own", len(gpu) == 2 and len({l.split("INIX_SOFTMTL_GPU=")[1] for l in gpu}) == 2, "\n".join(gpu))
        check("the shader libraries that the runtime has are translated first", os.path.exists(t + "/translated") and open(t + "/translated").read().count("\n") == 1)
        rc, out, err, tool = run("run", "visionos", "A.app", STUB_RC="3"); check("sim-launch's exit status is kept", rc == 3, err)
        for gone, daemon in (("gpu-0", "com.apple.backboardd"), ("gpu-1", "com.apple.wakeboardd")):
            rc, out, err, tool = run("run", "visionos", "A.app", STUB_END=gone)
            check("a run whose executor %s ended fails" % gone, rc == 1 and tool is not None and "executor of %s ended during the run: LLVM ERROR: stub" % daemon in err, err)
        rc, out, err, tool = run("test", "visionos", "--work", "W", INIX_SIM_PLATFORM_DIR=t + "/platform", STUB_END="gpu-1")
        check("a test whose executor ended fails", rc == 1 and tool and tool[:3] == ["xcuitest_run.py", "--target", "visionos"] and "ended during the run" in err, err)
        ready = tool[tool.index("--uiready") + 1] if tool and "--uiready" in tool else ""
        check("a visionOS test waits for the window of its app", os.path.basename(ready) == "uiready" and os.path.exists(ready), " ".join(tool or []))
        rc, out, err, tool = run("test", "visionos", "--work", "W"); check("a test without SimulatorHID.framework is refused", rc == 2 and tool is None and "SimulatorHID" in err, err)
        rc, out, err, tool = run("test", "watchos", "--work", "W", INIX_SIM_RUNTIME=t + "/watchos.simruntime", INIX_SIM_PLATFORM_DIR=t + "/platform")
        check("a watchOS test has no such wait", rc == 0 and tool and "--uiready" not in tool, err)
        rc, out, err, tool = run("run", "watchos", "A.app", INIX_SIM_RUNTIME=t + "/watchos.simruntime")
        check("the watch needs no executor", rc == 0 and tool and not any("INIX_SOFTMTL" in l for l in tool), err)
        left = [f for f in os.listdir(t) if f.startswith("simdevice.")]; check("no temporary folder stays", not left, " ".join(left))
    for f in fails: print("FAIL " + f, file=sys.stderr)
    print("selftest_simdevice: %s (%d/%d)" % ("FAIL" if fails else "ok", checks - len(fails), checks))
    return 1 if fails else 0


if __name__ == "__main__": sys.exit(main())
