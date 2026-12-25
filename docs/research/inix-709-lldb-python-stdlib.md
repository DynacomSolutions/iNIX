# INIX-709: the Darwin root carries Python3.framework's standard library, so lldb's stderr equals the Mac's

Row 10.INIX-709 follows 10.INIX-705. Under dxrun with `DXRUN_TASKPORTS=1`, lldb's 22 command outputs already equalled the Mac's, but its stderr did not. lldb's embedded Python printed its path configuration and a `NameError` per command. The Mac's stderr is empty.

Result:

1. **lldb's stderr is empty under dxrun, as on the Mac.** `lldb705.py compare` now counts each run's stderr as one more output. It gives **24 of 24** over the 2 committed runs (`docs/research/artifacts/inix-705/dx-lldb705.txt` against `mac-lldb705.txt`, Mac run 42130746849). 4 more local runs gave 48 of 48. The rc is 0 on both sides.
2. **Two things were missing from the root, both shipped by Apple:**
   - the standard library of Xcode's Python, `Applications/Xcode_27.app/Contents/Developer/Library/Frameworks/Python3.framework/Versions/3.9/lib/python3.9` (1635 files, 40.8 MB, including `lib-dynload` and `site-packages`);
   - `/usr/share/terminfo` from the system volume (2684 files, 2.9 MB).
3. **The root lists fetch them**, from the public Cirrus `macos-tahoe-xcode:27` tart image, like every other root file:
   - `scripts/darwinuser/root/data.txt`: `closure` of `Developer/usr/bin/lldb` (lldb, `LLDB.framework` and the `Python3` image with its `Resources`, as 10.INIX-701 fetched them by hand), then `tree` of `lib/python3.9`;
   - `scripts/darwinuser/root/system.txt`: `tree /usr/share/terminfo`.

Black-box: lldb, `LLDB.framework` and `Python3.framework` run as Apple ships them. Nothing was disassembled, decompiled, patched or symbolicated. The missing files were found from dxrun's own trace (`DXRUN_TRACE`: the paths of calls that returned `ENOENT`) and from the text lldb printed. Python's search order is that of CPython 3.9's open-source `Modules/getpath.c`.

## 1. What was missing

**Python's standard library.** The root held only what `closure` of lldb fetches: `Python3.framework/Versions/3.9/Python3` and its `Resources`. Under `DXRUN_TRACE=1`, `lldb -b -o 'script print(42)'` looked for Python's landmark, `lib/python3.9/site.py` (or `.pyc`), in these places (`docs/research/artifacts/inix-709/enoent-before.txt`):

- the framework directory, `.../Python3.framework/Versions/3.9/lib/python3.9/`;
- each parent of the program, `Developer/usr/bin/lib/python3.9/` up to `/Applications/lib/python3.9/`;
- the build-time prefix, `/Applications/Xcode.app/Contents/Developer/Library/Frameworks/Python3.framework/Versions/3.9`.

None existed. Python then fell back to the build-time prefix, which is why stderr named `/Applications/Xcode.app` and not `Xcode_27.app`. It printed:

- `Could not find platform independent libraries <prefix>` (and `dependent`, and the `$PYTHONHOME` hint);
- its path configuration;
- a `NameError` for `lldb` and `run_one_line` for each command, because `import lldb` had failed.

On the tart image, `Versions/3.9/lib/` holds `libpython3.9.dylib`, `pkgconfig` and `python3.9`. The image has no `/Applications/Xcode.app`, so the framework directory is the one place to fill.

**terminfo.** With the standard library in place, stderr became two lines:

```
No entry for terminal type "xterm-256color";
using dumb terminal settings.
```

The trace showed `~/.terminfo` and `/usr/share/terminfo` missing. macOS ships `/usr/share/terminfo` on its sealed system volume. With it in the root, stderr is empty, with `TERM=xterm-256color` set as here.

**After.** `docs/research/artifacts/inix-709/enoent-after.txt` lists what is still `ENOENT` under the same trace. Each item is either absent on the tart image too, or a cache miss:

- dyld's `@rpath` search for `Python3`;
- Python's optional files: `pyvenv.cfg`, `Modules/Setup.local`, `pybuilddir.txt`, `lib/python39.zip`;
- the extension-module forms of a package's `__init__`;
- the site directories (`~/Library/Python/3.9`, `/Library/Python/3.9`, `AppleInternal`);
- Apple's bytecode cache under `$HOME/Library/Caches/com.apple.python`. Nothing was written there or into the root.

## 2. The comparison

`lldb705.py compare` adds `<stderr>` to each run's outputs. A run now has 12: `target create` and the 10 commands as before, and stderr.

- stderr lines are normalised for paths and pids only: an absolute path becomes `<path>`, and `process N`, `pid N` and `[N]` lose the number. The command outputs keep 705's normaliser.
- `lldb705.py selftest` checks the stderr normaliser (path, pid, text kept) and catches a fifth broken copy: one Python error line added to stderr.

## 3. Reproduce

On <ci-node>, with 705's root and the layer cache of 10.INIX-701, both hard-linked:

```sh
W=/var/tmp/inix-709
cp -al /var/tmp/inix-705/troot $W/troot; cp -al /var/tmp/inix-701/layers $W/layers
sh scripts/darwinuser/build.sh $W/bin/dxrun; sh scripts/darwinuser/dxtrap/build.sh $W/bin/dxtrap.so
export INIX_PYDEPS=/var/tmp/inix-643/pydeps INIX_LIBLZFSE=/var/tmp/inix-643/lib/liblzfse.so INIX_LAYER_CACHE=$W/layers
# the three new lines of root/system.txt and root/data.txt (fetchroot.sh runs them with the rest)
tail -1 scripts/darwinuser/root/system.txt | sed "s#\$ROOT#$W/troot#g" | python3 -I scripts/darwinuser/sysvol.py many
tail -2 scripts/darwinuser/root/data.txt | sed "s#\$ROOT#$W/troot#g" | SYSVOL_NAME=Data python3 -I scripts/darwinuser/sysvol.py many
DXRUN=$W/bin/dxrun DXTRAP=$W/bin/dxtrap.so DXROOT=$W/troot QEMU=.../qemu-11.1.3-inix/bin/qemu-aarch64 \
  python3 -I scripts/darwinuser/lldb705.py run $W/dx.txt 2
python3 -I scripts/darwinuser/lldb705.py compare docs/research/artifacts/inix-705/mac-lldb705.txt $W/dx.txt
```

Each fetch ran in a `systemd-run --user --scope -p IOWeight=10` with a timeout. The layers were all in the cache (`downloaded 0`). The three lines were also run into an empty directory (`$W/listroot`), and the files they gave equal those used for the runs.

## Files

- `scripts/darwinuser/root/data.txt`, `scripts/darwinuser/root/system.txt`: the three lines.
- `scripts/darwinuser/lldb705.py`: stderr in the comparison, its normaliser and self-test.
- `docs/research/artifacts/inix-705/dx-lldb705.txt`: the dxrun evidence, re-run on the new root.
- `docs/research/artifacts/inix-709/enoent-before.txt`, `enoent-after.txt`: the Python and terminfo paths that were `ENOENT`.
- `docs/research/inix-705-dxrun-task-ports.md`: result 4 and the stderr limit now point here.
- `scripts/capability-matrix/stages.json`: the macOS run stage's limits.
