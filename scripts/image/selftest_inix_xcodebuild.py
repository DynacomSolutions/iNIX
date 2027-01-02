#!/usr/bin/env python3
"""mo-v3vqcw: offline test of scripts/image (python3 -I selftest_inix_xcodebuild.py [--image]). No network, no Apple file, no container runtime.

A toy root in the layout of `inix pull` (empty SDK folders, small plists made here) and toy tools stand in for the real ones:
  usage      a usage error comes before the missing root
  root       a missing root, and each missing part of a root, gives one message that names `inix pull` (component sdks), exit 64, and no cache folder
  assembly   the wrapper makes the SDK bundle, its copy and the developer folder, and inix_xcodebuild.py gets every variable that its tools() reads
  cache      a second run makes nothing again; another SDK, image or tool path has another folder; a run that stopped half-way is repaired
  parallel   containers that start at the same time make the folder once
  platforms  a root with some of the tvOS, visionOS and watchOS SDKs works without them; with all six they are there
  build.sh   its arguments, the BuildKit command line and the digest line, with a toy buildctl
  smoke.sh   one run names every failure, with toy tools
--image: only the assembly, with the tools that the environment names (the smoke test of the image).
"""
import json, os, plistlib, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
BASE = ("MacOSX", "iPhoneOS", "iPhoneSimulator")
EXTRA = ("AppleTVOS", "AppleTVSimulator", "XROS", "XRSimulator", "WatchOS", "WatchSimulator")
ARGS = ["-project", "P.xcodeproj", "-scheme", "S", "-destination", "generic/platform=iOS", "build"]
NEED = ("INIX_SWBUILD", "INIX_SWIFT_BUILD", "INIX_SWIFT_BIN", "INIX_DEVELOPER_DIR", "INIX_XCODEPROJ_SDKS", "INIX_RCODESIGN", "INIX_LLVM_BIN",
        "INIX_VIRAPTOR_ACTOOL", "INIX_XCODE_VERSION_PLIST")
n = 0


def ok(cond, what):
    global n
    if not cond: sys.exit("FAIL " + what)
    n += 1


def touch(path, body="", mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f: f.write(body)
    os.chmod(path, mode)


def platform(root, p, version="27.0"):
    d = f"{root}/xcode-inputs/sdks/{p}.platform"; sdks = d + "/Developer/SDKs"
    os.makedirs(f"{sdks}/{p}{version}.sdk"); os.symlink(f"{p}{version}.sdk", f"{sdks}/{p}.sdk")
    json.dump({"CanonicalName": p.lower() + version, "Version": version, "DefaultDeploymentTarget": version}, open(f"{sdks}/{p}{version}.sdk/SDKSettings.json", "w"))
    plistlib.dump({"Name": p.lower(), "DefaultProperties": {}, "AdditionalInfo": {}}, open(d + "/Info.plist", "wb"))


def make_root(root, platforms=BASE):
    for p in platforms: platform(root, p)
    x = root + "/xcode-inputs"
    os.makedirs(x + "/toolchain/usr/lib/clang/21/lib/darwin")
    for d in ("swift", "swift_static"):
        os.makedirs(f"{x}/toolchain/usr/lib/{d}/iphoneos"); os.symlink("../clang/21", f"{x}/toolchain/usr/lib/{d}/clang")
    os.makedirs(x + "/meta"); plistlib.dump({"CFBundleShortVersionString": "27.1", "ProductBuildVersion": "27B1"}, open(x + "/meta/version.plist", "wb"))


def toy_tools(t):
    for f in ("swift/usr/bin/swift", "swift-build/swbuild", "swift-build/swift-build", "bin/rcodesign", "bin/OpenAppleMacrosServer",
              "llvm/bin/clang", "llvm/bin/ld64.lld", "llvm/bin/llvm-libtool-darwin", "llvm/bin/dsymutil", "llvm/bin/llvm-bitcode-strip"): touch(f"{t}/{f}", "#!/bin/sh\n")
    touch(t + "/swift/usr/lib/clang/21/include/stddef.h")
    return {"INIX_SWIFT_BIN": t + "/swift/usr/bin", "INIX_LLVM_BIN": t + "/llvm/bin", "INIX_RCODESIGN": t + "/bin/rcodesign", "INIX_OPENAPPLEMACROS": t + "/bin/OpenAppleMacrosServer",
            "INIX_SWBUILD": t + "/swift-build/swbuild", "INIX_SWIFT_BUILD": t + "/swift-build/swift-build"}


def checkout(t):
    """A copy of the scripts whose inix_xcodebuild.py prints its environment in place of a build (--check-args stays real)."""
    r = t + "/repo"
    for d in ("scripts/image", "scripts/swiftbuild", "scripts/assets", "scripts/l10n", "scripts/ib", "scripts/metal-wine", "scripts/signing", "scripts/appletools"):
        shutil.copytree(f"{REPO}/{d}", f"{r}/{d}", ignore=shutil.ignore_patterns("fixtures", "__pycache__"))
    for f in ("scripts/ci/linux-host.sh", "scripts/ci/darwin_bundle.py", "scripts/ci/darwin-ld64-trampoline.sh", ".github/actions/setup/swift_librarian.py", "scripts/xcodeproj-ingest/developer_root.sh"):
        os.makedirs(os.path.dirname(f"{r}/{f}"), exist_ok=True); shutil.copy(f"{REPO}/{f}", f"{r}/{f}")
    real = f"{REPO}/scripts/xcodeproj-ingest/inix_xcodebuild.py"
    touch(r + "/scripts/xcodeproj-ingest/inix_xcodebuild.py", "import json, os, sys\n"
          f"if sys.argv[1] == '--check-args': os.execv(sys.executable, [sys.executable, '-I', {real!r}] + sys.argv[1:])\n"
          "print(json.dumps({'env': dict(os.environ), 'argv': sys.argv[1:]}))\n")
    return r


def env_of(tools, root, cache, **more):
    e = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "INIX_ROOT": root, "INIX_CACHE_DIR": cache}
    e.update(tools); e.update(more)
    return e


def run(repo, env, args=ARGS):
    r = subprocess.run([repo + "/scripts/image/inix-xcodebuild", *args], env=env, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout, r.stderr


def folders(cache): return sorted(d for d in os.listdir(cache) if not d.endswith(".lock")) if os.path.isdir(cache) else []


def check_assembly(e, root, tools, what):
    """E: the environment that inix_xcodebuild.py got."""
    for v in NEED: ok(e.get(v) and os.path.exists(e[v]), f"{what}: {v} names an existing file ({e.get(v)})")
    dev, b = e["INIX_DEVELOPER_DIR"], e["INIX_XCODEPROJ_SDKS"] + "/darwin.artifactbundle"
    for p in BASE:
        ok(os.path.realpath(f"{dev}/Platforms/{p}.platform/Developer/SDKs/{p}.sdk") == os.path.realpath(f"{root}/xcode-inputs/sdks/{p}.platform/Developer/SDKs/{p}.sdk"), f"{what}: {p} leads to the root")
    ok(os.path.isfile(b + "/resources/swift/clang/include/stddef.h"), what + ": the compiler headers")
    ok(json.load(open(b + "/toolset.json"))["librarian"]["path"] == "libtool", what + ": the librarian")
    ok(os.path.realpath(dev + "/usr/bin/dsymutil") == os.path.realpath(tools["INIX_LLVM_BIN"] + "/dsymutil"), what + ": dsymutil")
    ok(os.access(dev + "/usr/bin/actool", os.X_OK) and os.access(dev + "/usr/bin/codesign", os.X_OK), what + ": the stand-ins")


def wrapper_part(t):
    repo = checkout(t); tools = toy_tools(t + "/tools"); root = t + "/root"; cache = t + "/cache"; make_root(root)
    env = env_of(tools, root, cache)

    rc, out, err = run(repo, env_of(tools, t + "/none", cache), ["-scheme", "S"])
    ok(rc == 64 and "-project is required" in err and "inix pull" not in err, f"usage: rc {rc} {err}")
    rc, out, err = run(repo, env, ["-project", "P", "-scheme", "S", "-destination", "platform=visionOS"])
    ok(rc == 64 and "is not supported" in err and not folders(cache), f"usage: destination, rc {rc} {err}")
    rc, out, err = run(repo, env, ["-project", "P", "-scheme", "S", "-destination", "platform=iOS Simulator", "test"])
    ok(rc == 64 and "test needs the dxroot" in err, f"usage: test without a Darwin root, rc {rc} {err}")

    rc, out, err = run(repo, env_of(tools, t + "/none", cache))
    ok(rc == 64 and len(err.splitlines()) == 1 and "no Apple root" in err and "inix pull" in err, f"root: missing, rc {rc} {err}")
    for rel in ("sdks", "sdks/MacOSX.platform", "sdks/iPhoneOS.platform/Info.plist", "sdks/iPhoneSimulator.platform/Developer/SDKs", "toolchain", "toolchain/usr/lib/swift_static", "meta/version.plist"):
        p = f"{root}/xcode-inputs/{rel}"; os.rename(p, p + ".bak")
        rc, out, err = run(repo, env)
        os.rename(p + ".bak", p)
        ok(rc == 64 and len(err.splitlines()) == 1 and "inix pull --components sdks" in err and "has no xcode-inputs/" + rel.split("/")[0] in err, f"root: without {rel}, rc {rc} {err}")
    ok(not folders(cache), "root: a refused root leaves no cache folder")
    rc, out, err = run(repo, env_of(dict(tools, INIX_SWBUILD=t + "/gone"), root, cache))
    ok(rc == 64 and "INIX_SWBUILD" in err, f"a missing tool, rc {rc} {err}")

    # several containers at the same time
    ps = [subprocess.Popen([repo + "/scripts/image/inix-xcodebuild", *ARGS], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(6)]
    res = [(p.communicate(timeout=120), p.returncode) for p in ps]
    ok(all(rc == 0 for _, rc in res), "parallel: exit codes %s" % [(rc, e) for (_, e), rc in res if rc])
    ok(sum("preparing the Apple root" in e for (_, e), _ in res) == 1 and len(folders(cache)) == 1, "parallel: made once")
    got = [json.loads(o) for (o, _), _ in res]
    ok(all(g["argv"] == ARGS for g in got), "the arguments arrive unchanged")
    for g in got: check_assembly(g["env"], root, tools, "assembly")
    ok(got[0]["env"]["INIX_VIRAPTOR_ACTOOL"] == repo + "/scripts/image/no-viraptor/actool", "the message in place of viraptor/actool")
    r = subprocess.run([got[0]["env"]["INIX_VIRAPTOR_ACTOOL"], "x"], capture_output=True, text=True)
    ok(r.returncode == 1 and "INIX_VIRAPTOR_ACTOOL" in r.stderr, "the message in place of viraptor/actool names the variable")

    d = f"{cache}/{folders(cache)[0]}"; ino = os.stat(d + "/developer").st_ino
    rc, out, err = run(repo, env); ok(rc == 0 and err == "" and os.stat(d + "/developer").st_ino == ino, f"cache: second run, rc {rc} {err}")
    os.unlink(d + "/.ready"); shutil.rmtree(d + "/xcodeproj-sdks")
    rc, out, err = run(repo, env); ok(rc == 0 and folders(cache) == [os.path.basename(d)], f"cache: repair, rc {rc} {err}")
    check_assembly(json.loads(out)["env"], root, tools, "cache: repair")
    touch(repo + "/IMAGE_ID", "another image\n", 0o644)
    rc, out, err = run(repo, env); ok(rc == 0 and len(folders(cache)) == 2, f"cache: another image, rc {rc} {err}")
    touch(t + "/viraptor", "#!/bin/sh\n")
    rc, out, err = run(repo, dict(env, INIX_VIRAPTOR_ACTOOL=t + "/viraptor")); ok(rc == 0 and len(folders(cache)) == 3, f"cache: a mounted actool, rc {rc} {err}")
    ok(json.loads(out)["env"]["INIX_VIRAPTOR_ACTOOL"] == t + "/viraptor", "a mounted actool is used")
    s = f"{root}/xcode-inputs/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk/SDKSettings.json"; o = json.load(open(s)); o["Version"] = "27.0.1"; json.dump(o, open(s, "w"))
    rc, out, err = run(repo, env); ok(rc == 0 and len(folders(cache)) == 4, f"cache: another SDK, rc {rc} {err}")

    for p in EXTRA[:2]: platform(root, p)
    rc, out, err = run(repo, env); ok(rc == 0 and "not hold all tvOS" in err, f"platforms: some, rc {rc} {err}")
    ok(not os.path.exists(json.loads(out)["env"]["INIX_DEVELOPER_DIR"] + "/Platforms/AppleTVOS.platform"), "platforms: some, left out")
    for p in EXTRA[2:]: platform(root, p)
    rc, out, err = run(repo, env); ok(rc == 0 and "not hold all" not in err, f"platforms: all, rc {rc} {err}")
    ok(all(os.path.isdir(f"{json.loads(out)['env']['INIX_DEVELOPER_DIR']}/Platforms/{p}.platform") for p in EXTRA), "platforms: all six")

    if os.getuid():   # root can write everywhere
        os.makedirs(t + "/ro"); os.chmod(t + "/ro", 0o555)
        rc, out, err = run(repo, dict(env, INIX_CACHE_DIR=t + "/ro/c")); ok(rc == 64 and "INIX_CACHE_DIR" in err, f"a read-only cache folder, rc {rc} {err}")


def build_sh_part(t):
    log = t + "/buildctl.log"; b = t + "/buildctl"
    touch(b, f"""#!/bin/sh
printf '%s\\n' "$@" > {log}
echo "stdout of buildctl"
while [ $# -gt 0 ]; do [ "$1" != --metadata-file ] || echo '{{"containerimage.digest": "sha256:abc"}}' > "$2"; shift; done
exit ${{RC:-0}}
""")
    base = {"PATH": os.environ["PATH"], "BUILDCTL": b, "TMPDIR": t, "CI_BUILDKIT_ADDR": "tcp://buildkit.example:1234"}

    def go(args, **env):
        if os.path.exists(log): os.unlink(log)
        r = subprocess.run(["sh", HERE + "/build.sh", *args], env={k: v for k, v in dict(base, **env).items() if v is not None}, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout, r.stderr, open(log).read().splitlines() if os.path.exists(log) else None
    for args, env, why in (([], {}, "no IMAGE:TAG"), (["--push"], {}, "no IMAGE:TAG"), (["x/y"], {}, "has no tag"), (["host:5000/y"], {}, "has no tag"), (["--pull", "x:1"], {}, "unknown option"),
                           (["x:1,push=true"], {}, "is not an IMAGE:TAG"), (["x:1"], {"CI_BUILDKIT_ADDR": None}, "CI_BUILDKIT_ADDR is not set"),
                           (["--push", "reg:5000/x:1", "ghcr.io/x:1"], {"CI_REGISTRY_CACHE": "reg:5000"}, "one build cannot push")):
        rc, out, err, argv = go(args, **env); ok(rc == 2 and why in err and argv is None, f"build.sh {args}: rc {rc} {err}")
    rc, out, err, argv = go(["x/y:1"]); ok(rc == 0 and out == "" and "target=smoke" in argv and "--output" not in argv, f"build.sh without --push: {rc} {out} {argv}")
    ok(argv[:2] == ["--addr", "tcp://buildkit.example:1234"], "build.sh: the address")
    rc, out, err, argv = go(["--push", "ghcr.io/x/y:1", "ghcr.io/x/y:latest"], CI_BUILDKIT_ADDR="docker-container://buildx_buildkit_ci0", INIX_VERSION="1.2.3", INIX_COMMIT="abc", INIX_BUILD_DATE="2026-12-24T00:00:00Z")
    ok(rc == 0 and out == "digest sha256:abc\n", f"build.sh --push: stdout {out!r} rc {rc} {err}")
    ok("target=release" in argv and 'type=image,"name=ghcr.io/x/y:1,ghcr.io/x/y:latest",push=true' in argv and argv[1] == "docker-container://buildx_buildkit_ci0", f"build.sh --push: {argv}")
    ok(all(f"build-arg:{k}={v}" in argv for k, v in (("INIX_VERSION", "1.2.3"), ("INIX_COMMIT", "abc"), ("INIX_BUILD_DATE", "2026-12-24T00:00:00Z"))), f"build.sh: build arguments {argv}")
    rc, out, err, argv = go(["--push", "reg:5000/x:1"], CI_REGISTRY_CACHE="reg:5000", CI_BUILDKIT_ADDR="h:1"); ok(rc == 0 and argv[1] == "tcp://h:1" and any(a.endswith("push=true,registry.insecure=true") for a in argv), f"build.sh: HTTP registry {argv}")
    c = t + "/certs"; os.makedirs(c)
    for f in ("ca.crt", "tls.crt"): touch(f"{c}/{f}", "x")
    rc, out, err, argv = go(["x/y:1"], CI_BUILDKIT_TLS_DIR=c); ok(rc == 1 and "no readable tls.key" in err and argv is None, f"build.sh: a missing key file, rc {rc} {err}")
    touch(c + "/tls.key", "x"); rc, out, err, argv = go(["x/y:1"], CI_BUILDKIT_TLS_DIR=c)
    ok(rc == 0 and argv[:8] == ["--tlscacert", c + "/ca.crt", "--tlscert", c + "/tls.crt", "--tlskey", c + "/tls.key", "--addr", "tcp://buildkit.example:1234"], f"build.sh: the client certificate {argv}")
    rc, out, err, argv = go(["x/y:1"], CI_BUILDKIT_TLS_DIR=c, CI_BUILDKIT_ADDR="docker-container://b0"); ok(rc == 0 and "--tlskey" not in argv, f"build.sh: no certificate for a local builder {argv}")
    for platform in ("linux/amd64", "linux/arm64"):
        rc, _, err, argv = go(["x/y:1"], INIX_IMAGE_PLATFORM=platform)
        ok(rc == 0 and "platform=" + platform in argv, f"build.sh: {platform} {argv} {err}")
    ok(go(["x/y:1"], INIX_IMAGE_PLATFORM="linux/riscv64")[0] == 2, "build.sh: unsupported image architecture")
    rc, out, err, argv = go(["--push", "x/y:1"], RC="1"); ok(rc == 1 and "digest" not in out, f"build.sh: a failed build, rc {rc} {out}")


def dockerfile_part():
    if not os.path.isfile(REPO + "/Dockerfile.inix"): return
    s = open(REPO + "/Dockerfile.inix").read()
    ok(re.search(r"^FROM final AS release\nCOPY --from=smoke ", s, re.M), "Dockerfile.inix: the stage release needs the stage smoke")
    for f in ("Dockerfile.inix", "Dockerfile.toolchains"):  # `set -e` does not stop for a failed curl on the left of &&, and the SHA-256 check is then skipped
        if os.path.isfile(f"{REPO}/{f}"): ok(not re.search(r"curl [^\n;]*&&[^\n;]*sha256sum", open(f"{REPO}/{f}").read()), f"{f}: a download whose check a failed curl skips")
    w = REPO + "/.github/workflows/image.yml"
    if os.path.isfile(w):  # not in the public repository
        paths = re.findall(r"^      - (\S+)$", open(w).read().split("workflow_dispatch:")[0], re.M)
        built = [x for l in re.findall(r"^COPY (?!--from)(.+) \S+$", s.split(" AS final\n")[0], re.M) for x in l.split()]
        ok(len(built) > 15, "Dockerfile.inix: the COPY lines of the build stages")
        for x in built: ok(any(x == p or p.endswith("/**") and (x + "/").startswith(p[:-2]) for p in paths), f"image.yml starts for a change of {x}")
    for v in NEED:
        if v not in ("INIX_DEVELOPER_DIR", "INIX_XCODEPROJ_SDKS", "INIX_XCODE_VERSION_PLIST", "INIX_VIRAPTOR_ACTOOL"): ok(f" {v}=" in s, f"Dockerfile.inix sets {v}")
    q = open(REPO + "/scripts/darwinuser/qemu/build.sh").read(); v = re.search(r"^VERSION=(\S+)", q, re.M).group(1)
    for f in ("Dockerfile.inix", "scripts/image/SOURCES.md", "scripts/image/smoke.sh"): ok(f"qemu-{v}.tar.xz" in open(f"{REPO}/{f}").read(), f"{f} names the QEMU version of its build script")
    # Every scripts/ci/<file>, ../ci/<file>, $S/ci/<file>, or $(patches <file>) referenced by scripts/swiftbuild/*.sh or scripts/image/build-swift-tools.sh must be copied into swift-src.
    swift_src = re.search(r"^FROM [^\n]+ AS swift-src\n(.*?)^FROM ", s, re.M | re.S)
    ok(swift_src is not None, "Dockerfile.inix: swift-src stage present")
    copied_ci = set()
    # toolchains is the parent stage of swift-src
    stage_bodies = [swift_src.group(1)]
    toolchains = re.search(r"^FROM [^\n]+ AS toolchains\n(.*?)^FROM ", s, re.M | re.S)
    if toolchains: stage_bodies.append(toolchains.group(1))
    for body in stage_bodies:
        for srcs, dst in re.findall(r"^COPY (?!--from=)(.+) (\S+)$", body, re.M):
            for src in srcs.split():
                if src == "scripts/ci":
                    ok(dst in ("/src/scripts/ci", "/src/scripts/ci/"), f"Dockerfile.inix COPY {src} -> {dst}")
                    copied_ci.add("scripts/ci/*")
                elif src.startswith("scripts/ci/"):
                    expected_dst = f"/src/{src}"
                    ok(dst == "/src/scripts/ci/" or dst == expected_dst, f"Dockerfile.inix COPY {src} -> {dst} (expected /src/scripts/ci/ or {expected_dst})")
                    copied_ci.add(src)
    ref_files = [os.path.join(REPO, "scripts/image/build-swift-tools.sh")]
    sb_dir = os.path.join(REPO, "scripts/swiftbuild")
    ref_files += sorted(os.path.join(sb_dir, f) for f in os.listdir(sb_dir) if f.endswith(".sh"))
    refs = set()
    for path in ref_files:
        for line in open(path):
            if line.lstrip().startswith("#"): continue
            for m in re.finditer(r"(?:\.\./ci/|(?<!\w)scripts/ci/|\$S/ci/|\$\(patches )([A-Za-z0-9_.-]+)", line):
                name = m.group(1)
                ok(os.path.isfile(os.path.join(REPO, "scripts/ci", name)), f"{os.path.relpath(path, REPO)} references missing scripts/ci/{name}")
                refs.add(f"scripts/ci/{name}")
    for expected in ("scripts/ci/parallel_jobs.py", "scripts/ci/linux-host.sh", "scripts/ci/swbuild-inputs.sh", "scripts/ci/swiftpm-driver-inputs.sh"):
        ok(expected in refs, f"swift-src ci ref scan finds {expected}")
    for ref in sorted(refs):
        ok(ref in copied_ci or "scripts/ci/*" in copied_ci, f"Dockerfile.inix swift-src (or toolchains) copies {ref}")


def image_part(t):
    tools = {k: os.environ[k] for k in ("INIX_SWIFT_BIN", "INIX_LLVM_BIN", "INIX_RCODESIGN", "INIX_OPENAPPLEMACROS", "INIX_SWBUILD", "INIX_SWIFT_BUILD")}
    root = t + "/root"; make_root(root); os.makedirs(t + "/p")
    r = subprocess.run(["inix-xcodebuild", *ARGS], env=dict(os.environ, INIX_ROOT=root, INIX_CACHE_DIR=t + "/cache"), cwd=t + "/p", capture_output=True, text=True, timeout=120)
    ok("preparing the Apple root" in r.stderr and r.returncode and len(folders(t + "/cache")) == 1, f"image: rc {r.returncode} {r.stderr}")
    d = f"{t}/cache/{folders(t + '/cache')[0]}"; ok(os.path.exists(d + "/.ready"), "image: the assembly is complete: " + r.stderr)
    e = dict(tools, INIX_DEVELOPER_DIR=d + "/developer", INIX_XCODEPROJ_SDKS=d + "/xcodeproj-sdks", INIX_XCODE_VERSION_PLIST=root + "/xcode-inputs/meta/version.plist",
             INIX_VIRAPTOR_ACTOOL=HERE + "/no-viraptor/actool")
    check_assembly(e, root, tools, "image")


def smoke_part(t):
    """smoke.sh with toy tools: it names every failure of one run, not only the first, and a wrong output is a failure as an exit code is."""
    false = t + "/false"; touch(false, "#!/bin/sh\nexit 1\n"); help_ = t + "/swbuild"; touch(help_, "#!/bin/sh\necho listSessions\necho showSDKs\n")
    touch(t + "/SWBBuildServiceBundle", "#!/bin/sh\necho another program\n")
    e = {k: false for k in ("INIX_CLANG", "INIX_LD64_LLD", "INIX_RCODESIGN", "QEMU", "INIX_DXTRAP", "INIX_DXRUN", "INIX_MACHBROKER", "INIX_OPENAPPLEMACROS", "INIX_SWIFT_BUILD")}
    e.update(PATH=os.environ["PATH"], INIX_SWIFT_BIN=t, INIX_LLVM_BIN=t, INIX_SWBUILD=help_, INIX_REPO=t + "/none", TMPDIR=t)
    e["PATH"] = t + os.pathsep + e["PATH"]
    touch(t + "/uname", "#!/bin/sh\necho x86_64\n")
    r = subprocess.run(["sh", HERE + "/smoke.sh"], env=e, capture_output=True, text=True, timeout=120)
    ok(r.returncode == 1 and "image smoke test failed" in r.stdout and "passed" not in r.stdout.splitlines()[-1], f"smoke: rc {r.returncode} {r.stdout} {r.stderr}")
    ok("FAIL qemu-aarch64" in r.stdout and "FAIL dxtrap" in r.stdout, "x86-64 tests the emulator")
    touch(t + "/uname", "#!/bin/sh\necho aarch64\n")
    del e["QEMU"], e["INIX_DXTRAP"]
    arm = subprocess.run(["sh", HERE + "/smoke.sh"], env=e, capture_output=True, text=True, timeout=120)
    ok(arm.returncode == 1 and "image smoke test failed" in arm.stdout and "FAIL dxrun" in arm.stdout
       and "qemu-aarch64" not in arm.stdout and "FAIL dxtrap" not in arm.stdout, "ARM64 uses dxrun without QEMU")
    ok("ok   swbuild: showSDKs" in r.stdout, "smoke: the help of swbuild has no program name, only its commands")
    for w in ("FAIL clang: exit 1, expected 0", "FAIL Swift Build service: no 'Swift Build Build Service' in the output", "FAIL SwiftPM driver: exit 1", "/none/LICENSE is missing"):
        ok(w in r.stdout, f"smoke: one run names '{w}'")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR") or None) as t:
        t = os.path.realpath(t)
        if sys.argv[1:] == ["--image"]: image_part(t)
        else: wrapper_part(t); os.makedirs(t + "/b"); build_sh_part(t + "/b"); dockerfile_part(); os.makedirs(t + "/s"); smoke_part(t + "/s")
    print(f"scripts/image self-test passed ({n} checks)")
