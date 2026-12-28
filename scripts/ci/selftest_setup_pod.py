#!/usr/bin/env python3
"""10.INIX-882: INIX_POD=1 of .github/actions/setup/setup.sh, the checks that need no registry and no network (python3 -I selftest_setup_pod.py; about a second).

A temporary folder stands in for the mounts of an `inix` toolset pod (/opt/inix/{xcode,llvm,dxroot,simroot,dxqemu}, Swift, rcodesign), with the pod's variable
names. `setup.sh pod-check` (the check `install` runs first in pod mode) must:
  ok         print the Xcode tree (the parent of the sdks folder) for the components swift, dxrun and xcodeproj
  nosim      need no SIMROOT, SIMROOT_HOME or simulator runtime files with INIX_SIMULATOR=false
  norust     refuse the components rust and tauri (their Rust toolchain is not in the pod)
  missing    name the variable of the pod that is not set (each of the required ones)
  sdks       refuse SDK paths that do not belong to one sdks folder
  files      name the file the pod lacks (a marker of the Darwin root, qemu, an LLVM tool, the version plist)
  value      `install` refuses an INIX_POD that is not 1 (or empty or 0) before it reads any other input
  launchd    imply dxrun, so its mounts are required too
"""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SETUP = os.path.join(os.path.dirname(os.path.dirname(HERE)), ".github", "actions", "setup", "setup.sh")
fails = []


def touch(path, body=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)


def pod(root):
    """The files of a pod and its variables."""
    x, llvm, sw = root + "/inix/xcode", root + "/inix/llvm/bin", root + "/swift/usr/bin"
    for p in ("MacOSX", "iPhoneOS", "iPhoneSimulator"):
        os.makedirs(f"{x}/sdks/{p}.platform/Developer/SDKs/{p}.sdk")
    for d in ("swift", "swift_static"):
        os.makedirs(f"{x}/toolchain/usr/lib/{d}")
    touch(x + "/meta/version.plist")
    for t in ("clang", "ld64.lld", "llvm-libtool-darwin", "dsymutil", "llvm-bitcode-strip"):
        touch(f"{llvm}/{t}")
    touch(sw + "/swift"); touch(root + "/rcodesign/bin/rcodesign")
    touch(root + "/inix/dxroot/.inix-dxroot", "app Xcode.app\n")
    for t in ("qemu-aarch64", "machbroker"):
        touch(f"{root}/inix/dxqemu/bin/{t}")
    touch(root + "/inix/dxqemu/lib/dxtrap.so")
    touch(root + "/inix/simroot/.inix-simroot", "runtime 27.0\n")
    os.makedirs(root + "/inix/simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot/System")
    os.makedirs(root + "/inix/simroot/Developer")
    sdk = x + "/sdks"
    return {"INIX_CLANG": llvm + "/clang", "INIX_LLVM_BIN": llvm, "INIX_SWIFT_BIN": sw, "INIX_RCODESIGN": root + "/rcodesign/bin/rcodesign",
            "INIX_SDK_MACOSX": sdk + "/MacOSX.platform/Developer/SDKs/MacOSX.sdk", "INIX_SDK_IPHONEOS": sdk + "/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk",
            "INIX_SDK_IPHONESIMULATOR": sdk + "/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk",
            "DXROOT": root + "/inix/dxroot", "QEMU": root + "/inix/dxqemu/bin/qemu-aarch64",
            "SIMROOT": root + "/inix/simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot", "SIMROOT_HOME": root + "/inix/simroot"}


def run(args, env, comps="swift dxrun xcodeproj", extra=None):
    e = {"PATH": os.environ["PATH"], "HOME": env.get("_home", "/nonexistent"), "INIX_COMPONENTS": comps,
         "INIX_POD": "1", "DXTRAP": "explicit-plugin"}
    e.update({k: v for k, v in env.items() if not k.startswith("_")})
    e.update(extra or {})
    r = subprocess.run(["sh", SETUP] + args, env=e, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def check(name, ok, why=""):
    if not ok:
        fails.append(name)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": " + why))


def check_dxrun_key(root):
    setup = root + "/.github/actions/setup/setup.sh"
    os.makedirs(os.path.dirname(setup))
    shutil.copyfile(SETUP, setup)
    touch(root + "/scripts/ci/xcode-inputs.sh", "echo test-xcode-key\n")
    touch(root + "/scripts/ci/common.sh")
    shutil.copyfile(HERE + "/linux-host.sh", root + "/scripts/ci/linux-host.sh")
    touch(root + "/scripts/xcodeproj-ingest/developer_root.sh")
    darwinuser = root + "/scripts/darwinuser"
    for rel in ("build.sh", "dxrun/start.S", "dxrun/main.c", "dxrun/dx.h"):
        touch(f"{darwinuser}/{rel}", rel + "\n")
    header = darwinuser + "/simfb/cadence.h"
    touch(header, "#define SB_WINDOWS 12\n")

    def key():
        return subprocess.check_output(["sh", setup, "dxrun-key"], text=True, timeout=10).strip()

    before = key()
    touch(header, "#define SB_WINDOWS 13\n")
    after = key()
    check("dxrun cache key changes with cadence.h",
          all(re.fullmatch(r"[0-9a-f]{32}", value) for value in (before, after)) and before != after == key())


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-setup-pod.")
    try:
        check_dxrun_key(tmp + "/repo")
        root = tmp + "/pod"; env = pod(root)
        # Keep the emulator cases independent of the host running this test.
        touch(tmp + "/x86/uname", '#!/bin/sh\ncase "$1" in -s) echo Linux;; -m) echo x86_64;; esac\n')
        env["PATH"] = tmp + "/x86" + os.pathsep + os.environ["PATH"]
        rc, out, err = run(["pod-check"], env)
        check("ok", rc == 0 and out.strip() == root + "/inix/xcode", f"rc {rc} out {out!r} err {err!r}")

        touch(tmp + "/uname", '#!/bin/sh\ncase "$1" in -s) echo Linux;; -m) echo aarch64;; esac\n')
        native = dict(env, PATH=tmp + os.pathsep + os.environ["PATH"], DXTRAP="",
                      INIX_MACHBROKER=root + "/inix/dxqemu/bin/machbroker")
        del native["QEMU"]
        rc, out, err = run(["pod-check"], native)
        check("native arm64: no QEMU or plugin", rc == 0, err)
        del native["INIX_MACHBROKER"]
        rc, out, err = run(["pod-check"], native)
        check("native arm64: still needs session broker", rc == 2 and "needs INIX_MACHBROKER" in err, err)

        e = {k: v for k, v in env.items() if k not in ("SIMROOT", "SIMROOT_HOME")}
        rc, out, err = run(["pod-check"], e, extra={"INIX_SIMULATOR": "false"})
        check("nosim: no SIMROOT needed", rc == 0, f"rc {rc} err {err!r}")
        rc, out, err = run(["pod-check"], e)
        check("nosim: SIMROOT needed with the simulator", rc == 2 and "needs SIMROOT" in err, f"rc {rc} err {err!r}")
        rc, out, err = run(["pod-check"], e, comps="swift xcodeproj")
        check("nosim: no dxrun, no SIMROOT needed", rc == 0, f"rc {rc} err {err!r}")

        for c in ("rust", "tauri", "swift rust"):
            rc, out, err = run(["pod-check"], env, comps=c)
            check("norust: " + c, rc == 2 and "not rust or tauri" in err, f"rc {rc} err {err!r}")

        for v in ("INIX_CLANG", "INIX_LLVM_BIN", "INIX_SWIFT_BIN", "INIX_SDK_MACOSX", "INIX_SDK_IPHONEOS", "INIX_SDK_IPHONESIMULATOR", "INIX_RCODESIGN", "DXROOT", "QEMU", "SIMROOT", "SIMROOT_HOME"):
            rc, out, err = run(["pod-check"], {k: x for k, x in env.items() if k != v})
            check("missing: " + v, rc == 2 and f"needs {v} from the inix toolset pod" in err, f"rc {rc} err {err!r}")
        rc, out, err = run(["pod-check"], {k: x for k, x in env.items() if k != "DXROOT"}, comps="swift xcodeproj")
        check("missing: DXROOT is not needed without dxrun", rc == 0, f"rc {rc} err {err!r}")
        rc, out, err = run(["pod-check"], {k: x for k, x in env.items() if k != "DXROOT"}, comps="launchd")
        check("launchd: implies dxrun", rc == 2 and "needs DXROOT" in err, f"rc {rc} err {err!r}")

        e = dict(env, INIX_SDK_IPHONEOS=root + "/other/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk")
        rc, out, err = run(["pod-check"], e)
        check("sdks: another sdks folder", rc == 2 and "one <sdks> folder" in err, f"rc {rc} err {err!r}")
        rc, out, err = run(["pod-check"], dict(env, INIX_SDK_MACOSX=root + "/inix/xcode/sdks/MacOSX.sdk"))
        check("sdks: not a platform path", rc == 2 and "one <sdks> folder" in err, f"rc {rc} err {err!r}")

        for rel in ("inix/dxroot/.inix-dxroot", "inix/dxqemu/bin/machbroker", "inix/dxqemu/lib/dxtrap.so", "inix/simroot/.inix-simroot", "inix/simroot/Developer",
                    "inix/llvm/bin/llvm-libtool-darwin", "inix/llvm/bin/ld64.lld", "inix/xcode/meta/version.plist", "inix/xcode/toolchain/usr/lib/swift_static", "swift/usr/bin/swift"):
            p = f"{root}/{rel}"; bak = p + ".bak"
            os.rename(p, bak)
            rc, out, err = run(["pod-check"], env)
            check("files: " + rel, rc == 2 and p in err and "missing in the pod" in err, f"rc {rc} err {err!r}")
            os.rename(bak, p)
        rc, out, err = run(["pod-check"], env)
        check("files: all back", rc == 0, f"rc {rc} err {err!r}")

        for v, want in (("2", 2), ("yes", 2)):
            rc, out, err = run(["install"], {}, extra={"INIX_POD": v})
            check("value: INIX_POD=" + v, rc == want and "INIX_POD must be 1 or empty" in err, f"rc {rc} err {err!r}")
        rc, out, err = run(["install"], {}, extra={"INIX_POD": "1"})
        check("value: INIX_POD=1 without a pod", rc == 2 and "needs INIX_CLANG from the inix toolset pod" in err, f"rc {rc} err {err!r}")
        rc, out, err = run(["install"], {}, extra={"INIX_POD": "0"})
        check("value: INIX_POD=0 is the normal mode (needs a registry user)", rc == 2 and "registry-user is empty" in err, f"rc {rc} err {err!r}")
        rc, out, err = run(["install"], env, comps="metal-wine")
        check("metal-wine: INIX_POD=1 checks REGISTRY_USER", rc == 2 and "registry-user is empty" in err, f"rc {rc} err {err!r}")

        nc_ok = tmp + "/node-cache"
        os.makedirs(nc_ok)
        inix_home = tmp + "/inix-home"
        rc, out, err = run(["dxrun-cache-dir"], env, extra={"INIX_NODE_CACHE": nc_ok, "INIX_HOME": inix_home})
        want_nc = nc_ok + "/inix-dxrun-cache"
        check("dxrun-cache: writable node cache", rc == 0 and out.strip() == want_nc and os.path.isdir(want_nc),
              f"rc {rc} out {out!r} err {err!r}")

        nc_ro = tmp + "/node-cache-not-dir"
        touch(nc_ro)
        rc, out, err = run(["dxrun-cache-dir"], env, extra={"INIX_NODE_CACHE": nc_ro, "INIX_HOME": inix_home})
        want_fb = inix_home + "/dxrun-cache"
        check("dxrun-cache: unwritable node cache falls back to INIX_HOME/dxrun-cache",
              rc == 0 and out.strip() == want_fb and os.path.isdir(want_fb),
              f"rc {rc} out {out!r} err {err!r}")

        setup_src = open(SETUP).read()
        check("dxrun-cache: setup.sh uses dxrun_cache_dir and exports DXRUN_CACHE_DIR",
              'DXRUN_CACHE_DIR=$(dxrun_cache_dir)' in setup_src
              and 'export DXRUN_CACHE_DIR' in setup_src
              and 'echo "DXRUN_CACHE_DIR=$DXRUN_CACHE_DIR"' in setup_src,
              "missing DXRUN_CACHE_DIR setup in setup.sh")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if fails:
        print(f"{len(fails)} failed: {', '.join(fails)}"); sys.exit(1)
    print("setup pod self-test passed")


main()
