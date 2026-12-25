#!/usr/bin/env python3
"""4.INIX-509: list and extract single files of Xcode_27.app in the public Cirrus image (lazy layer reader of lazy_sdks.py, nothing else is downloaded).

  python3 -I scripts/sdk/xcode_files.py ls  PATH            # PATH below Xcode_27.app/Contents, e.g. Applications/"Icon Composer.app"/Contents/Frameworks
  python3 -I scripts/sdk/xcode_files.py get PATH OUTFILE    # one regular file
Needs INIX_PYDEPS (pyfsapfs, pyliblzfse). Use systemd-run --user --scope -p IOWeight=10."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import lazy_sdks as L, apfs_extract as A, lazy_xcode as X

def volume(layers=6):
    import pyfsapfs
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), int(os.environ.get("INIX_LAZY_LAYERS", layers)))
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    return next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME), reg

def many(lines):
    """stdin lines `ls<TAB>PATH` or `get<TAB>PATH<TAB>OUTFILE`: one session (one layer download) for all of them."""
    vol, reg = volume()
    for ln in lines:
        w = ln.rstrip("\n").split("\t")
        if len(w) < 2: continue
        e = vol.get_file_entry_by_path(f"{X.XCODE}/{w[1]}"); print(">>", *w, flush=True)
        if e is None: print("not found"); continue
        if w[0] == "ls": [print(e.get_sub_file_entry(i).name, e.get_sub_file_entry(i).size) for i in range(e.number_of_sub_file_entries)]
        else:
            os.makedirs(os.path.dirname(os.path.abspath(w[2])), exist_ok=True)
            open(w[2], "wb").write(A.read_file(e))
    print("downloaded", reg.down)

def main(a):
    vol, reg = volume(); e = vol.get_file_entry_by_path(f"{X.XCODE}/{a[1]}")
    if e is None: sys.exit("not found")
    if a[0] == "ls": [print(e.get_sub_file_entry(i).name, e.get_sub_file_entry(i).size) for i in range(e.number_of_sub_file_entries)]
    else:
        open(a[2], "wb").write(A.read_file(e))
    print("downloaded", reg.down, file=sys.stderr)

if __name__ == "__main__" and sys.argv[1:] == ["many"]: many(sys.stdin)
elif __name__ == "__main__" and len(sys.argv) in (3, 4): main(sys.argv[1:])
else: sys.exit(__doc__) if __name__ == "__main__" else None
