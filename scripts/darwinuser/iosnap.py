#!/usr/bin/env python3
"""Capture the latest complete swapchain dump from a `sim-launch --springboard` device.

With `--io-screenshots`, also reproduce the Mac's Dynamic Island behaviour (14.INIX-920).
On the Mac, CoreSimulatorBridge does this for each screenshot (R3 58s, Mac run 44156243387): it sets SpringBoard's SBSuppressDynamicIslandCompletely live
through cfprefsd, SpringBoard drops the Dynamic Island, backboardd redraws, the host reads that frame, and the bridge clears the key. The device here starts
without the key. The CoreSimulatorBridge stand-in (scripts/darwinuser/simbridge) writes and clears it on a request file in the device's control folder.

backboardd's SimFramebuffer stand-in (scripts/darwinuser/simfb) writes the frame submitted last at the NEXT swap begin, so a frame file always shows the
screen one frame late. With INIX_SFB_KEEP it keeps the last frames as numbered files (sfbframe-PID-seq-N.raw, written whole and renamed), so this tool takes
the first frame written after a request, however many frames follow it:
  1. island.set: the key is written. The first frame written after the request shows the last frame submitted before it (the island is in it): the "before"
     frame. The frames after it show the island going.
  2. The screen rests (no new frame for a few seconds). Then island.clear: the key goes. The first frame written after that request shows the last frame
     submitted while the key was set: the screenshot, without the island.
  3. The screenshot must differ from the "before" frame, and only in the top quarter of the screen. If not, the island did not change (SpringBoard was
     slow, or the key had no effect) and the tool fails (exit 1): the caller may try again.
The device state file (DEVICE/sim-launch.json) names the control folder, frame folder, initial writer PID and screen size.
The device's launch log identifies the current writer if backboardd restarts.

  python3 -I scripts/darwinuser/iosnap.py --self-test
  python3 -I scripts/darwinuser/iosnap.py screenshot SIM_LAUNCH_HOME UDID PATH [--before PATH]       (what simctl.py io calls)
"""
import errno, json, os, re, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)  # python3 -I leaves out the script's folder
import sfbraw2png
STATE = "sim-launch.json"
FRAME_MTIME_MARGIN_TICKS = 2
SEQ = re.compile(r"^sfbframe-(\d+)-seq-(\d+)\.raw$")


class SnapError(Exception): pass


def proc_stat_fields(pid):
    """Read fields 3 onward, after the parenthesised process name."""
    with open(f"/proc/{pid}/stat", "rb") as f:
        raw = f.read()
    end = raw.rfind(b")")
    if end < 0:
        raise IndexError("missing process name delimiter")
    return raw[end + 1:].split()


def live_task(pid):
    """A thread of process PID that still runs, or None. A program whose main thread called dispatch_main() (visionOS's wakeboardd does) lives on in
    its other threads. Linux then shows the main thread as a zombie and gives no command line for it."""
    for tid in sorted(map(int, os.listdir(f"/proc/{pid}/task")), key=lambda t: t != pid):
        try:
            if proc_stat_fields(f"{pid}/task/{tid}")[0] not in (b"Z", b"X"):
                return tid
        except (OSError, IndexError):  # it ended just now
            pass
    return None


def pid_alive(pid):
    if not 0 < pid < 2**31:
        return False
    if sys.platform == "linux":
        try:
            return live_task(pid) is not None
        except FileNotFoundError:
            return False
        except (OSError, IndexError):
            pass
    try: os.kill(pid, 0)
    except PermissionError: return True
    except OSError: return False
    return True


def device_state(home, udid):
    """The state sim-launch wrote for a device that runs now; SnapError when there is none."""
    p = os.path.join(home, udid, STATE)
    try:
        with open(p) as f:
            st = json.load(f)
        pid = st["pid"]
        if type(pid) is not int or pid <= 0 or not st["frameDir"] or len(st["size"]) != 2:
            raise ValueError("invalid screenshot state")
        frame_pid = st.get("framePid")
        if type(frame_pid) is not int or not 0 < frame_pid < 2**31:
            raise ValueError("invalid frame writer PID")
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise SnapError(f"{udid}: cannot read sim-launch screenshot state ({p}): {e}") from e
    if not pid_alive(pid):
        raise SnapError(f"the sim-launch of {udid} (pid {pid}) is not running")
    return st


def frame_writer_belongs_to_launch(pid, launcher_pid, executable):
    """Check the guest executable and the Linux parent chain back to sim-launch."""
    try:
        # dxrun puts the guest executable after --, including when started by QEMU.
        with open(f"/proc/{pid}/task/{live_task(pid)}/cmdline", "rb") as f:
            argv = f.read().split(b"\0")
        if argv[argv.index(b"--") + 1] != os.fsencode(executable):
            return False
        # A restarted job can have its own session. It still descends from sim-launch.
        while pid > 1 and pid != launcher_pid:
            if not pid_alive(pid):
                return False
            pid = int(proc_stat_fields(pid)[1])
    except (OSError, IndexError, ValueError):
        return False
    return pid == launcher_pid


def boot_time_epoch():
    """Return the boot time in wall-clock seconds, or None if sampling stalls."""
    max_span = FRAME_MTIME_MARGIN_TICKS / os.sysconf("SC_CLK_TCK")
    for name in ("CLOCK_BOOTTIME", "CLOCK_MONOTONIC"):
        clock = getattr(time, name, None)
        if clock is None:
            continue
        try:
            for _ in range(8):
                before = time.clock_gettime(clock)
                wall = time.time()
                after = time.clock_gettime(clock)
                if after - before <= max_span:
                    return wall - 0.5 * (before + after)
            return None
        except OSError as e:
            if e.errno not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
                raise
    with open("/proc/stat", "rb") as f:
        return next(int(line.split()[1]) for line in f if line.startswith(b"btime "))


def current_frame_writer(st):
    """Return the verified writer PID, start ticks and earliest plausible frame mtime."""
    try:
        executable = st["frameExecutable"]
        pid = sfbraw2png.frame_writer_pid(st["launchLog"], executable)
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise SnapError(f"cannot read the backboardd frame writer from the launch log: {e}") from e
    if pid is None:
        raise SnapError("the launch log has no backboardd frame writer")
    if not pid_alive(pid):
        raise SnapError(f"the backboardd frame writer (pid {pid}) is not running")
    try:
        start_ticks = int(proc_stat_fields(pid)[19])  # Field 22, starttime.
        if not frame_writer_belongs_to_launch(pid, st["pid"], executable):
            raise SnapError(f"the backboardd frame writer (pid {pid}) does not belong to this sim-launch")
        if int(proc_stat_fields(pid)[19]) != start_ticks:
            raise SnapError("backboardd restarted while verifying the frame writer")
        ticks_per_second = os.sysconf("SC_CLK_TCK")
        boot_time = boot_time_epoch()
    except (OSError, IndexError, ValueError, StopIteration) as e:
        raise SnapError(f"cannot read the backboardd frame writer start time (pid {pid})") from e
    if boot_time is None:
        raise SnapError(f"cannot sample the boot time for the backboardd frame writer (pid {pid})")
    # Allow two ticks for the kernel clock used to timestamp a new file.
    return pid, start_ticks, boot_time + max(0, start_ticks - FRAME_MTIME_MARGIN_TICKS) / ticks_per_second


def seq_frames(frame_dir, *, frame_pid, min_mtime=None):
    """Return (submit number, path) pairs for the selected writer, sorted by submit number."""
    try: names = os.listdir(frame_dir)
    except OSError: return []
    frames = []
    for n in names:
        m = SEQ.match(n)
        if not m or int(m.group(1)) != frame_pid:
            continue
        path = os.path.join(frame_dir, n)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if sfbraw2png.frame_is_fresh(mtime, min_mtime):
            frames.append((int(m.group(2)), path))
    return sorted(frames)


def top_seq(frame_dir, *, frame_pid, min_mtime=None):
    f = seq_frames(frame_dir, frame_pid=frame_pid, min_mtime=min_mtime)
    return f[-1][0] if f else 0


def request(ctl, name, wait, drop=True):
    """Create the request file CTL/NAME and wait for CTL/NAME.done. On a timeout the request file is removed when DROP is true (a late set must not take
    effect), else it stays for the bridge (a clear must still happen)."""
    done = os.path.join(ctl, name + ".done")
    try: os.unlink(done)
    except OSError: pass
    tmp = os.path.join(ctl, name + ".req"); open(tmp, "w").close(); os.replace(tmp, os.path.join(ctl, name))
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try: float(open(done).read().split()[0]); return
        except (OSError, ValueError, IndexError): time.sleep(0.1)
    if drop:
        try: os.unlink(os.path.join(ctl, name))
        except OSError: pass
    raise SnapError("the CoreSimulatorBridge stand-in did not answer %s in %g s (is the app on screen? is the device up?)" % (name, wait))


def wait_frame(frame_dir, after, wait, what, *, frame_pid, min_mtime=None):
    """The first kept frame with a submit number above AFTER: (number, path). SnapError after WAIT seconds."""
    end = time.monotonic() + wait
    while True:
        for n, p in seq_frames(frame_dir, frame_pid=frame_pid, min_mtime=min_mtime):
            if n > after: return n, p
        if time.monotonic() >= end: raise SnapError("backboardd kept no frame after the %s in %g s (%s)" % (what, wait, frame_dir))
        time.sleep(0.2)


def wait_quiet(frame_dir, quiet, wait, *, frame_pid, min_mtime=None):
    """Wait until no new frame has come for QUIET seconds (SpringBoard has finished redrawing); at most WAIT seconds. True when it came quiet."""
    end = time.monotonic() + min(wait, 120)
    last, since = top_seq(frame_dir, frame_pid=frame_pid, min_mtime=min_mtime), time.monotonic()
    while time.monotonic() < end:
        cur = top_seq(frame_dir, frame_pid=frame_pid, min_mtime=min_mtime)
        if cur != last: last, since = cur, time.monotonic()
        elif time.monotonic() - since >= quiet: return True
        time.sleep(0.25)
    return False


def read_frame(path):
    try:
        data, w, h, bpr, _ = sfbraw2png.read_frame(path)
    except (OSError, ValueError) as e:
        raise SnapError(str(e)) from e
    return data, w, h, bpr


def island_effect(pre_path, shot_path):
    """Check that the screenshot differs from the "before" frame, and only in the top quarter of the screen (the Dynamic Island)."""
    a, w1, h1, b1 = read_frame(pre_path); b, w2, h2, b2 = read_frame(shot_path)
    if (w1, h1, b1) != (w2, h2, b2): raise SnapError("the two frames have different sizes")
    cut = 20 + (h1 // 4) * b1
    if a[20:] == b[20:]: raise SnapError("the frame after the key was set equals the frame before it: the Dynamic Island did not change (the key had no effect yet)")
    if a[cut:] != b[cut:]: raise SnapError("the frame after the key was set differs from the frame before it below the top quarter of the screen (the screen was not at rest)")


def convert(raw, dest, size):
    try:
        w, h, _, _ = sfbraw2png.convert(raw, dest, size=size)
    except (OSError, ValueError) as e:
        raise SnapError(str(e)) from e
    return w, h


def latest_screenshot(st, dest):
    """Write the latest completed swapchain frame."""
    frame_dir = st["frameDir"]
    try:
        frame_pid, _, min_mtime = current_frame_writer(st)
        frame = sfbraw2png.newest_frame(frame_dir, frame_pid=frame_pid, min_mtime=min_mtime)
    except FileNotFoundError:
        frame = None
    except OSError as e:
        raise SnapError(str(e)) from e
    if frame is None:
        raise SnapError(f"no completed swapchain frame in {frame_dir}")
    return convert(frame, dest, st["size"])


def say(msg):
    sys.stderr.write("iosnap: %s %s\n" % (time.strftime("%H:%M:%S"), msg)); sys.stderr.flush()


def screenshot(home, udid, dest, before=None, wait=120, quiet=5.0):
    """Write the device's screen as a PNG and return its dimensions.

    If the bridge is enabled, hide the Dynamic Island during capture and then restore it.
    With BEFORE, also write the frame from before the bridge hid the island.
    """
    st = device_state(home, udid)
    if not st.get("ctl"):
        return latest_screenshot(st, dest)
    with tempfile.TemporaryDirectory(prefix="iosnap-") as work:
        return island_screenshot(st, dest, before, wait, quiet, os.path.join(work, "before.raw"))


def island_screenshot(st, dest, before, wait, quiet, pre_raw):
    ctl, fd, size = st["ctl"], st["frameDir"], tuple(st["size"])
    frame_pid, start_ticks, min_mtime = current_frame_writer(st)
    frame_filter = dict(frame_pid=frame_pid, min_mtime=min_mtime)
    if not seq_frames(fd, **frame_filter): raise SnapError("backboardd keeps no numbered frames in %s (the device did not start with --io-screenshots, or no frame came yet)" % fd)
    failed = True
    try:
        s0 = top_seq(fd, **frame_filter)
        say("island.set requested (frame %d)" % s0)
        request(ctl, "island.set", wait)
        n_pre, pre = wait_frame(fd, s0, wait, "island.set", **frame_filter)  # the last frame submitted before the request: the island is in it
        say("the frame before is frame %d" % n_pre)
        with open(pre, "rb") as a, open(pre_raw, "wb") as b: b.write(a.read())   # kept: the ring removes old frames
        if before: convert(pre_raw, before, size)
        if not wait_quiet(fd, quiet, wait, **frame_filter): say("the screen did not come to rest in %g s: going on" % min(wait, 120))
        say("at rest")
        failed = False
    finally:
        # always: a failed screenshot (also a set that got no answer: the bridge may write the key late) must not leave the island off.
        # A failure of the clear itself must not hide the first error, so it is raised only when nothing else failed.
        try:
            s1 = top_seq(fd, **frame_filter)
            say("island.clear requested (frame %d)" % s1)
            request(ctl, "island.clear", wait, drop=False)
        except SnapError as e:
            if not failed: raise
            say("island.clear: %s" % e)   # the first error is the one raised
    n_shot, shot = wait_frame(fd, s1, wait, "island.clear", **frame_filter)  # the last frame submitted while the key was set
    say("the screenshot is frame %d" % n_shot)
    island_effect(pre_raw, shot)
    # Clock sampling can change the cutoff between lookups. Compare the process identity.
    current_pid, current_start_ticks, _ = current_frame_writer(st)
    if (current_pid, current_start_ticks) != (frame_pid, start_ticks):
        raise SnapError("backboardd restarted during screenshot capture")
    wh = convert(shot, dest, size)
    wait_quiet(fd, quiet, wait, **frame_filter)           # the island is back before the next call
    return wh


def self_test():
    import shutil, struct, threading
    from unittest.mock import mock_open, patch
    bad = []
    base = tempfile.mkdtemp(prefix="iosnap-test.")
    try:
        home = os.path.join(base, "home"); udid = "0" * 8 + "-0000-0000-0000-" + "0" * 12
        ctl = os.path.join(base, "ctl"); fd = os.path.join(base, "frames"); os.makedirs(ctl); os.makedirs(fd); os.makedirs(os.path.join(home, udid))
        try: device_state(home, udid); bad.append("a device with no state file was accepted")
        except SnapError: pass
        writer = os.getpid()
        proc_stat = b"123 (writer ) test) S " + b"0 " * 18 + b"125"
        with patch("builtins.open", mock_open(read_data=proc_stat)):
            if proc_stat_fields(123)[19] != b"125":
                bad.append("the process name changed which field contains starttime")
        log_path = os.path.join(base, "launch.log")
        executable = "/runtime/usr/libexec/backboardd"
        with open(log_path, "w") as f:
            f.write(f"lshost: spawned {executable} pid {writer}\n")
        state = {"pid": writer, "ctl": ctl, "frameDir": fd, "framePid": writer, "size": [2, 8],
                 "launchLog": log_path, "frameExecutable": executable}
        state_path = os.path.join(home, udid, STATE)
        with open(state_path, "w") as f:
            json.dump(state, f)
        if device_state(home, udid)["size"] != [2, 8]: bad.append("the state file was not read")
        with open(state_path, "w") as f:
            json.dump(dict(state, pid=2**31 - 1), f)
        try: device_state(home, udid); bad.append("a device whose sim-launch is gone was accepted")
        except SnapError: pass
        if seq_frames(fd, frame_pid=writer) or top_seq(fd, frame_pid=writer) != 0: bad.append("a frame was found in an empty folder")
        # frames of 2x8 pixels, 8 bytes a row: a "top quarter" of 2 rows (the island) and 6 rows below
        def frame(pid, n, top, rest=0x10):
            p = os.path.join(fd, "sfbframe-%d-seq-%010d.raw" % (pid, n))
            with open(p + ".part", "wb") as f:
                f.write(struct.pack("<5I", 0x46424653, 2, 8, 8, 0x42475241)); f.write(bytes([top]) * 16); f.write(bytes([rest]) * 48)
            os.replace(p + ".part", p)
            return p
        other_writer = writer + 1
        frame(writer, 5, 0xaa); frame(writer, 6, 0xaa); frame(writer, 7, 0xaa)
        frame(other_writer, 8, 0x01)
        numbers = [n for n, _ in seq_frames(fd, frame_pid=writer)]
        if numbers != [5, 6, 7]: bad.append("seq_frames did not select only the device's frames: %r" % numbers)
        if top_seq(fd, frame_pid=writer) != 7: bad.append("top_seq is not 7")
        n, p = wait_frame(fd, 5, 1, "x", frame_pid=writer)
        if n != 6: bad.append("wait_frame gave %d, want the first frame above 5" % n)
        try: wait_frame(fd, 7, 0.3, "x", frame_pid=writer); bad.append("wait_frame returned with no new frame")
        except SnapError: pass
        # the island effect: same frame, a change in the top rows only, a change below
        pa, pb, pc = os.path.join(base, "a.raw"), os.path.join(base, "b.raw"), os.path.join(base, "c.raw")
        for path, top, rest in ((pa, 0xaa, 0x10), (pb, 0x55, 0x10), (pc, 0x55, 0x11)):
            with open(path, "wb") as f: f.write(struct.pack("<5I", 0x46424653, 2, 8, 8, 0x42475241)); f.write(bytes([top]) * 16); f.write(bytes([rest]) * 48)
        try: island_effect(pa, pb)
        except SnapError as e: bad.append("a change in the top rows was refused: %s" % e)
        try: island_effect(pa, pa); bad.append("equal frames were accepted as an island change")
        except SnapError: pass
        try: island_effect(pa, pc); bad.append("a change below the top quarter was accepted")
        except SnapError: pass
        broken, output = os.path.join(base, "broken.raw"), os.path.join(base, "broken.png")
        with open(broken, "wb") as f:
            f.write(struct.pack("<5I", 0x46424653, 2, 8, 8, 0x42475241))
        try:
            convert(broken, output, (2, 8))
            bad.append("a frame without pixels was converted")
        except SnapError:
            if os.path.exists(output) or os.path.exists(output + ".part"):
                bad.append("a frame without pixels left an output file")
        # a fake bridge and backboardd: set -> done, then frames with the island; clear -> done, then the island-less frame as the first new frame
        shutil.rmtree(fd); os.makedirs(fd)
        with open(state_path, "w") as f:
            json.dump(state, f)
        frame(writer, 1, 0xaa)
        stale = frame(writer, 998, 0xff)
        os.utime(stale, (1, 1))
        frame(other_writer, 999, 0xff)
        log = []
        def bridge():
            for name in ("island.set", "island.clear"):
                p = os.path.join(ctl, name)
                while not os.path.exists(p): time.sleep(0.02)
                os.unlink(p); open(p + ".done", "w").write("%.3f\n" % time.time()); log.append(name)
                time.sleep(0.1)
                if name == "island.set": frame(writer, 2, 0xaa); frame(writer, 3, 0x55)  # The frame before, then the island goes.
                else: frame(writer, 4, 0x55); frame(writer, 5, 0xaa)                    # The screenshot, then the island returns.
        th = threading.Thread(target=bridge, daemon=True); th.start()
        dest = os.path.join(base, "s.png"); pre = os.path.join(base, "b.png")
        try:
            with patch(__name__ + ".frame_writer_belongs_to_launch", return_value=True):
                r = screenshot(home, udid, dest, before=pre, wait=5, quiet=0.3)
            if r != (2, 8): bad.append("screenshot returned %r" % (r,))
            if not (os.path.exists(dest) and os.path.exists(pre)): bad.append("the screenshot or the before frame is missing")
            if os.path.exists(dest + ".before.raw"): bad.append("the copy of the before frame was left behind")
        except Exception as e: bad.append("the fake device run failed: %s: %s" % (type(e).__name__, e))
        th.join(2)
        if log != ["island.set", "island.clear"]: bad.append("the requests were %r, want set then clear" % log)
        # a bridge that never answers: error, and the clear request is made all the same
        for n in ("island.set", "island.clear", "island.set.done", "island.clear.done"):
            try: os.unlink(os.path.join(ctl, n))
            except OSError: pass
        try:
            with patch(__name__ + ".frame_writer_belongs_to_launch", return_value=True):
                screenshot(home, udid, dest, wait=0.5, quiet=0)
            bad.append("a silent bridge did not raise")
        except SnapError as e:
            if "did not answer island.set" not in str(e): bad.append("wrong error for a silent bridge: %s" % e)
            # a set that got no answer is withdrawn, and the clear is asked for all the same (and stays for the bridge)
            if os.path.exists(os.path.join(ctl, "island.set")): bad.append("an unanswered island.set request was left in the folder")
            if not os.path.exists(os.path.join(ctl, "island.clear")): bad.append("no island.clear was requested after an unanswered island.set")
    finally:
        shutil.rmtree(base, True)
    print("iosnap self-test: %s" % ("FAIL: " + "; ".join(bad) if bad else "ok"))
    return 1 if bad else 0


def main(argv):
    if argv[:1] == ["--self-test"]: return self_test()
    if len(argv) >= 4 and argv[0] == "screenshot":
        before = argv[argv.index("--before") + 1] if "--before" in argv else None
        try: w, h = screenshot(argv[1], argv[2], argv[3], before=before)
        except SnapError as e: print("iosnap: %s" % e, file=sys.stderr); return 1
        print("screenshot %s %dx%d" % (argv[3], w, h)); return 0
    print(__doc__, file=sys.stderr); return 2


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
