#!/usr/bin/env python3
"""10.INIX-938: offline self-test of the cache key of xcode-inputs.sh (python3 -I selftest_xcode_key.py; about 1 s, exits 1 on a failure).

The key names the pushed bundle (downloads, pydeps, lazy-stats.json). A file that only runs after the unpack must never be in it:
a one-line edit to darwin_bundle.py once changed the key and five lanes pulled a new 2 GB bundle. The test copies the real recipe and the
files it hashes into a folder, then checks:
  stable    the same files give the same key, also from a copy in another folder
  after     an edit to darwin_bundle.py, to darwin-ld64-trampoline.sh or to the pull arm of xcode-inputs.sh keeps the key (they run after the unpack)
  before    an edit to a real bundle input changes the key: the build and push arms, common.sh, pip-fsapfs.txt and each build script of scripts/sdk
  proof     no code line of the build arm or of the build scripts names darwin_bundle or the trampoline, the push arm packs exactly the three bundle paths,
            and the lines the key leaves out (from `pull)` to the `*)` arm) hold the pull arm and no other arm
"""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CI = ("xcode-inputs.sh", "linux-host.sh", "common.sh", "pip-fsapfs.txt", "darwin_bundle.py", "darwin-ld64-trampoline.sh")
SDK = ("xcode_images.py", "lazy_sdks.py", "lazy_xcode.py", "sdkextract.py", "apfs_extract.py", "tart_reassemble.py")
fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


def tree(dest):
    for d, names in (("scripts/ci", CI), ("scripts/sdk", SDK)):
        os.makedirs(os.path.join(dest, d), exist_ok=True)
        for n in names:
            shutil.copy(os.path.join(REPO, d, n), os.path.join(dest, d, n))


def key(root):
    env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_")}
    p = subprocess.run(["sh", os.path.join(root, "scripts/ci/xcode-inputs.sh"), "key"], capture_output=True, text=True, env=env, timeout=60)
    k = p.stdout.strip()
    if p.returncode or not re.fullmatch(r"[0-9a-f]{32}", k):
        fails.append(f"key failed: rc={p.returncode} {p.stderr.strip()}")
    return k


def append(root, rel, text):
    with open(os.path.join(root, rel), "a") as f:
        f.write(text)


def edited(tmp, name, fn):
    d = os.path.join(tmp, name); shutil.rmtree(d, ignore_errors=True); tree(d); fn(d); return d


def arm(path, name):
    """the lines of one `name)` arm of the case in xcode-inputs.sh, up to the next arm"""
    out, on = [], False
    for line in open(path).read().splitlines():
        if re.match(r"^[a-z*]+\)", line):
            on = line.startswith(name + ")")
        if on:
            out.append(line)
    return out


def sed_keep(path):
    """what the sed of key() prints"""
    p = subprocess.run(["sed", r"/^pull)$/,/^\*)/{/^\*)/!d;}", path], capture_output=True, text=True, timeout=60)
    return p.stdout.splitlines()


def code(lines):
    return [l for l in lines if not l.lstrip().startswith("#")]


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-xcode-key-", dir=os.environ.get("TMPDIR"))
    try:
        base_dir = os.path.join(tmp, "base"); tree(base_dir)
        base = key(base_dir)
        check("stable: same files, same key", key(base_dir) == base)
        other = os.path.join(tmp, "other"); shutil.copytree(base_dir, other)
        check("stable: a copy in another folder, same key", key(other) == base)
        for rel in ("scripts/ci/darwin_bundle.py", "scripts/ci/darwin-ld64-trampoline.sh"):
            d = edited(tmp, "a", lambda d, rel=rel: append(d, rel, "# change\n"))
            check(f"after: an edit to {os.path.basename(rel)} keeps the key", key(d) == base)
            d = edited(tmp, "a", lambda d, rel=rel: os.remove(os.path.join(d, rel)))
            check(f"after: a missing {os.path.basename(rel)} keeps the key", key(d) == base)
        text = open(os.path.join(base_dir, "scripts/ci/xcode-inputs.sh")).read()
        check("after: the real recipe has a pull arm to edit", "\npull)\n" in text)
        def rewrite(d, old, new):
            open(os.path.join(d, "scripts/ci/xcode-inputs.sh"), "w").write(text.replace(old, new, 1))
        d = edited(tmp, "p", lambda d: rewrite(d, "\npull)\n", "\npull)\n  : an edit to the pull arm\n"))
        check("after: an edit to the pull arm of xcode-inputs.sh keeps the key", key(d) == base)
        for rel in ("scripts/ci/common.sh", "scripts/ci/linux-host.sh", "scripts/ci/pip-fsapfs.txt", *("scripts/sdk/" + n for n in SDK)):
            delta = "\n: change\n" if rel.endswith(".sh") else "\n# change\n"
            d = edited(tmp, "b", lambda d, rel=rel, delta=delta: append(d, rel, delta))
            check(f"before: an edit to {rel} changes the key", key(d) != base)
        d = edited(tmp, "cm", lambda d: append(d, "scripts/ci/common.sh", "\n# comment-only edit\n\n"))
        check("after: a comment-only edit to common.sh keeps the key", key(d) == base)
        for what, old, new in (("the build arm", "\nbuild)\n", "\nbuild)\n  : an edit to the build arm\n"),
                               ("the push arm", "\npush) ", "\npush) : an edit to the push arm; "),
                               ("a pin above the case", "LZFSE_SHA=", "LZFSE_SHA=0")):
            d = edited(tmp, "c", lambda d, old=old, new=new: rewrite(d, old, new))
            check(f"before: an edit to {what} of xcode-inputs.sh changes the key", old in text and key(d) != base)
        # proof: the build path does not read the two files, and the push arm packs the bundle only
        names = re.compile(r"darwin_bundle|darwin-ld64-trampoline")
        for n in ("build",):
            hit = [l for l in code(arm(os.path.join(base_dir, "scripts/ci/xcode-inputs.sh"), n)) if names.search(l)]
            check(f"proof: the {n} arm of xcode-inputs.sh does not name them", not hit)
        for n in SDK:
            hit = [l for l in code(open(os.path.join(base_dir, "scripts/sdk", n)).read().splitlines()) if names.search(l)]
            check(f"proof: scripts/sdk/{n} does not name them", not hit)
        push = " ".join(arm(os.path.join(base_dir, "scripts/ci/xcode-inputs.sh"), "push"))
        m = re.search(r"pack_push\s+\S+\s+(.*?)\s*;;", push)
        check("proof: the push arm packs exactly downloads, pydeps and lazy-stats.json", m is not None and m.group(1).split() == ["downloads", "pydeps", "lazy-stats.json"])
        # what the key leaves out: the lines from `pull)` up to the `*)` arm. They must hold the pull arm and nothing else, or a new arm put there would be unhashed
        lines = text.splitlines()
        i = lines.index("pull)"); j = next(n for n in range(i + 1, len(lines)) if lines[n].startswith("*)"))
        dropped = lines[i:j]
        labels = [l for l in dropped if re.match(r"^[A-Za-z*|_-]+\)", l)]
        check("proof: the lines the key leaves out hold the pull arm only", labels == ["pull)"] and not any(re.search(r"pack_push|oras push|\bpush\b", l) for l in code(dropped)))
        kept = sed_keep(os.path.join(base_dir, "scripts/ci/xcode-inputs.sh"))
        check("proof: the sed leaves out exactly those lines", kept == lines[:i] + lines[j:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if fails:
        print(f"FAILED: {len(fails)}"); return 1
    print("xcode-inputs key self-test passed"); return 0


if __name__ == "__main__":
    sys.exit(main())
