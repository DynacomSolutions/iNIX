#!/usr/bin/env python3
"""9.INIX-585: keep what Apple's assetutil and CoreUI printed in an actool-oracle run (scopes payload234, radiosity239, tvos240), so compare_coreui_234/237/239.py run offline in CI.
  python3 -I scripts/assets/coreui_fixture.py RUN.log OUT.log.gz [PATH_REGEX]
PATH_REGEX keeps only the sections of the matching paths (radiosity239 prints the pixels of 137 cars; compare_coreui_239.py reads 8).
Keeps the assetutil, coreui and texture sections between their =====BEGIN and =====END markers, and those markers (radiosity239 also prints the cars, base64, which stay out). The job, step and time columns of `gh run view --log` become fixed text, so the comparers read the file
as they read a run log and the fixture does not change with the run's clock. Stdlib only."""
import gzip, re, sys
PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t\S+ ")
KIND_BEGIN, KIND_END = re.compile(r"=====BEGIN (assetutil|coreui|texture) "), re.compile(r"=====END (assetutil|coreui|texture) ")
def main(src, dst, only=None):
    keep, depth, n = [], 0, 0
    for line in open(src, errors="replace"):
        text = PREFIX.sub("", line.rstrip("\n")).replace("﻿", "")
        m = KIND_BEGIN.search(text)
        if m and "%s" not in text: depth = 1 if not only or re.search(only, text) else 0
        if depth: keep.append("-\t-\t- " + text); n += 1
        if KIND_END.search(text) and "%s" not in text: depth = 0
    with open(dst, "wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as z: z.write(("\n".join(keep) + "\n").encode())
    print(f"{dst}: {n} lines")
    return 0 if n else 1
if __name__ == "__main__": sys.exit(main(*sys.argv[1:4]) if len(sys.argv) in (3, 4) else __doc__)
