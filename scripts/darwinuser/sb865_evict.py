#!/usr/bin/env python3
"""10.INIX-908: drop the page cache of the setup's files before the sb865 lane.

The setup step writes the roots (about 20 GB) into the job's pod just before the lane. Their page cache fills the pod's
memory limit (CI memory.peak is 24 GiB on pass and fail, the lane needs about 3 GiB), so the kernel must reclaim it
while SpringBoard opens the app. This tells the kernel that the files' cached pages are not needed
(posix_fadvise POSIX_FADV_DONTNEED). It needs no privilege. DONTNEED drops the clean pages and starts the writeback of the dirty
pages without a wait, so a second pass drops the pages that became clean. No sync: syncfs waits, in state D, for the writeback of
the whole file system (every pod on the node), and a signal cannot stop it (24 Nov 2026 test on a Linux node: sync -f still in
wb_wait_for_completion after 9 min under `timeout 120`). The lane reads back the pages it uses.

  sb865_evict.py DIR...     prints one line: files, bytes and seconds; exit status 0 also when a file cannot be opened
  sb865_evict.py --self-test
"""
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import tempfile
import time


CHUNK_SIZE = 512


def _iter_regular_files(dirs):
    stack = list(dirs)
    while stack:
        top = stack.pop()
        try:
            it = os.scandir(top)
        except OSError:
            continue
        try:
            with it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            yield entry.path
                    except OSError:
                        continue
        except OSError:
            continue


def _evict_chunk(paths, measure_size):
    files = size = 0
    for p in paths:
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            files += 1
            if measure_size:
                size += os.fstat(fd).st_size
        except OSError:
            pass
        finally:
            os.close(fd)
    return files, size


def _evict_paths(paths, measure_size=True, workers=None, chunk_size=CHUNK_SIZE):
    if not paths:
        return 0, 0
    if workers is None:
        workers = min(4, os.cpu_count() or 1)
    chunks = [paths[i:i + chunk_size] for i in range(0, len(paths), chunk_size)]
    if workers <= 1 or len(chunks) <= 1:
        files = size = 0
        for chunk in chunks:
            cf, cs = _evict_chunk(chunk, measure_size)
            files += cf
            size += cs
        return files, size
    files = size = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for cf, cs in pool.map(lambda c: _evict_chunk(c, measure_size), chunks):
            files += cf
            size += cs
    return files, size


def evict(dirs, *, return_paths=False):
    paths = list(_iter_regular_files(dirs))
    files, size = _evict_paths(paths, measure_size=True)
    if return_paths:
        return files, size, paths
    return files, size


def self_test():
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
        os.makedirs(os.path.join(d, "a/b"))
        for i, rel in enumerate(["x", "a/y", "a/b/z"]):
            with open(os.path.join(d, rel), "wb") as f:
                f.write(b"\0" * (4096 * (i + 1)))
        os.symlink(os.path.join(d, "x"), os.path.join(d, "a/link"))
        files, size = evict([d])
        assert (files, size) == (3, 4096 * 6), (files, size)
        files2, size2, paths = evict([d], return_paths=True)
        assert (files2, size2) == (3, 4096 * 6) and len(paths) == 3, (files2, size2, paths)
        p2_files, p2_size = _evict_paths(paths, measure_size=False, workers=2)
        assert (p2_files, p2_size) == (3, 0), (p2_files, p2_size)
        pool_files, pool_size = _evict_paths(paths, measure_size=True, workers=2, chunk_size=1)
        assert (pool_files, pool_size) == (3, 4096 * 6), (pool_files, pool_size)
        pool2_files, pool2_size = _evict_paths(paths, measure_size=False, workers=2, chunk_size=1)
        assert (pool2_files, pool2_size) == (3, 0), (pool2_files, pool2_size)
        assert evict([os.path.join(d, "missing")]) == (0, 0)
    print("sb865_evict: self-test ok")


def main(argv):
    if argv == ["--self-test"]:
        self_test()
        return 0
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    t0 = time.monotonic()
    files, size, paths = evict(argv, return_paths=True)
    t1 = time.monotonic()
    _evict_paths(paths, measure_size=False)  # second pass: drop pages whose writeback pass 1 started
    print(f"sb865: page cache evict {files} files, {size} bytes: pass 1 {t1 - t0:.1f} s, pass 2 {time.monotonic() - t1:.1f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
