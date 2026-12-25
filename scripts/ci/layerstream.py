#!/usr/bin/env python3
"""10.INIX-848: one registry layer on its way from `oras blob fetch` to zstd and tar (layer_pull in common.sh): copies stdin to stdout,
hashes it, prints progress, and ends a stream that stalls.
    layerstream.py LABEL SIZE SUMFILE [STALL_S] [EVERY_S] [STATUSFILE]
  - every EVERY_S seconds (default 30) a line on stderr: "LABEL: 3.1 of 6.9 GB, 7.8 MB/s, about 8 min left"
  - STATUSFILE (if given) holds the latest of those lines, so a job that waits for this one's lock can show it
  - SUMFILE gets the sha256 of what was read (hex) once stdin ends
  - no byte for STALL_S seconds (default 120): a line "LABEL: no data for N s at X of Y GB: stalled", exit 3 (its pipes close: the
    fetch gets SIGPIPE, tar sees a short stream, and the caller retries)
  - stdout closed early (zstd or tar failed): exit 1
Exit 0 when stdin ended (the caller compares SUMFILE with the layer's digest and the byte count with SIZE)."""
import hashlib
import os
import select
import sys
import time


def gb(n):
    return "%.1f" % (n / 1e9)


def main(label, size, sumfile, stall=120.0, every=30.0, status=None):
    size, stall, every = int(size), float(stall), float(every)
    h = hashlib.sha256()
    fin, fout = sys.stdin.fileno(), sys.stdout.fileno()
    n, t0 = 0, time.monotonic()
    last_data = last_line = t0
    while True:
        r, _, _ = select.select([fin], [], [], min(every, stall, 5.0))
        now = time.monotonic()
        if r:
            b = os.read(fin, 1 << 20)
            if not b:
                break
            h.update(b)
            try:
                view = memoryview(b)
                while view:
                    view = view[os.write(fout, view):]
            except BrokenPipeError:
                print("%s: the unpack stopped reading at %s of %s GB" % (label, gb(n), gb(size)), file=sys.stderr, flush=True)
                return 1
            n += len(b)
            last_data = now
        elif now - last_data >= stall:
            print("%s: no data for %d s at %s of %s GB: stalled" % (label, now - last_data, gb(n), gb(size)), file=sys.stderr, flush=True)
            return 3
        if now - last_line >= every:
            rate = n / max(now - t0, 1e-3)
            left = (size - n) / rate if rate > 0 and size > n else 0
            line = "%s: %s of %s GB, %.1f MB/s, about %d min left" % (label, gb(n), gb(size), rate / 1e6, (left + 59) // 60)
            print(line, file=sys.stderr, flush=True)
            if status:
                # 10.INIX-877: one temp file per stream (the 4 layers share STATUSFILE), and a failed write never ends the stream
                part = "%s.%d.part" % (status, os.getpid())
                try:
                    with open(part, "w") as f:
                        f.write(line + "\n")
                    os.replace(part, status)
                except OSError:
                    try:
                        os.unlink(part)
                    except OSError:
                        pass
            last_line = now
    with open(sumfile, "w") as f:
        f.write("%s %d\n" % (h.hexdigest(), n))
    print("%s: %s GB in %d s" % (label, gb(n), time.monotonic() - t0), file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:7]))
