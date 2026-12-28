#!/usr/bin/env python3
"""13.INIX-905: scripts/ci/toolchain-restore.sh restores lld-inputs and xcode-inputs with fewer bytes (python3 -I selftest_toolchain_restore.py; offline, a few seconds).

oras is a script that keeps a fake registry in a folder. The real lld-inputs.sh, xcode-inputs.sh (for its key) and toolchain-cache.sh run unchanged. Cases:
  lld-pack        the short artefact is pushed once: lld-work and pydeps, no downloads folder; a second pack pushes nothing
  lld-pack-partial a tree with no FileCheck or stamp is not pushed; the full bundle is taken
  lld-real-pack   the real state: the bundle has no build/bin/FileCheck (FileCheck is on PATH), the short artefact is pushed
  lld-real-pull   and a pull restores it from the short artefact
  lld-pack-pull   a root that holds no build makes pack take the full bundle first
  lld-trim        pull reads ci/inix-lld-trim and never the full bundle (the full bundle is not in the registry)
  lld-fallback    no short artefact: pull takes the full bundle, as lld-inputs.sh pull does
  xcode-links     a ready node cache: downloads is a folder of links into it, rcodesign has the nested path that build.py globs for, the cache tree is not changed
  xcode-env       xcode-inputs.sh env still names that downloads folder
  keys            the two recipe keys do not depend on the new script (it is in no key's file list)
"""
import hashlib, os, shutil, subprocess, sys, tarfile, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "toolchain-restore.sh")
REGHOST = "reg.test:5000"
FAKE = r"""#!/bin/sh
echo "$*" >> "$FAKE_LOG"
store() { echo "$FAKE_REG/$(printf %s "$1" | sed 's#^[^/]*/##; s#[/:]#_#g')"; }
case "$1" in
manifest) [ -d "$(store "$4")" ] ;;
pull) d=$(store "$3"); [ -d "$d" ] || { echo "Error: $3: not found" >&2; exit 1; }; mkdir -p "$5"; cp "$d"/* "$5"/ ;;
push) d=$(store "$3"); mkdir -p "$d"; cp "${4%%:*}" "$d"/ ;;
*) exit 0 ;;
esac
"""


def sh(args, env, cwd=None):
    return subprocess.run(["sh"] + args, env=env, cwd=cwd, capture_output=True, text=True, timeout=60)


def mk(path, text="x", mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(text)
    os.chmod(path, mode)


def lld_tree(root, with_downloads, build_filecheck=True):
    mk(f"{root}/lld-work/build/bin/ld64.lld", "lld", 0o755)
    mk(f"{root}/lld-work/src/lld/test/MachO/Inputs/a", "a")
    if build_filecheck:  # build.sh builds it only when FileCheck is not on PATH
        mk(f"{root}/lld-work/build/bin/FileCheck", "fc", 0o755)
    mk(f"{root}/lld-work/patch.sha256", "s")
    mk(f"{root}/pydeps/bin/lit", "lit", 0o755)
    if with_downloads:
        mk(f"{root}/downloads/llvm-23.1.3/big", "b" * 1000)
        mk(f"{root}/lazy-stats.json", "{}")


def names(tgz):
    with tarfile.open(tgz) as t:
        return sorted(m.name for m in t.getmembers() if m.isfile())


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-tcrestore-", dir=os.environ.get("TMPDIR"))
    bad = []
    try:
        scratch, reg, log = f"{tmp}/scratch", f"{tmp}/reg", f"{tmp}/calls.log"
        os.makedirs(reg)
        def fake_oras():  # the root folder holds oras: a root that a case removes gets it again
            for r in ("inputs", "xcode-inputs"):
                mk(f"{scratch}/{r}/bin/oras", FAKE, 0o755)

        fake_oras()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "REGISTRY_", "FAKE_", "CI_"))}
        env.update({"HOME": f"{tmp}/home", "CI_SCRATCH": scratch, "TMPDIR": f"{tmp}/t", "INIX_CI_REGISTRY": REGHOST, "INIX_CI_REGISTRY_PLAIN_HTTP": "1", "INIX_CI_REGISTRY_READ": "",
                    "INIX_XCODE_CACHE": f"{tmp}/cache", "FAKE_REG": reg, "FAKE_LOG": log})
        os.makedirs(env["TMPDIR"])
        pathfc = f"{tmp}/pathfc"  # the org runner image has FileCheck on PATH (/usr/local/bin)
        mk(f"{pathfc}/FileCheck", "fc", 0o755)
        env["PATH"] = pathfc + os.pathsep + env["PATH"]

        def case(name, ok, detail=""):
            print(("PASS " if ok else "FAIL ") + f"{name}: {detail}")
            if not ok:
                bad.append(name)

        def calls(word):
            return [l for l in open(log).read().splitlines() if l.startswith(word)]

        lkey = sh([f"{HERE}/lld-inputs.sh", "key"], env).stdout.strip()
        xkey = sh([f"{HERE}/xcode-inputs.sh", "key"], env).stdout.strip()
        trim_dir = f"{reg}/ci_inix-lld-trim_0.0.0-{lkey}"
        full_dir = f"{reg}/ci_inix-lld-arm64e-inputs_{lkey}"
        root = f"{scratch}/inputs"

        # lld-pack: a root that holds the build pushes the short artefact once
        open(log, "w").close()
        lld_tree(root, True)
        r = sh([SCRIPT, "pack", "lld-inputs"], env)
        files = names(f"{trim_dir}/lld-trim.tgz") if os.path.isfile(f"{trim_dir}/lld-trim.tgz") else []
        case("lld-pack", r.returncode == 0 and len(calls("push")) == 1 and not any(f.startswith("downloads/") or f == "lazy-stats.json" for f in files)
             and "lld-work/build/bin/ld64.lld" in files and "pydeps/bin/lit" in files and "lld-work/src/lld/test/MachO/Inputs/a" in files, f"rc {r.returncode}, files {files}, {r.stderr.strip()[-200:]}")
        r = sh([SCRIPT, "pack", "lld-inputs"], env)
        case("lld-pack-again", r.returncode == 0 and len(calls("push")) == 1 and "already there" in r.stdout, f"rc {r.returncode}, pushes {len(calls('push'))}")

        # lld-trim: the full bundle is not in the registry, so a pull that reaches for it fails
        shutil.rmtree(root); fake_oras()
        open(log, "w").close()
        r = sh([SCRIPT, "pull", "lld-inputs"], env)
        case("lld-trim", r.returncode == 0 and os.path.isfile(f"{root}/lld-work/build/bin/ld64.lld") and os.path.isfile(f"{root}/pydeps/bin/lit")
             and not os.path.exists(f"{root}/downloads") and not any("lld-arm64e-inputs" in l for l in calls("pull")), f"rc {r.returncode}, {r.stderr.strip()[-200:]}")

        # lld-fallback and lld-pack-pull: only the full bundle is in the registry
        shutil.rmtree(root); shutil.rmtree(trim_dir); fake_oras()
        src = f"{tmp}/full"; lld_tree(src, True)
        os.makedirs(full_dir)
        with tarfile.open(f"{full_dir}/bundle.tgz", "w:gz") as t:
            for e in ("downloads", "lld-work", "pydeps", "lazy-stats.json"):
                t.add(f"{src}/{e}", arcname=e)
        open(log, "w").close()
        r = sh([SCRIPT, "pull", "lld-inputs"], env)
        case("lld-fallback", r.returncode == 0 and os.path.isfile(f"{root}/downloads/llvm-23.1.3/big") and os.path.isfile(f"{root}/lld-work/build/bin/ld64.lld"),
             f"rc {r.returncode}, {r.stderr.strip()[-200:]}")
        shutil.rmtree(root); fake_oras()
        open(log, "w").close()
        r = sh([SCRIPT, "pack", "lld-inputs"], env)
        files = names(f"{trim_dir}/lld-trim.tgz") if os.path.isfile(f"{trim_dir}/lld-trim.tgz") else []
        case("lld-pack-pull", r.returncode == 0 and len(calls("pull")) == 1 and len(calls("push")) == 1 and "lld-work/build/bin/ld64.lld" in files and not any(f.startswith("downloads/") for f in files),
             f"rc {r.returncode}, pulls {len(calls('pull'))}, files {files}, {r.stderr.strip()[-200:]}")

        # lld-pack-partial: a build killed part way (ld64.lld, no FileCheck, no stamp) is not pushed; the full bundle is taken instead
        for d in ("lld-work", "pydeps", "downloads"):
            shutil.rmtree(f"{root}/{d}", ignore_errors=True)
        shutil.rmtree(trim_dir)
        mk(f"{root}/lld-work/build/bin/ld64.lld", "lld", 0o755)
        mk(f"{root}/pydeps/bin/lit", "lit", 0o755)
        open(log, "w").close()
        r = sh([SCRIPT, "pack", "lld-inputs"], env)
        files = names(f"{trim_dir}/lld-trim.tgz") if os.path.isfile(f"{trim_dir}/lld-trim.tgz") else []
        case("lld-pack-partial", r.returncode == 0 and len(calls("pull")) == 1 and "lld-work/build/bin/FileCheck" in files and "lld-work/patch.sha256" in files, f"rc {r.returncode}, pulls {len(calls('pull'))}, files {files}")

        # lld-real: the state of the inputs job and the shards. The bundle was built where FileCheck is on PATH, so it has no build/bin/FileCheck.
        # pack takes the full bundle, pushes the short artefact, and a later pull restores from it without the full bundle.
        for d in ("lld-work", "pydeps", "downloads"):
            shutil.rmtree(f"{root}/{d}", ignore_errors=True)
        shutil.rmtree(trim_dir); shutil.rmtree(full_dir); fake_oras()
        src2 = f"{tmp}/full2"; lld_tree(src2, True, build_filecheck=False)
        os.makedirs(full_dir)
        with tarfile.open(f"{full_dir}/bundle.tgz", "w:gz") as t:
            for e in ("downloads", "lld-work", "pydeps", "lazy-stats.json"):
                t.add(f"{src2}/{e}", arcname=e)
        open(log, "w").close()
        r = sh([SCRIPT, "pack", "lld-inputs"], env)
        files = names(f"{trim_dir}/lld-trim.tgz") if os.path.isfile(f"{trim_dir}/lld-trim.tgz") else []
        case("lld-real-pack", r.returncode == 0 and len(calls("push")) == 1 and "lld-work/patch.sha256" in files and "lld-work/build/bin/FileCheck" not in files,
             f"rc {r.returncode}, files {files}, {r.stderr.strip()[-200:]}")
        shutil.rmtree(root); fake_oras()
        os.rename(f"{full_dir}/bundle.tgz", f"{tmp}/full2.tgz")  # the full bundle is gone: a pull that needs it fails
        open(log, "w").close()
        r = sh([SCRIPT, "pull", "lld-inputs"], env)
        case("lld-real-pull", r.returncode == 0 and os.path.isfile(f"{root}/lld-work/patch.sha256") and not any("lld-arm64e-inputs" in l for l in calls("pull")),
             f"rc {r.returncode}, {r.stderr.strip()[-200:]}")
        os.rename(f"{tmp}/full2.tgz", f"{full_dir}/bundle.tgz")

        # xcode-links: a node cache that is ready (toolchain-cache.sh does not fetch), the Darwin SDK bundle and the macro server in place already
        h = sh([f"{HERE}/../../.github/actions/setup/toolchain-cache.sh", "tag"], dict(env, KEY=xkey)).stdout.strip()
        tc = f"{env['INIX_XCODE_CACHE']}/{h}"
        arm = os.uname().machine in ("aarch64", "arm64")
        swift = "swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04" + ("-aarch64" if arm else "") + "/usr/bin/swift"
        llvm = "llvm-23.1.3/LLVM-23.1.3-Linux-" + ("ARM64" if arm else "X64") + "/bin/clang"
        for rel, mode in ((swift, 0o755), (llvm, 0o755), ("rcodesign-0.29.0/rcodesign", 0o755), ("openapplemacros/OpenAppleMacrosServer", 0o755),
                          ("xcode-27-cirrus/inspect.json", 0o644), ("xorriso/bin/xorriso", 0o755)):
            mk(f"{tc}/downloads/{rel}", rel, mode)
        mk(f"{tc}/.ready", "")
        mk(f"{env['HOME']}/.swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json", "{}")
        mk(f"{env['HOME']}/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer", "oam", 0o755)
        before = sorted(os.path.join(d, f) for d, ds, fs in os.walk(tc) for f in fs + ds)
        open(log, "w").close()
        r = sh([SCRIPT, "pull", "xcode-inputs"], env)
        dl = f"{scratch}/xcode-inputs/downloads"
        after = sorted(os.path.join(d, f) for d, ds, fs in os.walk(tc) for f in fs + ds)
        host = "aarch64" if arm else "x86_64"
        glob = os.path.join(dl, f"rcodesign-0.29.0/apple-codesign-0.29.0-{host}-unknown-linux-musl/rcodesign")
        case("xcode-links", r.returncode == 0 and os.path.isdir(dl) and not os.path.islink(dl) and os.path.islink(f"{dl}/xcode-27-cirrus") and os.path.isfile(f"{dl}/{swift}")
             and os.path.isfile(f"{dl}/xorriso/bin/xorriso") and os.access(f"{dl}/rcodesign-0.29.0/rcodesign", os.X_OK) and os.access(glob, os.X_OK) and before == after and not calls("pull"),
             f"rc {r.returncode}, cache tree changed {before != after}, {r.stderr.strip()[-200:]}")
        r = sh([SCRIPT, "pull", "xcode-inputs"], env)
        case("xcode-again", r.returncode == 0 and os.access(glob, os.X_OK), f"rc {r.returncode}, {r.stderr.strip()[-200:]}")
        e = sh([f"{HERE}/xcode-inputs.sh", "env"], env).stdout
        case("xcode-env", f"INIX_DOWNLOADS='{dl}'" in e and f"INIX_DATA='{scratch}/xcode-inputs'" in e, e.strip()[:160])

        # keys: no key may read the new script
        for n in ("lld-inputs.sh", "xcode-inputs.sh"):
            case(f"keys-{n}", "toolchain-restore" not in open(f"{HERE}/{n}").read(), n)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ok" if not bad else "FAILED: " + ", ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
