#!/usr/bin/env python3
"""10.INIX-825: the entry lists of the trimmed simulator runtime (simroot-cache.sh pack).

python3 -I simroot_trim.py ROOT OUTDIR    ROOT is a pulled simroot (root/ of simroot-inputs.sh pull: RuntimeRoot/, Developer/, .inix-simroot).
Writes OUTDIR/layer-N.list (NUL-separated paths relative to ROOT, directories included, for tar --no-recursion) and prints a summary.

Trim: in every folder that holds .lproj folders, the non-English ones go when an English one stays (en.lproj, en_*.lproj such as en_CA, en_GB,
Base.lproj, English.lproj); a folder whose localisations are all non-English keeps them all. That is what a Mac runtime with those localisations
missing looks like: Foundation's bundle lookup falls back to the development region (en). 74 % of the runtime's 577k files were non-English .lproj
content, and the pull was bound by the number of files written, not by bytes (55 s for those files alone on NVMe).
Split: LAYERS below, by path prefix, so the layers unpack in parallel into disjoint trees. The text of this file is in the artefact's tag: any
change here repacks it.
"""
import os, sys

# (name, path prefixes relative to ROOT); the first match wins, the last layer takes the rest
LAYERS = [
    ("dyld-cache", ["RuntimeRoot/System/Library/Caches/com.apple.dyld"]),
    ("private-a-l", ["RuntimeRoot/System/Library/PrivateFrameworks/" + c for c in "ABCDEFGHIJKL"]),
    ("private-m-z", ["RuntimeRoot/System/Library/PrivateFrameworks/"]),
    ("rest", [""]),
]


def english(name):
    base = name[: -len(".lproj")]
    return base in ("en", "Base", "English") or base.startswith("en_") or base.startswith("en-")


def main(root, out):
    os.makedirs(out, exist_ok=True)
    lists = [open(os.path.join(out, f"layer-{i}.list"), "wb") for i in range(len(LAYERS))]
    count = [0] * len(LAYERS)
    dropped_dirs = dropped_files = kept_all = 0

    def put(rel):
        for i, (_, prefixes) in enumerate(LAYERS):
            if any(rel == p.rstrip("/") or rel.startswith(p) for p in prefixes):
                lists[i].write(rel.encode("utf-8", "surrogateescape") + b"\0"); count[i] += 1
                return

    for top, dirs, files in os.walk(root):
        rel = os.path.relpath(top, root)
        if rel != ".":
            put(rel)
        lp = [d for d in dirs if d.endswith(".lproj") and not os.path.islink(os.path.join(top, d))]
        if lp:
            if any(english(d) for d in lp):
                for d in lp:
                    if not english(d):
                        dropped_dirs += 1
                        dropped_files += sum(len(f) for _, _, f in os.walk(os.path.join(top, d)))
                        dirs.remove(d)
            else:
                kept_all += 1
        for d in dirs:    # symlinks to folders are not walked into; list them as entries
            if os.path.islink(os.path.join(top, d)):
                put(os.path.normpath(os.path.join(rel, d)))
        for f in files:
            put(os.path.normpath(os.path.join(rel, f)))
    for f in lists:
        f.close()
    print(f"simroot trim: dropped {dropped_dirs} non-English .lproj folders ({dropped_files} files); {kept_all} folders kept all their localisations"
          " (none English)")
    for (name, _), n in zip(LAYERS, count):
        print(f"simroot trim: layer {name}: {n} entries")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
