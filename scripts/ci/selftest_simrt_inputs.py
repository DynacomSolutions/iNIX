#!/usr/bin/env python3
"""10.INIX-918: offline checks of scripts/ci/simrt-inputs.sh, the recipe of the tvOS, watchOS and visionOS 27.0 simulator runtimes (python3 -I selftest_simrt_inputs.py).

No network and no Apple file. Cases:
  pins      each platform's asset id, dmg name and byte size equal the asset catalogue of the Xcode 27.1 image (docs/research/artifacts/inix-441-runtime-slices.json);
            the SIMBUILD of each equals the build that scripts/darwinuser/vmrtsim772.py sets for that platform; a pinned SHA-256 is 64 hex digits
  keys      the three keys are different, 32 hex digits, and a missing or wrong platform is refused
  files     what the build puts beside each runtime: the test frameworks and CoreSimulator's folder of that platform and of no other one
  build     the build checks the dmg size and SHA-256 before it unpacks, leaves the shared cache unpatched, and warns about an unpinned SHA-256
  protect   with a stub oras: an artefact that has no 0.0.0-KEY tag gets it, one that has it is left alone; a platform with no artefact of its key is skipped with a message (no failure)
  unpinned  a build or push of a platform with no pinned SHA-256 fails on a default-branch run (no INIX_CI_PR_PREFIX), and goes on in a pull request run; a pinned platform is not refused
  env       on a node cache that holds the three roots, `env` prints VMRTSIM_ROOTS with each RuntimeRoot in the .simruntime layout (the path simrun.sh checks)
"""
import importlib.util, json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
SH = os.path.join(HERE, "simrt-inputs.sh"); REL = "Runtime.simruntime/Contents/Resources/RuntimeRoot"
bad = []


def case(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (": " + detail if detail else ""), flush=True)
    if not cond: bad.append(name)


def sh(*a, env=None):
    e = dict(os.environ); e.pop("INIX_SIMRT_PLATFORM", None); e.update(env or {})
    return subprocess.run(["sh", SH, *a], capture_output=True, text=True, env=e, timeout=120)


def pins():
    r = sh("pins"); assert r.returncode == 0, r.stderr
    out = {}
    for l in r.stdout.splitlines():
        p, asset, dmg, size, sha, build = l.split(); out[p] = dict(asset=asset, dmg=dmg, size=int(size), sha=sha, build=build)
    return out


P = pins()
case("pins: three platforms", sorted(P) == ["tvos", "watchos", "xros"], ",".join(sorted(P)))
cat = json.load(open(os.path.join(REPO, "docs/research/artifacts/inix-441-runtime-slices.json")))["images"]["27.1"]["simulator_runtime_assets"]
for p, v in P.items():
    files = {f["name"]: f["size"] for f in cat.get(v["asset"], [])}
    case(f"pins: {p} dmg in the 27.1 catalogue with the pinned size", files.get(v["dmg"]) == v["size"], f"{v['dmg']} {files.get(v['dmg'])} vs {v['size']}")
    case(f"pins: {p} SHA-256 is 64 hex digits", re.fullmatch(r"[0-9a-f]{64}", v["sha"]) is not None, v["sha"])
spec = importlib.util.spec_from_file_location("vmrtsim772", os.path.join(REPO, "scripts/darwinuser/vmrtsim772.py"))
V = importlib.util.module_from_spec(spec); sys.path.insert(0, os.path.join(REPO, "scripts/darwinuser")); spec.loader.exec_module(V)
for p, v in P.items():
    case(f"pins: {p} build equals the harness's SIM_BUILD", V.PLATFORMS[p][3] == v["build"], f"{V.PLATFORMS[p][3]} vs {v['build']}")

keys = {p: sh("key", env={"INIX_SIMRT_PLATFORM": p}).stdout.strip() for p in P}
case("keys: 32 hex digits, all different", all(re.fullmatch(r"[0-9a-f]{32}", k) for k in keys.values()) and len(set(keys.values())) == 3, str(keys))
case("keys: no platform is refused", sh("key").returncode == 2)
case("keys: a wrong platform is refused", sh("key", env={"INIX_SIMRT_PLATFORM": "ios"}).returncode == 2)

for p, (xcode, coresim) in {"tvos": ("AppleTVSimulator", "appletvos"), "watchos": ("WatchSimulator", "watchos"), "xros": ("XRSimulator", "xros")}.items():
    r = sh("files", env={"INIX_SIMRT_PLATFORM": p, "INIX_SIMRT_ROOT": "/R"}); rows = [l.split("\t") for l in r.stdout.splitlines()]
    src, dst = [x[1] for x in rows], [x[2] for x in rows]
    case(f"files: {p} takes everything from its own platform folders", r.returncode == 0 and len(rows) > 1 and all(x[0] == "tree" for x in rows)
         and all(x.startswith(f"/Applications/Xcode_27.1.app/Contents/Developer/Platforms/{xcode}.platform/Developer/") for x in src[:-1]) and src[-1].endswith(f"/Resources/Platforms/{coresim}/Library/Frameworks"), str(src))
    case(f"files: {p} test frameworks in Developer/, the HID framework in Platform/", all(x.startswith("/R/root/Developer/") for x in dst[:-1]) and dst[-1] == "/R/root/Platform/Library/Frameworks", str(dst))
case("files: no platform is refused", sh("files").returncode == 2)

text = open(SH).read()
i_size, i_sha, i_fetch = text.find('"$got" = "$SIZE"'), text.find('"$sum" = "$SHA"'), text.find('sh "$DU/fetchsim.sh"')
case("build: size and SHA-256 are checked before the unpack", 0 < i_size < i_sha < i_fetch)
case("build: the shared cache is left as Apple ships it", "FETCHSIM_NO_PATCH=1 ZZ=" in text and "simpatch" not in text.replace("(10.INIX-674)", ""))
case("build: an unpinned SHA-256 is a WARNING line with the value", "WARNING $P $DMG sha256 $sum is not pinned yet" in text)
case("build: every platform's test frameworks and HID framework are read and checked", 'files | SYSVOL_NAME=Data' in text and "Platform/Library/Frameworks/SimulatorHID.framework; do" in text
     and '[ "$P" = tvos ]' not in text)
case("build: its own artefact name for each platform (the iOS artefact and its key stay)", "NAME=inix-simrt-${P:-all}-inputs" in text)

with tempfile.TemporaryDirectory(prefix="simrt918-") as t:
    cache = os.path.join(t, "cache"); roots = {}
    for p, k in keys.items():
        d = os.path.join(cache, f"{p}-{k}"); rr = os.path.join(d, "root", "RuntimeRoot", "System", "Library", "CoreServices"); os.makedirs(rr)
        open(os.path.join(rr, "SystemVersion.plist"), "w").write("x"); open(os.path.join(d, "root", ".inix-simrt"), "w").write(f"key {k}\n"); open(os.path.join(d, ".ready"), "w").close()
        os.chmod(os.path.join(rr, "SystemVersion.plist"), 0o444); roots[p] = d
    r = sh("env", env={"INIX_SIMRT_CACHE": cache, "INIX_SIMRT_ROOT": os.path.join(t, "work")})
    m = re.fullmatch(r"export VMRTSIM_ROOTS='([^']*)'\n", r.stdout)
    case("env: prints VMRTSIM_ROOTS", r.returncode == 0 and m is not None, (r.stdout + r.stderr)[-300:])
    got = dict(kv.split("=", 1) for kv in m.group(1).split(",")) if m else {}
    case("env: all three platforms, in order", list(got) == ["tvos", "watchos", "xros"], str(list(got)))
    for p, rr in got.items():
        case(f"env: {p} RuntimeRoot is in the .simruntime layout and holds the runtime", rr == os.path.join(roots[p], "root", REL) and os.path.isfile(os.path.join(rr, "System/Library/CoreServices/SystemVersion.plist")), rr)
    r2 = sh("env", env={"INIX_SIMRT_CACHE": cache, "INIX_SIMRT_ROOT": os.path.join(t, "work")})
    case("env: a second run gives the same answer", r2.stdout == r.stdout)
    for d in roots.values():  # the pull keeps files read-only: give the folders back their write bit for the clean-up
        subprocess.run(["chmod", "-R", "u+w", d])

with tempfile.TemporaryDirectory(prefix="simrt918p-") as t:
    # a stub oras: `manifest fetch` succeeds for the KEY tag of every platform and for the 0.0.0-KEY tag of watchos only; every call is logged
    os.makedirs(os.path.join(t, "bin")); log = os.path.join(t, "calls.log"); w = keys["watchos"]
    open(os.path.join(t, "bin", "oras"), "w").write(f"""#!/bin/sh
echo "$*" >> {log}
case "$1 $2" in
  "manifest fetch") case "$*" in *:0.0.0-*) case "$*" in *{w}*) exit 0 ;; *) exit 1 ;; esac ;; *) exit 0 ;; esac ;;
  "tag --plain-http") exit 0 ;;
esac
exit 0
""")
    os.chmod(os.path.join(t, "bin", "oras"), 0o755)
    r = sh("protect", env={"INIX_SIMRT_ROOT": t, "INIX_CI_REGISTRY": "reg.invalid:5000", "INIX_CI_REGISTRY_PLAIN_HTTP": "1"})
    calls = open(log).read().splitlines() if os.path.exists(log) else []
    tags = [c for c in calls if c.startswith("tag ")]
    want = sorted(f"tag --plain-http reg.invalid:5000/ci/inix-simrt-{p}-inputs:{keys[p]} 0.0.0-{keys[p]}" for p in ("tvos", "xros"))
    case("protect: tags tvos and xros, leaves watchos (already tagged) alone", r.returncode == 0 and sorted(tags) == want, (r.stdout + r.stderr)[-300:] + str(tags))

with tempfile.TemporaryDirectory(prefix="simrt918u-") as t:
    base = {"INIX_SIMRT_ROOT": t, "INIX_CI_REGISTRY": "reg.invalid:5000", "INIX_CI_REGISTRY_PLAIN_HTTP": "1", "INIX_CI_PR_PREFIX": ""}
    for p in P:
        r = sh("push", env={**base, "INIX_SIMRT_PLATFORM": p})
        case(f"unpinned: {p} (pinned) push on a default-branch run is not refused for the pin", "no pinned SHA-256" not in r.stderr and "is not a built root" in r.stderr, r.stderr[-200:])
    # verify need_pin still refuses an unpinned SHA-256 on a default-branch run and permits it on a PR run
    fake_ci = os.path.join(t, "repo", "scripts", "ci"); os.makedirs(fake_ci)
    for sub in ("darwinuser", "sdk"):
        os.symlink(os.path.join(REPO, "scripts", sub), os.path.join(t, "repo", "scripts", sub))
    for name in ("common.sh", "pip-fsapfs.txt", "numpy-requirements.txt"):
        os.symlink(os.path.join(HERE, name), os.path.join(fake_ci, name))
    fake_sh = os.path.join(fake_ci, "simrt-inputs.sh")
    open(fake_sh, "w").write(text.replace(P["tvos"]["sha"], "-", 1))
    def fake(*a, env=None):
        e = dict(os.environ); e.pop("INIX_SIMRT_PLATFORM", None); e.update(env or {})
        return subprocess.run(["sh", fake_sh, *a], capture_output=True, text=True, env=e, timeout=120)
    for cmd in ("build", "push"):
        r = fake(cmd, env={**base, "INIX_SIMRT_PLATFORM": "tvos"})
        case(f"unpinned: synthetic unpinned tvos {cmd} on a default-branch run fails with the pin message", r.returncode == 1 and "no pinned SHA-256" in r.stderr, r.stderr[-200:])
    r = fake("push", env={**base, "INIX_SIMRT_PLATFORM": "tvos", "INIX_CI_PR_PREFIX": "dynacomsolutions/inix-pr"})
    case("unpinned: synthetic unpinned tvos push in a pull request run is not refused for the pin", "no pinned SHA-256" not in r.stderr and "is not a built root" in r.stderr, r.stderr[-200:])
    # protect with no artefact at all: every platform is skipped with a message, and the exit code is 0
    os.makedirs(os.path.join(t, "bin"))
    open(os.path.join(t, "bin", "oras"), "w").write("#!/bin/sh\n[ \"$1 $2\" = 'manifest fetch' ] && exit 1\nexit 0\n"); os.chmod(os.path.join(t, "bin", "oras"), 0o755)
    r = sh("protect", env=base)
    case("protect: no artefact of any key: skipped with a message, exit 0", r.returncode == 0 and r.stdout.count("nothing to protect") == 3 and "tagged" not in r.stdout, (r.stdout + r.stderr)[-300:])

print(f"simrt918 selftest: {'FAIL ' + ', '.join(bad) if bad else 'all cases pass'}")
sys.exit(1 if bad else 0)
