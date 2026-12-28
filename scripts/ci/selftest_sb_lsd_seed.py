#!/usr/bin/env python3
"""13.INIX-905: offline self-test of the LaunchServices seed of the springboard lane (python3 -I selftest_sb_lsd_seed.py; a few seconds, exits 1 on a failure).

It runs scripts/ci/sb-lsd-seed-inputs.sh against a fake source tree (INIX_SB_SRC), a fake sb865 lane script that writes the lsd files of a first boot,
and a fake oras with a registry in a folder. It checks:
  key       the key changes when any file the key reads changes, appears or goes, when a sub-recipe key, the recipe, the fixed home or the device identifier changes;
            it does not change for the same tree in another folder; it fails (no key) when a file or the SB_UDID line is missing
  build     the lane script runs cold (no seed, 10 s alive, stop after the launch); the seed has the main, system-data, (hash~), types and protection files and
            not .dirty or InstallJournal; a wrong INIX_HOME, a failed boot or an incomplete database build nothing and still exit 0
  push      the artefact lands under the key tag; a seed of another key is not pushed
  apply     every run seeds (a push to main too), except a release run (cold_boot) and a pull request that changes a seed input (or gives no answer), which boot cold and read no registry; a missing seed, a failing oras, another
            key, another INIX_HOME, another SIMROOT, a missing and a changed file all give a WARNING, a cold boot and exit 0
  changed   the base's own recipe gives its key: the same tree is false, a change to any input file (every one that `files` lists) or a base with no recipe is true, a docs change is false
  boot      sb865_seed.sh copies a good seed into the device folder (not .dirty), and logs `seeded KEY`; another device folder or identifier gives `cold (REASON)`
  lane      the real sb865_linux.sh has a valid fixed SB_UDID, passes it to sim-launch, and the recipe reads the same value
"""
import hashlib, io, os, re, shutil, subprocess, sys, tarfile, tempfile, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
RECIPE = os.path.join(HERE, "sb-lsd-seed-inputs.sh")
fails = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else (" :: " + extra if extra else "")))
    if not ok:
        fails.append(name)


def write(base, rel, text, mode=None):
    path = os.path.join(base, rel); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f: f.write(text)
    if mode: os.chmod(path, mode)


UDID = "5B865000-0000-4000-8000-000000000865"
LANE = """#!/bin/bash
# fake sb865_linux.sh: writes what a first boot leaves in the device's var/db/lsd and records how it was called
SB_UDID=%s
OUT=$1; mkdir -p "$OUT"
echo "alive=${SB865_ALIVE:-} stop=${SB865_STOP_AFTER_LAUNCH:-} seed=${INIX_SB_LSD_SEED:-} cold=${INIX_SB_LSD_COLD:-} out=$OUT" > "$FAKE_REG/lane-env.txt"
case "${FAKE_LANE:-ok}" in fail) echo "boot failed" >&2; exit 1 ;; esac
D=$OUT/sl/$SB_UDID/data/var/db/lsd; mkdir -p "$D"
echo main > "$D/com.apple.LaunchServices-33554481-v2.csstore"
echo hash1 > "$D/com.apple.LaunchServices-33554481-v2(223905ee~).csstore"
echo hash2 > "$D/com.apple.LaunchServices-33554481-v2(ade9d3c4~).csstore"
echo sysdata > "$D/SystemDataOnly-com.apple.LaunchServices-33554481-v2.csstore"
echo protect > "$D/com.apple.LaunchServicesAppProtectionStore.plist"
[ "${FAKE_LANE:-ok}" = incomplete ] || echo types > "$D/com.apple.LaunchServices.unregisteredtypes-1000.db"
echo dirty > "$D/com.apple.LaunchServices-33554481-v2.csstore.dirty"
echo journal > "$D/InstallJournal"
""" % UDID

ORAS = """#!/bin/sh
# fake oras: registry folder $FAKE_REG, one folder a tag, holding bundle.tgz
echo "$*" >> "$FAKE_REG/log"
[ -z "${FAKE_ORAS_FAIL:-}" ] || { echo "oras: connection refused" >&2; exit 1; }
tag() { echo "${1##*:}"; }
case "$1" in
manifest) [ -d "$FAKE_REG/$(tag "$4")" ] ;;
pull) mkdir -p "$5" && cp "$FAKE_REG/$(tag "$3")/bundle.tgz" "$5/bundle.tgz" ;;
push) mkdir -p "$FAKE_REG/$(tag "$3")" && cp bundle.tgz "$FAKE_REG/$(tag "$3")/bundle.tgz" ;;
login) ;;
*) echo "fake oras: $*" >&2; exit 2 ;;
esac
"""


class Rig:
    """a fake source tree, folders and an environment"""

    def __init__(self, tmp):
        self.tmp = tmp
        self.src = os.path.join(tmp, "src"); self.home = os.path.join(tmp, "scratch", "inix")
        self.reg = os.path.join(tmp, "reg"); os.makedirs(self.reg); os.makedirs(self.home)
        self.simroot = os.path.join(tmp, "simroot")
        for rel in subprocess.run(["sh", RECIPE, "files"], capture_output=True, text=True, cwd=REPO, check=True).stdout.split():
            write(self.src, rel, "fake %s\n" % rel)
        write(self.src, "scripts/darwinuser/sb865_linux.sh", LANE, 0o755)
        write(self.src, "scripts/ci/simroot-inputs.sh", "ASSET=x DMG=y SIMVER=27.0 SIMBUILD=24A434\n")
        shutil.copy(os.path.join(REPO, "scripts/darwinuser/sb865_seed.sh"), os.path.join(self.src, "scripts/darwinuser/sb865_seed.sh"))

    def root(self, name):
        r = os.path.join(self.tmp, "root-" + name); os.makedirs(os.path.join(r, "bin"), exist_ok=True)
        write(r, "bin/oras", ORAS, 0o755)
        return r

    def env(self, root, **kw):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "GITHUB_", "SB865_", "FAKE_"))}
        env.update(INIX_SB_SRC=self.src, INIX_SB_SEED_ROOT=root, INIX_SB_SEED_HOME=self.home, INIX_HOME=self.home, SIMROOT=self.simroot,
                   INIX_CI_REGISTRY="registry.example.invalid:5000", INIX_CI_REGISTRY_PLAIN_HTTP="1",
                   INIX_SB_KEY_SIMROOT="simroot-1", INIX_SB_KEY_DXROOT="dxroot-1", INIX_SB_KEY_DXQEMU="dxqemu-1", INIX_SB_KEY_XCODE="xcode-1", FAKE_REG=self.reg)
        env.update({k: v for k, v in kw.items() if v is not None})
        for k in [k for k, v in kw.items() if v is None]: env.pop(k, None)
        return env

    def run(self, cmd, root, recipe=RECIPE, **kw):
        return subprocess.run(["sh", recipe, cmd], capture_output=True, text=True, env=self.env(root, **kw), timeout=120)

    def key(self, root=None, **kw):
        p = self.run("key", root or self.root("k"), **kw)
        return p.stdout.strip() if p.returncode == 0 and len(p.stdout.strip()) == 32 else None

    def fake_reg_tags(self):
        return sorted(n for n in os.listdir(self.reg) if os.path.isdir(os.path.join(self.reg, n)))


def sub(path, old, new):
    text = open(path).read(); assert old in text, (path, old)
    with open(path, "w") as f: f.write(text.replace(old, new))


def copy_with(rig, tmp, rel, create=False):
    """a copy of the fake tree with one file appended to (or created, outside the key)"""
    d = os.path.join(tmp, "head-copy"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
    path = os.path.join(d, rel); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f: f.write("# head differs\n")
    return d


def registry_edit(rig, key, mutate):
    """open the bundle under the tag key, let mutate(dir) change its out/ folder, pack it again"""
    d = tempfile.mkdtemp(dir=rig.tmp)
    b = os.path.join(rig.reg, key, "bundle.tgz")
    with tarfile.open(b) as t: t.extractall(d, filter="tar")
    mutate(os.path.join(d, "out"))
    with tarfile.open(b, "w:gz") as t: t.add(os.path.join(d, "out"), arcname="out")
    shutil.rmtree(d)


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-sb-lsd-seed-", dir=os.environ.get("TMPDIR"))
    try:
        rig = Rig(tmp)
        base = rig.key()
        check("key: a 32 character hash", bool(base and re.fullmatch(r"[0-9a-f]{32}", base)))
        check("key: the same tree, the same key", rig.key() == base)
        copy = os.path.join(tmp, "copy"); shutil.copytree(rig.src, copy)
        check("key: a copy of the tree in another folder, the same key", rig.key(INIX_SB_SRC=copy) == base)

        # every file the key reads
        files = subprocess.run(["sh", RECIPE, "files"], capture_output=True, text=True, env=rig.env(rig.root("f")), check=True).stdout.split()
        check("key: the file list is not empty and holds the lane script, simlaunch.py and the simbridge source", len(files) > 10 and "scripts/darwinuser/sb865_linux.sh" in files
              and "scripts/darwinuser/simlaunch.py" in files and "scripts/darwinuser/dxengine.py" in files
              and any("simbridge" in f for f in files))
        for rel in files:
            d = os.path.join(tmp, "m"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
            with open(os.path.join(d, rel), "a") as f: f.write("# change\n")
            k = rig.key(INIX_SB_SRC=d)
            check("key: a change to %s changes the key" % rel, k not in (None, base))
        # 13.INIX-905 review: the dxrun source and its build script, setup.sh and the toolchain key shape the boot, and the dxqemu key does not cover them
        for rel in ("scripts/darwinuser/dxrun/bsd.c", "scripts/darwinuser/build.sh", ".github/actions/setup/setup.sh"):
            d = os.path.join(tmp, "rv"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
            with open(os.path.join(d, rel), "a") as f: f.write("# review edit\n")
            check("key: an edit to %s gives a new key" % rel, rig.key(INIX_SB_SRC=d) not in (None, base))
        d = os.path.join(tmp, "n"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d); write(d, "scripts/darwinuser/simbridge/new.m", "new\n")
        check("key: a new file in simbridge changes the key", rig.key(INIX_SB_SRC=d) not in (None, base))
        os.remove(os.path.join(d, "scripts/darwinuser/simbridge/new.m")); os.remove(os.path.join(d, "scripts/darwinuser/simbridge/simbridge.m"))
        check("key: a removed file in simbridge changes the key", rig.key(INIX_SB_SRC=d) not in (None, base))
        for name in ("SIMROOT", "DXROOT", "DXQEMU", "XCODE"):
            check("key: the %s key of its recipe changes the key" % ("toolchain" if name == "XCODE" else name.lower()), rig.key(**{"INIX_SB_KEY_" + name: "other"}) not in (None, base))
        check("key: the fixed INIX_HOME changes the key", rig.key(INIX_SB_SEED_HOME=os.path.join(tmp, "other")) not in (None, base))
        d = os.path.join(tmp, "u"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
        sub(os.path.join(d, "scripts/darwinuser/sb865_linux.sh"), "0000-4000-8000-000000000865", "0000-4000-8000-000000000866")
        check("key: another device identifier changes the key", rig.key(INIX_SB_SRC=d) not in (None, base))
        d = os.path.join(tmp, "os"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
        sub(os.path.join(d, "scripts/ci/simroot-inputs.sh"), "24A434", "24A999")
        check("key: another OS build changes the key", rig.key(INIX_SB_SRC=d) not in (None, base))
        d = os.path.join(tmp, "recipe", "scripts" + "/ci"); os.makedirs(d)
        for f in ("sb-lsd-seed-inputs.sh", "common.sh"): shutil.copy(os.path.join(HERE, f), d)
        check("key: the recipe copy in another folder, the same key", rig.key() == subprocess.run(["sh", os.path.join(d, "sb-lsd-seed-inputs.sh"), "key"], capture_output=True, text=True, env=rig.env(rig.root("r"))).stdout.strip())
        with open(os.path.join(d, "sb-lsd-seed-inputs.sh"), "a") as f: f.write("# comment-only\n\n")
        r_comment = subprocess.run(["sh", os.path.join(d, "sb-lsd-seed-inputs.sh"), "key"], capture_output=True, text=True, env=rig.env(rig.root("r")))
        check("key: a comment-only edit to the recipe keeps the key", r_comment.stdout.strip() == base)
        with open(os.path.join(d, "sb-lsd-seed-inputs.sh"), "a") as f: f.write(": change\n")
        r2 = subprocess.run(["sh", os.path.join(d, "sb-lsd-seed-inputs.sh"), "key"], capture_output=True, text=True, env=rig.env(rig.root("r")))
        check("key: a change to the recipe changes the key", len(r2.stdout.strip()) == 32 and r2.stdout.strip() != base)
        with open(os.path.join(d, "common.sh"), "a") as f: f.write("# comment-only\n\n")
        r_c_comment = subprocess.run(["sh", os.path.join(d, "sb-lsd-seed-inputs.sh"), "key"], capture_output=True, text=True, env=rig.env(rig.root("r")))
        check("key: a comment-only edit to common.sh keeps the key", r_c_comment.stdout.strip() == r2.stdout.strip())
        with open(os.path.join(d, "common.sh"), "a") as f: f.write(": change\n")
        r3 = subprocess.run(["sh", os.path.join(d, "sb-lsd-seed-inputs.sh"), "key"], capture_output=True, text=True, env=rig.env(rig.root("r")))
        check("key: a change to common.sh changes the key", len(r3.stdout.strip()) == 32 and r3.stdout.strip() not in (base, r2.stdout.strip()))
        d = os.path.join(tmp, "x"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d); os.remove(os.path.join(d, "scripts/darwinuser/fixtures/screenprobe.m"))
        p = subprocess.run(["sh", RECIPE, "key"], capture_output=True, text=True, env=rig.env(rig.root("x"), INIX_SB_SRC=d))
        check("key: a missing file gives no key", p.returncode != 0 and "missing" in p.stderr)
        d = os.path.join(tmp, "y"); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
        sub(os.path.join(d, "scripts/darwinuser/sb865_linux.sh"), "SB_UDID=", "SB_UDIX=")
        p = subprocess.run(["sh", RECIPE, "key"], capture_output=True, text=True, env=rig.env(rig.root("y"), INIX_SB_SRC=d))
        check("key: no SB_UDID line gives no key", p.returncode != 0 and "SB_UDID" in p.stderr)

        # build
        root = rig.root("b")
        p = rig.run("build", root, INIX_HOME=os.path.join(tmp, "elsewhere"), INIX_SB_LSD_SEED="/x")
        check("build: another INIX_HOME builds nothing, warns, exits 0", p.returncode == 0 and "WARNING" in p.stderr and not os.path.exists(os.path.join(root, "out")), p.stderr)
        p = rig.run("build", root, FAKE_LANE="fail")
        check("build: a failed cold boot builds nothing, warns, exits 0", p.returncode == 0 and "WARNING" in p.stderr and not os.path.exists(os.path.join(root, "out")), p.stderr)
        p = rig.run("build", root, FAKE_LANE="incomplete")
        check("build: an incomplete database builds nothing, warns, exits 0", p.returncode == 0 and "WARNING" in p.stderr and not os.path.exists(os.path.join(root, "out")), p.stderr)
        p = rig.run("build", root, INIX_SB_LSD_SEED="/must/not/reach/the/lane", INIX_SB_LSD_COLD="x")
        out = os.path.join(root, "out")
        names = sorted(os.listdir(os.path.join(out, "lsd"))) if os.path.isdir(os.path.join(out, "lsd")) else []
        check("build: a good boot gives the files of a first boot", p.returncode == 0 and len(names) == 6 and any("(hash" not in n and n.endswith("v2.csstore") for n in names)
              and any(n.startswith("SystemDataOnly-") for n in names) and sum("~" in n for n in names) == 2, "%s %s" % (names, p.stderr))
        check("build: .dirty and InstallJournal are not kept", not any(n.endswith(".dirty") or n == "InstallJournal" for n in names))
        info = open(os.path.join(out, "BUILDINFO")).read() if os.path.exists(os.path.join(out, "BUILDINFO")) else ""
        check("build: BUILDINFO names the key, home, device folder, identifier, SIMROOT, OS and every file with its hash",
              "key %s\n" % base in info and "home %s\n" % rig.home in info and "sl %s/consumer-ci/sb865/sl\n" % rig.home in info and "udid %s\n" % UDID in info
              and "simroot %s\n" % rig.simroot in info and "os SIMVER=27.0 SIMBUILD=24A434\n" in info and info.count("\nfile ") == len(names), info)
        lane_env = open(os.path.join(rig.reg, "lane-env.txt")).read().strip() if os.path.exists(os.path.join(rig.reg, "lane-env.txt")) else ""
        check("build: the lane script ran cold (no seed, no reason), 10 s alive, stopping after the launch, in the fixed folder",
              lane_env == "alive=10 stop=1 seed= cold= out=%s/consumer-ci/sb865" % rig.home, lane_env)
        check("build: the device folder under the fixed home is removed", not os.path.exists(os.path.join(rig.home, "consumer-ci/sb865")))

        # push, exists
        p = rig.run("exists", root)
        check("push: nothing in the registry before the push", p.returncode != 0)
        p = rig.run("push", root)
        check("push: the artefact lands under the key tag", p.returncode == 0 and rig.fake_reg_tags() == [base], "%s %s" % (p.stderr, rig.fake_reg_tags()))
        check("exists: found after the push", rig.run("exists", root).returncode == 0)
        stale = rig.root("stale"); shutil.copytree(out, os.path.join(stale, "out"))
        sub(os.path.join(stale, "out/BUILDINFO"), "key %s" % base, "key other")
        p = rig.run("push", stale)
        check("push: a seed of another key is not pushed (warning, exit 0)", p.returncode == 0 and "WARNING" in p.stderr and rig.fake_reg_tags() == [base])
        p = rig.run("push", rig.root("none"))
        check("push: nothing built, nothing pushed, exit 0", p.returncode == 0 and rig.fake_reg_tags() == [base])

        # apply: cold only in a release run (cold_boot) and in a pull request that changes a seed input; every other run seeds, a push to main included
        log = os.path.join(rig.reg, "log")
        def seeded(name, ev, **kw):
            r = rig.root("s-" + name)
            p = rig.run("apply", r, INIX_SB_EVENT=ev if ev else None, GITHUB_EVENT_NAME=None, **kw)
            check("apply: %s seeds" % name, p.returncode == 0 and p.stdout == "INIX_SB_LSD_SEED=%s/out\n" % r and "springboard seed: ready, key %s" % base in p.stderr, p.stdout + p.stderr)
        def cold_by_rule(name, ev, why, **kw):
            r = rig.root("r-" + name); open(log, "w").close()
            p = rig.run("apply", r, INIX_SB_EVENT=ev if ev else None, GITHUB_EVENT_NAME=None, **kw)
            check("apply: %s boots cold (%s), reads no registry, exit 0" % (name, why), p.returncode == 0 and p.stdout == "INIX_SB_LSD_COLD=%s\n" % why and "INIX_SB_LSD_SEED" not in p.stdout
                  and "springboard seed: cold (" in p.stderr and open(log).read() == "", p.stdout + p.stderr)
        seeded("a pull request that changes no seed input", "pull_request", INIX_SB_SEED_CHANGED="false")
        cold_by_rule("a pull request that changes a seed input", "pull_request", "this pull request changes a seed input", INIX_SB_SEED_CHANGED="true")
        p = rig.run("apply", rig.root("u"), INIX_SB_EVENT="pull_request", INIX_SB_SEED_CHANGED=None)
        check("apply: a pull request with no answer boots cold with a WARNING (a change is assumed)", p.returncode == 0 and p.stdout.startswith("INIX_SB_LSD_COLD=no answer on whether") and "WARNING" in p.stderr, p.stdout + p.stderr)
        for ev in ("push", "workflow_call", "schedule", "workflow_dispatch", ""):
            seeded("a '%s' run" % (ev or "unknown"), ev)
            seeded("a '%s' run whose seed-input answer is true (only a pull request reads it)" % (ev or "unknown"), ev, INIX_SB_SEED_CHANGED="true")
        for ev in ("workflow_dispatch", "push", "pull_request"):
            cold_by_rule("a '%s' release run (cold_boot true)" % ev, ev, "release run: cold_boot is set", INIX_SB_COLD_BOOT="true", INIX_SB_SEED_CHANGED="false")
        seeded("a manual run with cold_boot false", "workflow_dispatch", INIX_SB_COLD_BOOT="false")
        p = rig.run("apply", rig.root("ev"), INIX_SB_EVENT=None, GITHUB_EVENT_NAME="push")
        check("apply: GITHUB_EVENT_NAME push has no cold exception", p.stdout.startswith("INIX_SB_LSD_SEED="), p.stdout)
        check("apply: GITHUB_EVENT_NAME and INIX_SB_EVENT agree (the override wins)", rig.run("apply", rig.root("g2"), INIX_SB_EVENT="pull_request", GITHUB_EVENT_NAME="push", INIX_SB_SEED_CHANGED="true").stdout.startswith("INIX_SB_LSD_COLD="))
        r = rig.root("good")
        p = rig.run("apply", r, GITHUB_EVENT_NAME="pull_request", INIX_SB_SEED_CHANGED="false")
        check("apply: a pull_request with a good seed seeds", p.returncode == 0 and p.stdout == "INIX_SB_LSD_SEED=%s/out\n" % r and "springboard seed: ready, key %s" % base in p.stderr, p.stdout + p.stderr)

        # changed: the base's own key against this tree's key
        def base_tree(name, mutate=None, recipe=True):
            d = os.path.join(tmp, "base-" + name); shutil.rmtree(d, ignore_errors=True); shutil.copytree(rig.src, d)
            if recipe:
                ci_dir = os.path.join(d, "scripts" + "/ci")  # built, not spelled: avoids pulling all of scripts/ci into the runner footprint
                os.makedirs(ci_dir, exist_ok=True)
                for f in ("sb-lsd-seed-inputs.sh", "common.sh"): shutil.copy(os.path.join(HERE, f), os.path.join(ci_dir, f))
            if mutate: mutate(d)
            return d
        def changed(name, base_dir, head_src=None):
            kw = {"INIX_SB_SRC": head_src} if head_src else {}
            p = subprocess.run(["sh", RECIPE, "changed", base_dir], capture_output=True, text=True, env=rig.env(rig.root("ch"), **kw), timeout=120)
            return p.returncode, p.stdout.strip()
        check("changed: the same tree is seed_changed=false", changed("same", base_tree("same")) == (0, "seed_changed=false"))
        def edit(rel):
            def m(d):
                with open(os.path.join(d, rel), "a") as f: f.write("# base differs\n")
            return m
        # the key cases above change every file one by one; here a few of them, one of each kind, show that the base comparison sees what the key sees
        for rel in ("scripts/darwinuser/sb865_linux.sh", "scripts/darwinuser/dxrun/bsd.c", ".github/actions/setup/setup.sh", "scripts/darwinuser/simbridge/simbridge.m", "scripts/darwinuser/fixtures/lshost.c"):
            check("changed: a base that differs in %s is seed_changed=true" % rel, changed(rel, base_tree("f", edit(rel))) == (0, "seed_changed=true"))
        check("changed: a base with no recipe is seed_changed=true", changed("norecipe", base_tree("nr", recipe=False)) == (0, "seed_changed=true"))
        check("changed: a missing base folder is seed_changed=true", changed("nobase", os.path.join(tmp, "no-such-base")) == (0, "seed_changed=true"))
        check("changed: the head differs from the base in an input: seed_changed=true", changed("head", base_tree("h"), head_src=copy_with(rig, tmp, "scripts/darwinuser/dxrun/bsd.c")) == (0, "seed_changed=true"))
        check("changed: a head that changes a file outside the key (docs) is seed_changed=false", changed("docs", base_tree("d"), head_src=copy_with(rig, tmp, "docs/consumer-ci.md", create=True)) == (0, "seed_changed=false"))

        # the boot: sb865_seed.sh
        def boot(seed, sl, udid=UDID, cold=None):
            env = {"PATH": os.environ["PATH"], "S": seed, "SL": sl, "U": udid}
            if cold is not None: env["INIX_SB_LSD_COLD"] = cold
            return subprocess.run(["bash", "-c", '. "%s/scripts/darwinuser/sb865_seed.sh"; sb865_seed "$S" "$SL" "$U"' % rig.src], capture_output=True, text=True, env=env)
        sl = os.path.join(rig.home, "consumer-ci/sb865/sl")
        p = boot(os.path.join(r, "out"), sl)
        d = os.path.join(sl, UDID, "data/var/db/lsd")
        check("boot: a good seed logs `seeded KEY`", p.returncode == 0 and p.stdout == "springboard boot: seeded %s\n" % base and p.stderr == "", p.stdout + p.stderr)
        check("boot: the files are in the device's var/db/lsd, without .dirty or InstallJournal", sorted(os.listdir(d)) == names if os.path.isdir(d) else False)
        shutil.rmtree(os.path.join(rig.home, "consumer-ci"))
        p = boot(os.path.join(r, "out"), os.path.join(tmp, "another", "sl"))
        check("boot: another device folder gives `cold (REASON)` and a WARNING, copies nothing", p.returncode == 0 and p.stdout.startswith("springboard boot: cold (the seed was made for") and "WARNING" in p.stderr
              and not os.path.exists(os.path.join(tmp, "another")), p.stdout + p.stderr)
        p = boot(os.path.join(r, "out"), sl, udid="5B865000-0000-4000-8000-000000000001")
        check("boot: another device identifier gives cold and a WARNING", p.stdout.startswith("springboard boot: cold (") and "WARNING" in p.stderr and not os.path.exists(sl))
        seed = os.path.join(r, "out")
        partial = os.path.join(tmp, "partial-seed")
        shutil.copytree(seed, partial)
        metadata = os.path.join(partial, "BUILDINFO")
        with open(metadata) as f:
            info = f.readlines()
        omitted = "com.apple.LaunchServicesAppProtectionStore.plist"
        with open(metadata, "w") as f:
            f.writelines(line for line in info if not line.rstrip().endswith(omitted))
        os.unlink(os.path.join(partial, "lsd", omitted))
        p = boot(partial, sl)
        check("boot: a seed lacking a required store falls back to cold", "incomplete LaunchServices database" in p.stdout
              and not os.path.exists(sl), p.stdout + p.stderr)
        shutil.copytree(seed, partial, dirs_exist_ok=True)
        write(os.path.join(partial, "lsd"), "InstallJournal", "unused\n")
        p = boot(partial, sl)
        check("boot: unlisted seed files fall back to cold", "unlisted seed file InstallJournal" in p.stdout
              and not os.path.exists(sl), p.stdout + p.stderr)
        os.unlink(os.path.join(partial, "lsd", "InstallJournal"))
        extra = "com.apple.LaunchServices-33554481-v2(12345678~).csstore"
        payload = "another store\n"
        write(os.path.join(partial, "lsd"), extra, payload)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        write(partial, "BUILDINFO", "".join(info) + f"file {digest} {extra}")
        p = boot(partial, sl)
        check("boot: a valid unterminated BUILDINFO entry seeds", p.stdout == f"springboard boot: seeded {base}\n"
              and os.path.isfile(os.path.join(d, extra)), p.stdout + p.stderr)
        shutil.rmtree(os.path.join(rig.home, "consumer-ci"), ignore_errors=True)
        write(partial, "BUILDINFO", "".join(info) + f"file {'0' * 64} {extra}")
        p = boot(partial, sl)
        check("boot: a bad hash on an unterminated BUILDINFO entry falls back to cold",
              f"seed file {extra} is missing or changed" in p.stdout and not os.path.exists(sl), p.stdout + p.stderr)
        # a copy that fails halfway leaves nothing of the device: the cold boot starts as one with no seed
        fb = os.path.join(tmp, "failcp"); os.makedirs(fb); write(fb, "cp", "#!/bin/sh\nmkdir -p \"$4\"; echo half > \"$4/partial\"; exit 1\n", 0o755)
        env = {"PATH": fb + ":" + os.environ["PATH"], "S": os.path.join(r, "out"), "SL": sl, "U": UDID}
        p = subprocess.run(["bash", "-c", '. "%s/scripts/darwinuser/sb865_seed.sh"; sb865_seed "$S" "$SL" "$U"' % rig.src], capture_output=True, text=True, env=env)
        check("boot: a failed copy gives cold and a WARNING and removes the device folder it started", p.returncode == 0 and p.stdout.startswith("springboard boot: cold (the copy into") and "WARNING" in p.stderr
              and not os.path.exists(os.path.join(sl, UDID)), p.stdout + p.stderr + str(os.listdir(sl) if os.path.isdir(sl) else None))
        p = boot("", sl, cold="the push event keeps a real first boot")
        check("boot: no seed and a reason: `cold (REASON)`, no WARNING", p.stdout == "springboard boot: cold (the push event keeps a real first boot)\n" and p.stderr == "")
        p = boot("", sl)
        check("boot: no seed and no reason: `cold (no seed requested)`", p.stdout == "springboard boot: cold (no seed requested)\n")
        p = boot(os.path.join(tmp, "no-such-seed"), sl)
        check("boot: a missing seed folder gives cold and a WARNING, exit 0", p.returncode == 0 and p.stdout.startswith("springboard boot: cold (") and "WARNING" in p.stderr)

        # apply: a missing or stale seed is a cold boot with a WARNING, never a failure
        def cold_case(name, why, **kw):
            p = rig.run("apply", rig.root("c-" + name), GITHUB_EVENT_NAME="pull_request", INIX_SB_SEED_CHANGED="false", **kw)
            check("apply: %s: WARNING, cold, exit 0" % name, p.returncode == 0 and p.stdout.startswith("INIX_SB_LSD_COLD=") and "INIX_SB_LSD_SEED" not in p.stdout
                  and "WARNING" in p.stderr and why in p.stdout, p.stdout + p.stderr)
        saved = os.path.join(tmp, "reg-saved"); shutil.copytree(rig.reg, saved)
        shutil.rmtree(os.path.join(rig.reg, base)); cold_case("a seed missing in the registry", "no seed for key"); shutil.rmtree(rig.reg); shutil.copytree(saved, rig.reg)
        cold_case("oras fails", "no seed for key", FAKE_ORAS_FAIL="1")
        cold_case("another INIX_HOME", "INIX_HOME is", INIX_HOME=os.path.join(tmp, "elsewhere"))
        cold_case("another SIMROOT", "another SIMROOT", SIMROOT=os.path.join(tmp, "simroot-2"))
        cold_case("no SIMROOT", "another SIMROOT", SIMROOT=None)
        registry_edit(rig, base, lambda o: sub(os.path.join(o, "BUILDINFO"), "key %s" % base, "key 1234"))
        cold_case("a seed of another key under the tag", "not of key")
        shutil.rmtree(rig.reg); shutil.copytree(saved, rig.reg)
        registry_edit(rig, base, lambda o: os.remove(os.path.join(o, "lsd", names[0])))
        cold_case("a missing file", "is missing or changed")
        shutil.rmtree(rig.reg); shutil.copytree(saved, rig.reg)
        registry_edit(rig, base, lambda o: open(os.path.join(o, "lsd", names[1]), "a").write("changed"))
        cold_case("a changed file", "is missing or changed")
        shutil.rmtree(rig.reg); shutil.copytree(saved, rig.reg)
        registry_edit(rig, base, lambda o: sub(os.path.join(o, "BUILDINFO"), "sl %s" % sl, "sl /other/sl"))
        cold_case("another device folder in BUILDINFO", "the seed was made for")
        shutil.rmtree(rig.reg); shutil.copytree(saved, rig.reg)
        registry_edit(rig, base, lambda o: sub(os.path.join(o, "BUILDINFO"), "home %s" % rig.home, "home /other"))
        cold_case("another home in BUILDINFO", "another INIX_HOME")

        # the real lane script
        lane = open(os.path.join(REPO, "scripts/darwinuser/sb865_linux.sh")).read()
        m = re.search(r"^SB_UDID=([0-9A-F-]+)\s*$", lane, re.M)
        check("lane: sb865_linux.sh has a fixed, valid, upper-case SB_UDID", bool(m) and str(uuid.UUID(m.group(1))).upper() == m.group(1))
        check("lane: sim-launch gets --udid \"$SB_UDID\" and the seed is applied before it", 'sim-launch --udid "$SB_UDID" --springboard' in lane and lane.index("sb865_seed ") < lane.index("sim-launch --udid"))
        check("lane: the assertions are the same (deterministic readiness waits, settle window, terminated, last frame against the Mac's)",
              "ALIVE=${SB865_ALIVE:-60}" in lane
              and '--wait-log "screenprobe: t60 rbs "' in lane
              and '--wait-log "screenprobe: ax end "' in lane
              and "alive after $ALIVE s" in lane and "grep -q '^terminated$'" in lane and "imgcmp.py" in lane)
        real = subprocess.run(["sh", RECIPE, "key"], capture_output=True, text=True, cwd=REPO, env={"PATH": os.environ["PATH"]})
        check("lane: the recipe makes a key from the real tree", real.returncode == 0 and len(real.stdout.strip()) == 32, real.stderr)
        wf = open(os.path.join(REPO, ".github/workflows/consumer-setup.yml")).read()
        # Check workflow wiring without a YAML library in isolated Python.
        def job(text, name):
            m = re.search(r"^  %s:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)" % re.escape(name), text, re.M | re.S)
            return m.group(1) if m else ""

        sample, seed_sample = job(wf, "sample"), job(wf, "sample-seed")
        def needs(body):
            match = re.search(r"^    needs: \[([^\]]*)\]", body, re.M)
            return match.group(1).split(", ") if match else []

        check("wiring: only the seed sample matrix waits for sbseed",
              bool(needs(sample)) and "sbseed" not in needs(sample) and "sbseed" in needs(seed_sample)
              and "fromJSON(needs.scope.outputs.sample_lanes)" in sample
              and "fromJSON(needs.scope.outputs.seed_sample_lanes)" in seed_sample)
        sb = job(wf, "sbseed")
        check("wiring: the sbseed job is continue-on-error as a whole", bool(re.search(r"^    continue-on-error: true", sb, re.M)))
        apply = "sb-lsd-seed-inputs.sh apply"
        check("wiring: only seed consumers apply the seed before the sample check",
              apply not in sample and "sb-lsd-seed-inputs.sh exists" in sb
              and 0 <= seed_sample.find(apply) < seed_sample.find("sh examples/consumer-ci/check.sh"))
        scope = job(wf, "scope")
        check("wiring: scope plans lanes without computing the seed answer", "consumer-setup-scope.py --plan" in scope and "seed_changed" not in scope)
        check("wiring: the seed job computes the PR seed answer once, from HEAD^",
              "sb-lsd-seed-inputs.sh changed" in sb and "HEAD^" in sb
              and "seed_changed=true" in sb and "sb-lsd-seed-inputs.sh changed" not in seed_sample
              and "INIX_SB_SEED_CHANGED: ${{ needs.sbseed.outputs.seed_changed }}" in seed_sample)
        check("wiring: changed and unknown PR seeds skip the cache probe and the build",
              "seed_changed: ${{ steps.seed-scope.outputs.seed_changed }}" in sb
              and re.search(r"id: sbseed\n +if: .*steps\.seed-scope\.outputs\.seed_changed == 'false'", sb) is not None
              and sb.count("if: steps.sbseed.outputs.miss == 'true'") == 2)
        check("wiring: only PR seed preparation and pingshot need a two-commit checkout",
              "fetch-depth: ${{ github.event_name == 'pull_request' && 2 || 1 }}" in sb
              and "fetch-depth:" not in sample
              and "fetch-depth: ${{ matrix.lane == 'pingshot' && 2 || 1 }}" in seed_sample)
        calls = wf.split("  workflow_call:")[1].split("  workflow_dispatch:")[0]
        check("wiring: cold_boot is an input of workflow_call and of workflow_dispatch", "cold_boot:" in calls and "cold_boot:" in wf.split("  workflow_dispatch:")[1].split("concurrency:")[0])
        rel = open(os.path.join(REPO, ".github/workflows/release.yml")).read()
        rc = job(rel, "consumer-setup-cold")
        check("wiring: release.yml calls consumer-setup.yml with cold_boot true and the permissions it uses",
              "uses: ./.github/workflows/consumer-setup.yml" in rc and re.search(r"^      cold_boot: true", rc, re.M) is not None and "id-token: write" in rc and "contents: read" in rc)
        check("wiring: release.yml and consumer-setup.yml have no schedule trigger", "schedule:" not in rel.split("jobs:")[0] and "schedule:" not in wf.split("jobs:")[0])
        paths = wf.split("  pull_request:")[1].split("  workflow_call:")[0]
        keydirs = re.search(r"^DIRS=\"([^\"]*)\"", open(RECIPE).read(), re.M).group(1).split()
        check("wiring: every folder the seed key reads is in the pull_request paths", all(("      - %s/**" % d) in paths for d in keydirs), str([d for d in keydirs if ("      - %s/**" % d) not in paths]))
        keyfiles = re.search(r"^FILES=\"(.*?)\"\n", open(RECIPE).read(), re.M | re.S).group(1).split()
        pats = re.findall(r"^      - (\S+)$", paths, re.M)
        def covered(f):  # GitHub path filter: * stays in a folder, ** crosses folders
            for pat in pats:
                rx = re.escape(pat).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*")
                if re.fullmatch(rx, f): return True
            return False
        check("wiring: every file the seed key reads is in the pull_request paths", all(covered(f) for f in keyfiles), str([f for f in keyfiles if not covered(f)]))

        # pingshot-lane.sh: SL resolution, symlink/path safety, seed validation, and evidence() log copy
        pingshot_lane = os.path.join(REPO, "scripts/render/pingshot-lane.sh")
        ps_base = os.path.join(tmp, "pingshot-sl")
        os.makedirs(ps_base)
        ps_app = os.path.join(ps_base, "PingApp.app")
        write(ps_app, "PingApp", "x")
        ps_ref = os.path.join(ps_base, "empty-ref")
        os.makedirs(ps_ref)
        ps_simroot = os.path.join(ps_base, "simroot")
        os.makedirs(ps_simroot)
        ps_stub = os.path.join(ps_base, "sim-launch")
        write(ps_base, "sim-launch", """#!/bin/sh
set -eu
udid=""
shot=""
while [ $# -gt 0 ]; do
  case "$1" in
    --udid) udid=$2; shift 2 ;;
    --screenshot) shot=$2; shift 2 ;;
    *) shift ;;
  esac
done
printf '%s\\n' "$SIM_LAUNCH_HOME" > "$(dirname "$shot")/seen-sl.txt"
logs=$SIM_LAUNCH_HOME/$udid/Logs
mkdir -p "$logs"
printf 'PingApp: foreground frame rendered\\nsim_launch_home=%s\\n' "$SIM_LAUNCH_HOME" > "$logs/launch-dev.inix.pingapp.log"
printf 'png' > "$shot"
printf 'screenshot %s 1206x2622\\n' "$shot"
""", 0o755)

        def make_seed_for_home(seed_dir, home_path):
            shutil.copytree(seed, seed_dir)
            target_sl = os.path.join(home_path, "consumer-ci", "sb865", "sl")
            sub(os.path.join(seed_dir, "BUILDINFO"), "home %s\n" % rig.home, "home %s\n" % home_path)
            sub(os.path.join(seed_dir, "BUILDINFO"), "sl %s\n" % sl, "sl %s\n" % target_sl)
            return target_sl

        def run_pingshot(case_name, seed_dir, inix_home):
            case_dir = os.path.join(ps_base, case_name)
            out_dir = os.path.join(case_dir, "out")
            ev_dir = os.path.join(case_dir, "evidence")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "PINGSHOT_", "SB865_"))}
            env.update(
                INIX_SIM_LAUNCH=ps_stub,
                INIX_SIMBRIDGE="x",
                INIX_SIM_FRAMEBUFFER="x",
                SIMROOT=ps_simroot,
                PINGSHOT_REF_DIR=ps_ref,
                INIX_SIM_EVIDENCE_DIR=ev_dir,
                SB865_EVICT_WAIT="10",
            )
            if inix_home is not None:
                env["INIX_HOME"] = inix_home
            if seed_dir is not None:
                env["INIX_SB_LSD_SEED"] = seed_dir
            p = subprocess.run(["bash", pingshot_lane, ps_app, out_dir], capture_output=True, text=True, env=env, timeout=60)
            seen_path = os.path.join(out_dir, "seen-sl.txt")
            seen_sl = open(seen_path).read().strip() if os.path.isfile(seen_path) else ""
            ev_log_path = os.path.join(ev_dir, "pingshot", "launch-dev.inix.pingapp.log")
            ev_log = open(ev_log_path).read() if os.path.isfile(ev_log_path) else ""
            return p, out_dir, seen_sl, ev_log

        # 1. Valid BUILDINFO sl path with valid seed adopts SL=$seed_sl, restores seed, and copies evidence log from $SL
        valid_home = os.path.join(ps_base, "home-valid")
        os.makedirs(valid_home)
        valid_seed = os.path.join(ps_base, "seed-valid")
        valid_sl = make_seed_for_home(valid_seed, valid_home)
        p, out_dir, seen_sl, ev_log = run_pingshot("valid", valid_seed, valid_home)
        restored_lsd = os.path.join(valid_sl, UDID, "data/var/db/lsd")
        check("pingshot: valid BUILDINFO sl adopts seed SL, restores seed, and copies evidence log",
              p.returncode == 0 and seen_sl == valid_sl
              and ("springboard boot: seeded %s\n" % base) in p.stdout
              and os.path.isdir(restored_lsd) and sorted(os.listdir(restored_lsd)) == names
              and ("sim_launch_home=%s\n" % valid_sl) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r} ev={ev_log!r}")

        # 2. Trailing slash on INIX_HOME: normalises cleanly for valid seed, rejects root '/' and '//' in BUILDINFO
        ts_home = os.path.join(ps_base, "home-trailing-slash")
        os.makedirs(ts_home)
        ts_seed = os.path.join(ps_base, "seed-trailing-slash")
        ts_sl = make_seed_for_home(ts_seed, ts_home)
        p, out_dir, seen_sl, ev_log = run_pingshot("inix-home-trailing-slash-valid", ts_seed, ts_home + "/")
        check("pingshot: trailing slash on INIX_HOME normalises for valid seed",
              p.returncode == 0 and seen_sl == ts_sl and ("springboard boot: seeded %s\n" % base) in p.stdout
              and ("sim_launch_home=%s\n" % ts_sl) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        ts_bad_seed = os.path.join(ps_base, "seed-trailing-slash-bad")
        make_seed_for_home(ts_bad_seed, ts_home)
        sub(os.path.join(ts_bad_seed, "BUILDINFO"), "sl %s\n" % ts_sl, "sl %s//consumer-ci/sb865/sl\n" % ts_home)
        ts_sentinel = os.path.join(ts_sl, "keep")
        write(ts_sl, "keep", "untouched\n")
        p, out_dir, seen_sl, ev_log = run_pingshot("inix-home-trailing-slash-double", ts_bad_seed, ts_home + "/")
        check("pingshot: trailing slash on INIX_HOME rejects double-slash sl without deleting outside OUT/sl",
              p.returncode == 0 and seen_sl == os.path.join(out_dir, "sl")
              and "springboard boot: cold (" in p.stdout and os.path.isfile(ts_sentinel)
              and ("sim_launch_home=%s\n" % os.path.join(out_dir, "sl")) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        root_seed = os.path.join(ps_base, "seed-root-home")
        make_seed_for_home(root_seed, ts_home)
        sub(os.path.join(root_seed, "BUILDINFO"), "sl %s\n" % ts_sl, "sl /consumer-ci/sb865/sl\n")
        p, out_dir, seen_sl, ev_log = run_pingshot("inix-home-root", root_seed, "/")
        check("pingshot: root INIX_HOME='/' falls back to OUT/sl",
              p.returncode == 0 and seen_sl == os.path.join(out_dir, "sl")
              and "springboard boot: cold (" in p.stdout
              and ("sim_launch_home=%s\n" % os.path.join(out_dir, "sl")) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        # 3. Rejection + cold-boot fallback with ZERO deletion outside OUT/sl for malformed/unsafe paths
        rej_home = os.path.join(ps_base, "home-reject")
        os.makedirs(rej_home)
        rej_sl = os.path.join(rej_home, "consumer-ci", "sb865", "sl")
        rej_sentinel = os.path.join(rej_sl, "keep")
        write(rej_sl, "keep", "untouched\n")
        victim_dir = os.path.join(rej_home, "consumer-ci", "victim")
        victim_sentinel = os.path.join(victim_dir, "keep")
        write(victim_dir, "keep", "untouched\n")
        swift_dir = os.path.join(rej_home, "swift-sdks", "foo")
        swift_sentinel = os.path.join(swift_dir, "keep")
        write(swift_dir, "keep", "untouched\n")

        bad_sl_cases = [
            ("dotdot", "%s/consumer-ci/sb865/../victim" % rej_home, victim_sentinel),
            ("double-slash", "%s//consumer-ci/sb865/sl" % rej_home, rej_sentinel),
            ("dot-segment", "%s/consumer-ci/./sb865/sl" % rej_home, rej_sentinel),
            ("trailing-slash", "%s/consumer-ci/sb865/sl/" % rej_home, rej_sentinel),
            ("non-seed-subpath", "%s/swift-sdks/foo" % rej_home, swift_sentinel),
        ]
        for label, bad_sl, sentinel in bad_sl_cases:
            bad_seed = os.path.join(ps_base, "seed-bad-" + label)
            make_seed_for_home(bad_seed, rej_home)
            sub(os.path.join(bad_seed, "BUILDINFO"), "sl %s\n" % rej_sl, "sl %s\n" % bad_sl)
            p, out_dir, seen_sl, ev_log = run_pingshot("reject-" + label, bad_seed, rej_home)
            expected_sl = os.path.join(out_dir, "sl")
            check("pingshot: rejects %s sl path, falls back to OUT/sl, zero deletion outside OUT/sl" % label,
                  p.returncode == 0 and seen_sl == expected_sl
                  and "springboard boot: cold (" in p.stdout
                  and os.path.isfile(sentinel) and os.path.isfile(rej_sentinel)
                  and ("sim_launch_home=%s\n" % expected_sl) in ev_log,
                  f"rc={p.returncode} seen={seen_sl!r} sentinel={os.path.isfile(sentinel)} out={p.stdout!r} err={p.stderr!r}")

        # 4. Symlink escaping INIX_HOME (both leaf sl symlink and intermediate consumer-ci symlink)
        ext_victim = os.path.join(ps_base, "external-victim")
        ext_sentinel = os.path.join(ext_victim, "keep")
        write(ext_victim, "keep", "untouched\n")
        sym_leaf_home = os.path.join(ps_base, "home-sym-leaf")
        os.makedirs(os.path.join(sym_leaf_home, "consumer-ci", "sb865"))
        os.symlink(ext_victim, os.path.join(sym_leaf_home, "consumer-ci", "sb865", "sl"))
        sym_leaf_seed = os.path.join(ps_base, "seed-sym-leaf")
        make_seed_for_home(sym_leaf_seed, sym_leaf_home)
        p, out_dir, seen_sl, ev_log = run_pingshot("reject-symlink-leaf", sym_leaf_seed, sym_leaf_home)
        expected_sl = os.path.join(out_dir, "sl")
        check("pingshot: rejects leaf symlink escaping INIX_HOME without deleting target",
              p.returncode == 0 and seen_sl == expected_sl
              and "springboard boot: cold (" in p.stdout
              and os.path.islink(os.path.join(sym_leaf_home, "consumer-ci", "sb865", "sl"))
              and os.path.isfile(ext_sentinel)
              and ("sim_launch_home=%s\n" % expected_sl) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        ext_parent = os.path.join(ps_base, "external-parent")
        ext_parent_sentinel = os.path.join(ext_parent, "sb865", "sl", "keep")
        write(os.path.join(ext_parent, "sb865", "sl"), "keep", "untouched\n")
        sym_parent_home = os.path.join(ps_base, "home-sym-parent")
        os.makedirs(sym_parent_home)
        os.symlink(ext_parent, os.path.join(sym_parent_home, "consumer-ci"))
        sym_parent_seed = os.path.join(ps_base, "seed-sym-parent")
        make_seed_for_home(sym_parent_seed, sym_parent_home)
        p, out_dir, seen_sl, ev_log = run_pingshot("reject-symlink-parent", sym_parent_seed, sym_parent_home)
        expected_sl = os.path.join(out_dir, "sl")
        check("pingshot: rejects intermediate symlink escaping INIX_HOME without deleting target",
              p.returncode == 0 and seen_sl == expected_sl
              and "springboard boot: cold (" in p.stdout
              and os.path.islink(os.path.join(sym_parent_home, "consumer-ci"))
              and os.path.isfile(ext_parent_sentinel)
              and ("sim_launch_home=%s\n" % expected_sl) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        # 5. Unreadable / malformed BUILDINFO (including many `sl ` lines to verify no SIGPIPE under set -euo pipefail)
        many_seed = os.path.join(ps_base, "seed-many-sl")
        make_seed_for_home(many_seed, rej_home)
        with open(os.path.join(many_seed, "BUILDINFO"), "w") as f:
            f.write(("sl %s/consumer-ci/sb865/not-the-sl-padding-0123456789abcdef\n" % rej_home) * 5000)
        p, out_dir, seen_sl, ev_log = run_pingshot("reject-many-sl-lines", many_seed, rej_home)
        expected_sl = os.path.join(out_dir, "sl")
        check("pingshot: many sl lines in BUILDINFO do not trigger SIGPIPE and fall back to OUT/sl",
              p.returncode == 0 and seen_sl == expected_sl
              and "springboard boot: cold (" in p.stdout and os.path.isfile(rej_sentinel),
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        unreadable_seed = os.path.join(ps_base, "seed-unreadable")
        make_seed_for_home(unreadable_seed, rej_home)
        unreadable_bi = os.path.join(unreadable_seed, "BUILDINFO")
        os.chmod(unreadable_bi, 0o000)
        try:
            p, out_dir, seen_sl, ev_log = run_pingshot("reject-unreadable-buildinfo", unreadable_seed, rej_home)
            expected_sl = os.path.join(out_dir, "sl")
            # Under non-root, chmod 000 makes BUILDINFO unreadable; under root, it remains readable.
            if os.geteuid() != 0:
                check("pingshot: unreadable BUILDINFO falls back to OUT/sl without crashing or deleting outside OUT/sl",
                      p.returncode == 0 and seen_sl == expected_sl
                      and "springboard boot: cold (" in p.stdout and os.path.isfile(rej_sentinel),
                      f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")
        finally:
            os.chmod(unreadable_bi, 0o644)

        dir_bi_seed = os.path.join(ps_base, "seed-dir-buildinfo")
        make_seed_for_home(dir_bi_seed, rej_home)
        os.unlink(os.path.join(dir_bi_seed, "BUILDINFO"))
        os.makedirs(os.path.join(dir_bi_seed, "BUILDINFO"))
        p, out_dir, seen_sl, ev_log = run_pingshot("reject-dir-buildinfo", dir_bi_seed, rej_home)
        expected_sl = os.path.join(out_dir, "sl")
        check("pingshot: malformed (directory) BUILDINFO falls back to OUT/sl without deleting outside OUT/sl",
              p.returncode == 0 and seen_sl == expected_sl
              and "springboard boot: cold (" in p.stdout and os.path.isfile(rej_sentinel),
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        # 6. Invalid/mismatched seed with valid sl path does not adopt SL or delete existing files in $INIX_HOME/consumer-ci/sb865/sl
        mismatch_seed = os.path.join(ps_base, "seed-invalid-hash")
        make_seed_for_home(mismatch_seed, rej_home)
        with open(os.path.join(mismatch_seed, "lsd", names[0]), "a") as f:
            f.write("tampered")
        p, out_dir, seen_sl, ev_log = run_pingshot("reject-invalid-seed", mismatch_seed, rej_home)
        expected_sl = os.path.join(out_dir, "sl")
        check("pingshot: invalid/tampered seed keeps OUT/sl and does not delete existing seed SL",
              p.returncode == 0 and seen_sl == expected_sl
              and "springboard boot: cold (" in p.stdout and os.path.isfile(rej_sentinel)
              and ("sim_launch_home=%s\n" % expected_sl) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")

        mismatch_udid_seed = os.path.join(ps_base, "seed-mismatched-udid")
        make_seed_for_home(mismatch_udid_seed, rej_home)
        sub(os.path.join(mismatch_udid_seed, "BUILDINFO"), "udid %s\n" % UDID, "udid 5B865000-0000-4000-8000-000000000001\n")
        p, out_dir, seen_sl, ev_log = run_pingshot("reject-mismatched-udid", mismatch_udid_seed, rej_home)
        expected_sl = os.path.join(out_dir, "sl")
        check("pingshot: mismatched UDID seed keeps OUT/sl and does not delete existing seed SL",
              p.returncode == 0 and seen_sl == expected_sl
              and "springboard boot: cold (" in p.stdout and os.path.isfile(rej_sentinel)
              and ("sim_launch_home=%s\n" % expected_sl) in ev_log,
              f"rc={p.returncode} seen={seen_sl!r} out={p.stdout!r} err={p.stderr!r}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d check(s) failed" % len(fails) if fails else "all checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
