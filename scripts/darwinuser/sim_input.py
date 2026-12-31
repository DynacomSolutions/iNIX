#!/usr/bin/env python3
"""14.INIX-812 (R6): input commands of sim-ui, for a simulator started by sim-launch --springboard, shaped like `idb ui` (docs/research/inix-812-input.md).

  sim-ui [--json] ui COMMAND ... [--udid UDID] [--home DIR] [--spool FILE] [--size WxH]     (idb's shape; sim_ui.py of 14.INIX-811 is the entry and calls run())
    tap X Y [--duration S]                          touch down and up at the point X,Y (points of the device screen)
    swipe X1 Y1 X2 Y2 [--duration S] [--delta N]    touch down, moves every N points (default 10) over S seconds (default 0.5), touch up
    key CODE [--duration S]                         one key (USB HID usage, page 7: 4 is a) down and up
    key-sequence CODE...                            the keys one after the other
    text TEXT                                       ASCII characters as key presses, with shift for capitals and symbols (US layout)
    tap2 X1 Y1 X2 Y2 [--duration S]                 two fingers touch down and up together (14.INIX-937)
    drag2 X1 Y1 X2 Y2 X3 Y3 X4 Y4 [--duration S] [--delta N]   finger 1 moves X1,Y1 to X3,Y3 and finger 2 X2,Y2 to X4,Y4 (pinch, two-finger scroll)
    pinch X Y SCALE [--spread N] [--angle DEG] [--duration S] [--delta N]   two-finger pinch/spread around X,Y
    button NAME|CODE [--duration S] [--target T]    home, lock, side-button, apple-pay, siri, or a code: press and release (hardware target 0x33)
    button home --home-indicator                    swipe up from the home indicator on an edge-to-edge device
    scroll DX DY [--at X,Y] [--units lines|pixels] [--dz Z] [--target T]   drag by DX,DY points from X,Y, or send a wheel event at the current pointer

The device is `--udid` under `--home` (default $SIM_LAUNCH_HOME, as sim-launch), or the spool file itself (`--spool`). Each input is an Indigo HID message, the
message CoreSimulator's host side sends to backboardd's SimulatorHID on the Mac. The wire encoders are checked against messages
SimulatorKit made for the same points (docs/research/artifacts/inix-812/mac-indigo-messages-45623673333.json, Mac oracle run 45623673333; two-finger, button and scroll: docs/research/artifacts/inix-937, runs 46050083301 and 46050842673). lshost serves
IndigoHIDRegistrationPort and hands each record of the spool (a 32-bit length, the message from its innerSize word on) to backboardd, with the guest's time.
14.INIX-811 adds describe-all and describe-point to the same entry. This module can also run alone: python3 -I sim_input.py ui tap 10 20 --udid U --home D.
"""
import json
import math
import os
import signal
import struct
import sys
import time

SIZE = (402.0, 874.0)  # points of an iPhone 17 Pro; --size gives the device's own
BOTTOM_EDGE_MASK = 0x01040000  # Bottom edge, travelling up
TOUCH_PHASES = {
    "down": (3, 1),        # kIOHIDDigitizerEventRange | kIOHIDDigitizerEventTouch, in contact
    "drag": (4, 1),        # kIOHIDDigitizerEventPosition, in contact
    "stationary": (0, 1),  # unchanged contact, still down
    "up": (3, 0),          # kIOHIDDigitizerEventRange | kIOHIDDigitizerEventTouch, lifted
}


def _touch_payload(phase, x, y, size, idx, edge_mask=0, *, phase_bits=None):
    """one 0xa0-byte payload of a touch message (event type 0x0b). phase: down, drag, stationary, up; idx 0 is the first payload, 1 the duplicate payload the
    messages carry, 2 the second finger's payload of a two-finger message (14.INIX-937)"""
    if phase_bits is None:
        if phase not in TOUCH_PHASES:
            raise ValueError("unknown touch phase %r" % (phase,))
        phase_mask, pressed = TOUCH_PHASES[phase]
    else:
        phase_mask, pressed = phase_bits
    second = idx > 0
    w = [0] * 40
    w[0] = 0x0b
    w[4] = (0x00400002, 1, 2)[idx]
    w[5] = idx + 1
    w[6] = phase_mask | edge_mask
    w[7], w[8] = struct.unpack("<II", struct.pack("<d", x / size[0]))
    w[9], w[10] = struct.unpack("<II", struct.pack("<d", y / size[1]))
    w[17] = w[18] = pressed
    w[19] = 0x32
    w[20], w[21] = 1, 2
    if second:
        w[16] = 0x40568000
        w[23] = w[25] = 0x3ff80000
        w[28], w[29], w[30], w[31] = 0x66666666, 0x40126666, 0x66666666, 0x400e6666
    w[36] = 0x1ff
    return struct.pack("<40I", *w)


def touch_message(phase, x, y, size=SIZE, edge_mask=0):
    """the Indigo message (from its innerSize word on, 0x148 bytes) of IndigoHIDMessageForMouseNSEvent: two payloads, the time words 0 (lshost sets them)"""
    return (struct.pack("<II", 0xa0, 2)
            + _touch_payload(phase, x, y, size, 0, edge_mask)
            + _touch_payload(phase, x, y, size, 1, edge_mask))


def touch2_message(phase, p1, p2, size=SIZE, phase2=None, edge_mask=0):
    """a two-finger touch (14.INIX-937): the same function with a second point. The message holds three payloads (event type 3): the collection payload,
    finger 1's payload, and finger 2's payload (0x1e8 bytes in all, 0xa0 more than a one-finger message). Optional phase2 sets finger 2's phase independently."""
    p2_phase = phase if phase2 is None else phase2
    if phase not in TOUCH_PHASES or p2_phase not in TOUCH_PHASES:
        raise ValueError("unknown touch phase %r/%r" % (phase, p2_phase))
    m1, pr1 = TOUCH_PHASES[phase]
    m2, pr2 = TOUCH_PHASES[p2_phase]
    return (struct.pack("<II", 0xa0, 3)
            + _touch_payload(phase, p1[0], p1[1], size, 0, edge_mask, phase_bits=(m1 | m2, pr1 | pr2))
            + _touch_payload(phase, p1[0], p1[1], size, 1, edge_mask)
            + _touch_payload(p2_phase, p2[0], p2[1], size, 2, edge_mask))


def key_message(usage, down):
    """IndigoHIDMessageForKeyboardArbitrary: one payload (event type 1), 0xa8 bytes after the mach header"""
    w = [0] * 40
    w[0] = 2
    w[4] = 0x2710
    w[5] = 1 if down else 2
    w[6] = 0x64
    w[7] = usage
    w[36] = 0x100
    return struct.pack("<II", 0xa0, 1) + struct.pack("<40I", *w)


# hardware buttons (14.INIX-937): IndigoHIDMessageForButton(code, direction, target). The names and codes are the ones idb's `ui button` uses; the Mac capture
# (docs/research/artifacts/inix-937) proves the byte layout for each code below and for target 0x33 (hardware).
BUTTONS = {"home": 0x0, "lock": 0x1, "apple-pay": 0x1f4, "side-button": 0xbb8, "siri": 0x400002}
BUTTON_TARGET = 0x33
MAX_BUTTON_DURATION = 3600.0
MAX_UINT32 = 0xFFFFFFFF


def button_message(code, down, target=BUTTON_TARGET):
    """IndigoHIDMessageForButton: one payload (event type 1, 0xa8 bytes after the mach header): event 2, the button code, direction (1 down, 2 up), the target"""
    w = [0] * 40
    w[0] = 2
    w[4] = code
    w[5] = 1 if down else 2
    w[6] = target
    w[36] = 0x100
    return struct.pack("<II", 0xa0, 1) + struct.pack("<40I", *w)


SCROLL_TARGET = 1  # a separate mouse service, outside the fixed targets for touch and buttons
LEGACY_SCROLL_TARGET = 0x32
SCROLL_FLAG_LINE_UNITS = 0  # kIOHIDEventOptionNone: line / notch deltas
SCROLL_FLAG_PIXEL_UNITS = 0x04  # kIOHIDEventOptionPixelUnits (1 << 2): pixel deltas
SCROLL_FLAG_MOUSE_EVENT = 0x10  # SimulatorHID bit 4: selects a mouse event instead of a scroll event
SCROLL_UNITS = {"lines": SCROLL_FLAG_LINE_UNITS, "pixels": SCROLL_FLAG_PIXEL_UNITS}


def mouse_connection_message(target):
    """Extended Indigo event 5 creates a mouse service for this target."""
    message = bytearray(112)
    struct.pack_into("<III", message, 0, 0x68, 1, 0x7fff0001)
    struct.pack_into("<I", message, 16, 1)
    struct.pack_into("<I", message, 24, 5)
    struct.pack_into("<I", message, 40, target)
    return message


def scroll_message(dx, dy, dz=0.0, flags=0, target=SCROLL_TARGET, *, units=None):
    """Encode a wheel event matching IndigoHIDMessageForScrollEvent.
    Axes are (dx, dy, dz) in IOHIDEventCreateScrollEvent order (horizontal, vertical, depth):
    negative dy scrolls down (increases contentOffset.y) and negative dx scrolls right (increases contentOffset.x).
    SimulatorHID reads the service target after the three axes. Optional units ('lines' or 'pixels') sets kIOHIDEventOptionPixelUnits."""
    if units is not None:
        if units not in SCROLL_UNITS:
            raise ValueError("unknown scroll units %r (expected lines or pixels)" % (units,))
        flags = (flags & ~SCROLL_FLAG_PIXEL_UNITS) | SCROLL_UNITS[units]
    message = bytearray(168)
    struct.pack_into("<III", message, 0, 0xa0, 1, 6)
    struct.pack_into("<IdddI", message, 24, flags, dx, dy, dz, target)
    struct.pack_into("<I", message, 152, 0x100)
    return message


# US layout: character -> (usage, shift)
_KEYS = {}
for i, c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _KEYS[c] = (4 + i, False)
    _KEYS[c.upper()] = (4 + i, True)
for i, c in enumerate("1234567890"):
    _KEYS[c] = (30 + i, False)
for c, d in zip("!@#$%^&*()", "1234567890"):
    _KEYS[c] = (_KEYS[d][0], True)
for c, u, sh in (("\n", 0x28, False), ("\t", 0x2b, False), (" ", 0x2c, False), ("-", 0x2d, False), ("_", 0x2d, True), ("=", 0x2e, False), ("+", 0x2e, True),
                 ("[", 0x2f, False), ("{", 0x2f, True), ("]", 0x30, False), ("}", 0x30, True), ("\\", 0x31, False), ("|", 0x31, True),
                 (";", 0x33, False), (":", 0x33, True), ("'", 0x34, False), ('"', 0x34, True), ("`", 0x35, False), ("~", 0x35, True),
                 (",", 0x36, False), ("<", 0x36, True), (".", 0x37, False), (">", 0x37, True), ("/", 0x38, False), ("?", 0x38, True)):
    _KEYS[c] = (u, sh)
LSHIFT = 0xe1


def text_messages(text):
    out = []
    for ch in text:
        if ch not in _KEYS:
            raise ValueError("no key for %r (ASCII, US layout)" % ch)
        u, sh = _KEYS[ch]
        if sh:
            out.append(key_message(LSHIFT, True))
        out += [key_message(u, True), key_message(u, False)]
        if sh:
            out.append(key_message(LSHIFT, False))
    return out


def spool_path(args):
    if args.get("spool"):
        return args["spool"]
    home = args.get("home") or os.environ.get("SIM_LAUNCH_HOME")
    if not home or not args.get("udid"):
        sys.exit("sim-ui: give --spool FILE, or --udid UDID with --home DIR (or SIM_LAUNCH_HOME)")
    return os.path.join(home, args["udid"], "data", "inix-indigo.spool")


def send(path, msgs, pause=0.0):
    """append each record with one write (a record is far below PIPE_BUF, so a reader never sees half of one)"""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        for m in msgs:
            os.write(fd, struct.pack("<I", len(m)) + m)
            if pause:
                time.sleep(pause)
    finally:
        os.close(fd)


def cmd_tap(a, size):
    x, y = float(a["pos"][0]), float(a["pos"][1])
    p = spool_path(a)
    send(p, [touch_message("down", x, y, size)])
    time.sleep(float(a.get("duration") or 0.1))
    send(p, [touch_message("up", x, y, size)])


def cmd_swipe(a, size):
    x1, y1, x2, y2 = (float(v) for v in a["pos"])
    dur, delta = float(a.get("duration") or 0.5), float(a.get("delta") or 10)
    swipe(spool_path(a), x1, y1, x2, y2, dur, delta, size)


def swipe(path, x1, y1, x2, y2, dur, delta, size, edge_mask=0, *, move_if_short=False):
    dist = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    n = max(1, int(dist / delta))
    # A short scroll needs a move at the endpoint to report its full travel before release.
    moves = (1,) if n == 1 and move_if_short else range(1, n)
    pause = dur / (len(moves) + 2)
    send(path, [touch_message("down", x1, y1, size, edge_mask)])
    time.sleep(pause)
    for k in moves:
        send(path, [touch_message("drag", x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n, size, edge_mask)])
        time.sleep(pause)
    send(path, [touch_message("up", x2, y2, size, edge_mask)])


def _validate_size(size, command):
    if not all(math.isfinite(axis) and axis > 0 for axis in size):
        sys.exit("sim-ui ui %s: screen dimensions must be finite and positive" % command)


def _validate_point(x, y, size, command, label="point"):
    width, height = size
    if not (math.isfinite(x) and math.isfinite(y) and 0 <= x < width and 0 <= y < height):
        sys.exit("sim-ui ui %s: %s must be within the screen" % (command, label))


def _parse_float(value, command, label):
    try:
        out = float(value)
    except ValueError:
        sys.exit("sim-ui ui %s: %s must be a number" % (command, label))
    if not math.isfinite(out):
        sys.exit("sim-ui ui %s: %s must be finite" % (command, label))
    return out


def cmd_tap2(a, size):
    """two fingers touch down and up together (14.INIX-937)"""
    _validate_size(size, "tap2")
    x1, y1, x2, y2 = (_parse_float(v, "tap2", "coordinate") for v in a["pos"])
    _validate_point(x1, y1, size, "tap2", "finger 1")
    _validate_point(x2, y2, size, "tap2", "finger 2")
    dur = _parse_float(a["duration"], "tap2", "--duration") if "duration" in a else 0.1
    if dur < 0:
        sys.exit("sim-ui ui tap2: --duration must be non-negative")
    p = spool_path(a)
    send(p, [touch2_message("down", (x1, y1), (x2, y2), size)])
    if dur > 0:
        time.sleep(dur)
    send(p, [touch2_message("up", (x1, y1), (x2, y2), size)])


def _prepare_drag2(x1, y1, x2, y2, x3, y3, x4, y4, dur, delta, size, *, move_if_short=True, command="drag2"):
    _validate_size(size, command)
    for label, x, y in (
        ("finger 1 start", x1, y1),
        ("finger 2 start", x2, y2),
        ("finger 1 end", x3, y3),
        ("finger 2 end", x4, y4),
    ):
        _validate_point(x, y, size, command, label)
    if not (math.isfinite(dur) and dur >= 0):
        sys.exit("sim-ui ui %s: --duration must be non-negative" % command)
    if not (math.isfinite(delta) and delta > 0):
        sys.exit("sim-ui ui %s: --delta must be positive" % command)
    width, height = size
    f1_moved = (x1 / width, y1 / height) != (x3 / width, y3 / height)
    f2_moved = (x2 / width, y2 / height) != (x4 / width, y4 / height)
    if not f1_moved and not f2_moved:
        return f1_moved, f2_moved, 1, ()
    dist = max(math.hypot(x3 - x1, y3 - y1), math.hypot(x4 - x2, y4 - y2))
    raw_steps = dist / delta
    if not math.isfinite(raw_steps) or raw_steps > sys.maxsize:
        sys.exit("sim-ui ui %s: --delta is too small for the drag distance" % command)
    n = max(1, int(raw_steps))
    moves = (1,) if n == 1 and move_if_short else range(1, n)
    return f1_moved, f2_moved, n, moves


def _send_drag2(path, x1, y1, x2, y2, x3, y3, x4, y4, dur, size, f1_moved, f2_moved, n, moves):
    pause = dur / (len(moves) + 2)
    p1_phase = "drag" if f1_moved else "stationary"
    p2_phase = "drag" if f2_moved else "stationary"
    send(path, [touch2_message("down", (x1, y1), (x2, y2), size)])
    if pause > 0:
        time.sleep(pause)
    for k in moves:
        p1 = (x1 + (x3 - x1) * k / n, y1 + (y3 - y1) * k / n)
        p2 = (x2 + (x4 - x2) * k / n, y2 + (y4 - y2) * k / n)
        send(path, [touch2_message(p1_phase, p1, p2, size, phase2=p2_phase)])
        if pause > 0:
            time.sleep(pause)
    send(path, [touch2_message("up", (x3, y3), (x4, y4), size)])


def drag2(path, x1, y1, x2, y2, x3, y3, x4, y4, dur, delta, size, *, move_if_short=True, command="drag2"):
    """Dispatch a two-finger drag from (x1,y1),(x2,y2) to (x3,y3),(x4,y4)."""
    f1_moved, f2_moved, n, moves = _prepare_drag2(
        x1, y1, x2, y2, x3, y3, x4, y4, dur, delta, size, move_if_short=move_if_short, command=command
    )
    _send_drag2(path, x1, y1, x2, y2, x3, y3, x4, y4, dur, size, f1_moved, f2_moved, n, moves)


def cmd_drag2(a, size):
    """two fingers move together: finger 1 from X1,Y1 to X3,Y3 and finger 2 from X2,Y2 to X4,Y4 (a pinch or a two-finger scroll)"""
    x1, y1, x2, y2, x3, y3, x4, y4 = (_parse_float(v, "drag2", "coordinate") for v in a["pos"])
    dur = _parse_float(a["duration"], "drag2", "--duration") if "duration" in a else 0.5
    delta = _parse_float(a["delta"], "drag2", "--delta") if "delta" in a else 10.0
    f1_moved, f2_moved, n, moves = _prepare_drag2(x1, y1, x2, y2, x3, y3, x4, y4, dur, delta, size, command="drag2")
    _send_drag2(spool_path(a), x1, y1, x2, y2, x3, y3, x4, y4, dur, size, f1_moved, f2_moved, n, moves)


def cmd_pinch(a, size):
    """Two-finger pinch (scale < 1) or spread (scale > 1) centred on X,Y."""
    _validate_size(size, "pinch")
    cx, cy, scale = (_parse_float(v, "pinch", label) for v, label in zip(a["pos"], ("X", "Y", "SCALE")))
    if scale <= 0 or scale == 1:
        sys.exit("sim-ui ui pinch: SCALE must be positive and not 1")
    spread = _parse_float(a["spread"], "pinch", "--spread") if "spread" in a else 100.0
    if spread <= 0:
        sys.exit("sim-ui ui pinch: --spread must be positive")
    angle = _parse_float(a["angle"], "pinch", "--angle") if "angle" in a else 0.0
    dur = _parse_float(a["duration"], "pinch", "--duration") if "duration" in a else 0.5
    delta = _parse_float(a["delta"], "pinch", "--delta") if "delta" in a else 10.0
    rad = math.radians(angle)
    ux, uy = math.cos(rad), math.sin(rad)
    if abs(ux) < 1e-12:
        ux = 0.0
    if abs(uy) < 1e-12:
        uy = 0.0
    r0 = spread / 2.0
    r1 = r0 * scale
    x1, y1 = cx - r0 * ux, cy - r0 * uy
    x2, y2 = cx + r0 * ux, cy + r0 * uy
    x3, y3 = cx - r1 * ux, cy - r1 * uy
    x4, y4 = cx + r1 * ux, cy + r1 * uy
    f1_moved, f2_moved, n, moves = _prepare_drag2(x1, y1, x2, y2, x3, y3, x4, y4, dur, delta, size, command="pinch")
    if not f1_moved and not f2_moved:
        sys.exit("sim-ui ui pinch: no touch movement within the screen")
    _send_drag2(spool_path(a), x1, y1, x2, y2, x3, y3, x4, y4, dur, size, f1_moved, f2_moved, n, moves)


def cmd_button(a, size):
    """a hardware button pressed and released: a name (home, lock, side-button, apple-pay, siri) or a code"""
    _validate_size(size, "button")
    name = a["pos"][0]
    dur = _parse_float(a["duration"], "button", "--duration") if "duration" in a else (0.30 if a.get("home-indicator") else 0.1)
    if not math.isfinite(dur) or dur < 0:
        sys.exit("sim-ui ui button: --duration must be non-negative")
    if dur > MAX_BUTTON_DURATION:
        sys.exit("sim-ui ui button: --duration must be at most %g seconds" % MAX_BUTTON_DURATION)
    if a.get("home-indicator"):
        if name != "home" or a.get("target"):
            sys.exit("sim-ui ui button: --home-indicator requires home without --target")
        width, height = size
        swipe(spool_path(a), width / 2, height - 1, width / 2, height * 0.57,
              dur, 21, size, BOTTOM_EDGE_MASK)
        return
    try:
        code = BUTTONS[name] if name in BUTTONS else int(name, 0)
    except ValueError:
        sys.exit("sim-ui ui button: %r is not a button (%s) or a code" % (name, ", ".join(BUTTONS)))
    if not (0 <= code <= MAX_UINT32):
        sys.exit("sim-ui ui button: button code must be in 0..0xffffffff")
    try:
        target = int(a["target"], 0) if a.get("target") else BUTTON_TARGET
    except ValueError:
        sys.exit("sim-ui ui button: --target must be an integer")
    if not (0 <= target <= MAX_UINT32):
        sys.exit("sim-ui ui button: --target must be in 0..0xffffffff")
    p = spool_path(a)
    prev_handlers = {}

    def _raise_term(signum, _frame):
        raise SystemExit(128 + signum)

    for sig_name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            current = signal.getsignal(sig)
            if current == signal.SIG_IGN:
                continue
            prev_handlers[sig] = signal.signal(sig, _raise_term)
        except ValueError:
            pass
    sent_down = False
    try:
        send(p, [button_message(code, True, target)])
        sent_down = True
        if dur > 0:
            time.sleep(dur)
    finally:
        try:
            if sent_down:
                send(p, [button_message(code, False, target)])
        finally:
            for sig, handler in prev_handlers.items():
                try:
                    signal.signal(sig, handler)
                except ValueError:
                    pass


def cmd_scroll(a, size):
    """Scroll from a touch point or send an indirect wheel event."""
    dx, dy = (_parse_float(value, "scroll", label) for value, label in zip(a["pos"], ("DX", "DY")))
    target = int(a["target"], 0) if a.get("target") else SCROLL_TARGET
    if target == LEGACY_SCROLL_TARGET:
        target = SCROLL_TARGET
    # Targets below 50 are available for dynamic services. Zero aborts the guest.
    if not 0 < target < 50:
        sys.exit("sim-ui ui scroll: --target must be an unused mouse service ID from 1 to 49 or the default alias 0x32")
    if "at" in a:
        if "units" in a:
            sys.exit("sim-ui ui scroll: --units applies to wheel scroll only, not --at")
        if "dz" in a:
            sys.exit("sim-ui ui scroll: --dz applies to wheel scroll only, not --at")
        width, height = size
        if not all(math.isfinite(axis) and axis > 0 for axis in size):
            sys.exit("sim-ui ui scroll: screen dimensions must be finite and positive")
        try:
            x, y = (float(value) for value in a["at"].split(","))
        except ValueError:
            sys.exit("sim-ui ui scroll: --at requires X,Y in screen points")
        if not (0 <= x < width and 0 <= y < height):
            sys.exit("sim-ui ui scroll: --at must be within the screen")
        dur = _parse_float(a["duration"], "scroll", "--duration") if "duration" in a else 2.0
        if dur < 0:
            sys.exit("sim-ui ui scroll: --duration must be non-negative")
        # Indigo mouse motion is relative. Use the digitizer for an absolute start point.
        end_x, end_y = max(x + dx, 0), max(y + dy, 0)
        # Clip only endpoints outside the screen. Keep a start already past the clip point.
        if end_x >= width:
            end_x = max(x, width - 1)
        if end_y >= height:
            end_y = max(y, height - 1)
        if (x / width, y / height) == (end_x / width, end_y / height):
            sys.exit("sim-ui ui scroll: no touch movement within the screen")
        delta = max(5, math.hypot(end_x - x, end_y - y) / 16)
        # BackBoard can coalesce fast moves before the scroll recogniser starts.
        swipe(spool_path(a), x, y, end_x, end_y, dur, delta, size, move_if_short=True)
        return
    units = a.get("units", "lines")
    if units not in SCROLL_UNITS:
        sys.exit("sim-ui ui scroll: --units must be lines or pixels")
    dz = _parse_float(a["dz"], "scroll", "--dz") if "dz" in a else 0.0
    path = spool_path(a)
    # Give backboardd time to register the mouse before sending the wheel event.
    send(path, [mouse_connection_message(target)], 0.15)
    send(path, [scroll_message(dx, dy, dz=dz, target=target, units=units)])


def cmd_key(a, size):
    p = spool_path(a)
    for c in a["pos"]:
        u = int(c, 0)
        send(p, [key_message(u, True)])
        time.sleep(float(a.get("duration") or 0.05))
        send(p, [key_message(u, False)])


def cmd_text(a, size):
    send(spool_path(a), text_messages(a["pos"][0]), 0.05)


COMMANDS = {"tap": (cmd_tap, 2), "swipe": (cmd_swipe, 4), "key": (cmd_key, 1), "key-sequence": (cmd_key, 1), "text": (cmd_text, 1),
            "tap2": (cmd_tap2, 4), "drag2": (cmd_drag2, 8), "pinch": (cmd_pinch, 3), "button": (cmd_button, 1), "scroll": (cmd_scroll, 2)}


def self_test():
    """the messages equal the Mac's, word by word, except the time words and the 16 high bits of word 6 of every touch payload (stack bytes the Mac's function leaves)"""
    here = os.path.dirname(os.path.abspath(__file__))
    mac = json.load(open(os.path.join(here, "..", "..", "docs", "research", "artifacts", "inix-812", "mac-indigo-messages-45623673333.json")))
    n = 0
    for m in mac:
        kind, rest = m["label"].split(" ", 1)
        raw = bytes.fromhex(m["hex"])[0x18:]
        if kind in ("down", "drag", "up"):
            x, y = (float(v) for v in rest.split(","))
            mine = touch_message(kind, x, y)
            offs = [(0x8 + 4, 8), (0x8 + 0xa0 + 4, 8), (0x8 + 0x18 + 2, 2), (0x8 + 0xa0 + 0x18 + 2, 2)]
        else:
            u = int(rest.split()[-1], 0)
            mine = key_message(u, kind == "key" and rest.startswith("down"))
            offs = [(0x8 + 4, 8)]
        if kind == "key":
            mine = key_message(int(rest.split()[-1], 0), rest.split()[0] == "down")
        a, b = bytearray(mine), bytearray(raw[:len(mine)])
        for o, l in offs:
            a[o:o + l] = b"\0" * l
            b[o:o + l] = b"\0" * l
        assert len(raw) == len(mine), (m["label"], len(raw), len(mine))
        assert a == b, "%s differs from the Mac's:\n mine %s\n mac  %s" % (m["label"], bytes(a).hex(), bytes(b).hex())
        n += 1
    # text: the key presses of "Hi 7!" are shift, h, i, space, 7, shift, 1
    ms = text_messages("Hi 7!")
    keys = [(struct.unpack_from("<I", m, 8 + 7 * 4)[0], struct.unpack_from("<I", m, 8 + 5 * 4)[0]) for m in ms]
    assert keys == [(0xe1, 1), (0x0b, 1), (0x0b, 2), (0xe1, 2), (0x0c, 1), (0x0c, 2), (0x2c, 1), (0x2c, 2), (0x24, 1), (0x24, 2),
                    (0xe1, 1), (0x1e, 1), (0x1e, 2), (0xe1, 2)], keys
    # a spool record round trip
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "s")
        send(p, [touch_message("down", 1, 2)])
        raw = open(p, "rb").read()
        assert struct.unpack_from("<I", raw)[0] == len(raw) - 4 == 0x148
    m = self_test_937(here)
    print("sim_input self-test: ok (%d Mac messages equal, text and spool record; 14.INIX-937: %d two-finger, button and scroll messages equal)" % (n, m))


def self_test_937(here):
    """14.INIX-937: the two-finger touch, button and scroll messages equal the Mac's (oracle runs 46050083301 and 46050842673), except the time words and the 16
    high bits of word 6 of every touch payload"""
    mac = json.load(open(os.path.join(here, "..", "..", "docs", "research", "artifacts", "inix-937", "mac-indigo-messages-two-finger-button-scroll.json")))
    n = 0
    p1, p2 = (150.0, 400.0), (250.0, 500.0)
    drags = {}
    for k in range(1, 7):
        drags["%g,%g %g,%g" % (p1[0] + (p2[0] - p1[0]) * k / 12, p1[1] + (p2[1] - p1[1]) * k / 12, p2[0] - (p2[0] - p1[0]) * k / 12, p2[1] - (p2[1] - p1[1]) * k / 12)] = k
    for m in mac:
        kind, rest = m["label"].split(" ", 1)
        raw = bytes.fromhex(m["hex"])[0x18:]
        offs = []
        if kind in ("down", "drag", "up"):
            if kind == "down" or kind == "up":
                a, b = p1, p2
                assert rest == "150,400 250,500", rest
            else:
                k = drags[rest]
                a = (p1[0] + (p2[0] - p1[0]) * k / 12, p1[1] + (p2[1] - p1[1]) * k / 12)
                b = (p2[0] - (p2[0] - p1[0]) * k / 12, p2[1] - (p2[1] - p1[1]) * k / 12)
            mine = touch2_message(kind, a, b)
            offs = [(0x8 + 0xa0 * i + o, l) for i in range(3) for o, l in ((4, 8), (0x18 + 2, 2))]
        elif kind == "button":
            d, code, tg = rest.split()
            mine = button_message(int(code), d == "down", int(tg[1:], 16))
            offs = [(0x8 + 4, 8)]
        elif kind == "scrollreg":
            mine = scroll_message(*((1.25, 2.5, 5.5, 0x11, 0x22) if " ints 0x11" in rest else (3.5, -6.25, 0.75, 0x55, 0x66)))
            offs = [(0x8 + 4, 8)]
        elif kind == "scrollx":  # label: scrollx TARGET DX,DY,DZ ARG1 (decimal target)
            flags, axes, target = rest.split()
            mine = scroll_message(*(float(x) for x in axes.split(",")), int(flags), int(target))
            offs = [(0x8 + 4, 8)]
        else:  # scroll ... v1 DX,DY: SimulatorKit's argument registers not given by the call held 0 (the integers) and 0.5 (the third double)
            dx, dy = (float(v) for v in rest.split()[-1].split(","))
            mine = scroll_message(dx, dy, 0.5, 0, 0)
            offs = [(0x8 + 4, 8)]
        a, b = bytearray(mine), bytearray(raw)
        assert len(a) == len(b), (m["label"], len(a), len(b))
        for o, l in offs:
            a[o:o + l] = b"\0" * l
            b[o:o + l] = b"\0" * l
        assert a == b, "%s differs from the Mac's:\n mine %s\n mac  %s" % (m["label"], bytes(a).hex(), bytes(b).hex())
        n += 1
    # the commands: records in the spool (a 32-bit length, then the message)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        sp = os.path.join(d, "s")

        def records():
            raw, out, o = open(sp, "rb").read(), [], 0
            while o < len(raw):
                ln = struct.unpack_from("<I", raw, o)[0]
                out.append(raw[o + 4:o + 4 + ln])
                o += 4 + ln
            return out
        run("tap2", ["150", "400", "250", "500"], {"spool": sp, "duration": "0"})
        r = records()
        assert [struct.unpack_from("<II", x) for x in r] == [(0xa0, 3), (0xa0, 3)] and len(r[0]) == 0x1e8, r
        os.unlink(sp)
        run("drag2", ["100", "300", "300", "300", "100", "400", "300", "200"], {"spool": sp, "duration": "0", "delta": "50"})
        r = records()
        assert len(r) == 3 and all(len(x) == 0x1e8 for x in r), len(r)  # down, 1 drag (100 points at 50 per step), up
        os.unlink(sp)
        run("button", ["home"], {"spool": sp, "duration": "0"})
        run("button", ["siri"], {"spool": sp, "duration": "0"})
        r = records()
        assert r == [button_message(0, True), button_message(0, False), button_message(0x400002, True), button_message(0x400002, False)]
        os.unlink(sp)
        run("button", ["home"], {"spool": sp, "duration": "0", "home-indicator": True})
        r = records()
        masks = [struct.unpack_from("<I", m, 32)[0] for m in r]
        assert len(masks) > 2
        assert masks == [0x01040003] + [0x01040004] * (len(r) - 2) + [0x01040003], masks
        assert struct.unpack_from("<II", r[0], 76) == (1, 1)
        assert struct.unpack_from("<II", r[-1], 76) == (0, 0)
        assert struct.unpack_from("<d", r[0], 44)[0] == 873 / 874
        assert struct.unpack_from("<d", r[-1], 44)[0] == 0.57
        os.unlink(sp)
        run("scroll", ["0", "-40"], {"spool": sp, "at": "201,710"})
        gesture = records()
        assert gesture == [
            touch_message("down", 201, 710),
            *(touch_message("drag", 201, 710 - 5 * step) for step in range(1, 8)),
            touch_message("up", 201, 670),
        ]
        os.unlink(sp)
        for dx, dy, start, end in (
            ("0", "-9.5", (201, 710), (201, 700.5)),
            ("-40", "0", (2, 710), (0, 710)),
            ("40", "40", (400, 871), (401, 873)),
            ("0.25", "0", (401.25, 710), (401.5, 710)),
            ("0", "0.5", (201, 872.75), (201, 873.25)),
        ):
            main(["ui", "scroll", dx, dy, "--at", "%s,%s" % start, "--spool", sp])
            gesture = records()
            assert gesture == [
                touch_message("down", *start),
                touch_message("drag", *end),
                touch_message("up", *end),
            ], (dx, dy, start, end)
            assert struct.unpack_from("<dd", gesture[1], 36) == (end[0] / SIZE[0], end[1] / SIZE[1])
            os.unlink(sp)
        for dx, dy, start in (
            ("0", "0", "201,710"),
            ("-40", "0", "0,710"),
            ("0", "40", "201,873.5"),
            ("5e-324", "0", "0,710"),
        ):
            try:
                main(["scroll", dx, dy, "--at", start, "--spool", sp])
            except SystemExit as error:
                assert "no touch movement" in str(error), error
            else:
                raise AssertionError(("accepted scroll without movement", dx, dy, start))
            assert not os.path.exists(sp)
        for args in (["--at="], ["--at", ""], ["--at", "201,710", "--at="]):
            try:
                main(["scroll", "0", "-40", "--spool", sp, *args])
            except SystemExit as error:
                assert "--at" in str(error), error
            else:
                raise AssertionError(("accepted malformed --at", args))
            assert not os.path.exists(sp)
        main(["scroll", "0", "-40", "--spool", sp])
        default_scroll = records()
        registration, wheel = default_scroll
        assert [len(message) for message in default_scroll] == [112, 168]
        assert struct.unpack_from("<III", registration) == (0x68, 1, 0x7fff0001)
        assert struct.unpack_from("<II", registration, 20) == (0, 5)
        assert struct.unpack_from("<I", registration, 40)[0] == 1
        assert struct.unpack_from("<III", wheel) == (0xa0, 1, 6)
        assert struct.unpack_from("<IdddI", wheel, 24) == (0, 0, -40, 0, 1)
        assert wheel == scroll_message(0, -40)
        os.unlink(sp)
        main(["scroll", "0", "-40", "--spool", sp, "--target", "0x32"])
        assert records() == default_scroll
        os.unlink(sp)
        # Two-finger touch phase encoding (symmetric and asymmetric per-finger phases).
        for p1_ph, p2_ph, exp_col, exp_f1, exp_f2 in (
            ("down", "down", (3, 1), (3, 1), (3, 1)),
            ("drag", "drag", (4, 1), (4, 1), (4, 1)),
            ("stationary", "stationary", (0, 1), (0, 1), (0, 1)),
            ("up", "up", (3, 0), (3, 0), (3, 0)),
            ("drag", "stationary", (4, 1), (4, 1), (0, 1)),
            ("stationary", "drag", (4, 1), (0, 1), (4, 1)),
            ("up", "stationary", (3, 1), (3, 0), (0, 1)),
            ("down", "stationary", (3, 1), (3, 1), (0, 1)),
            ("drag", "down", (7, 1), (4, 1), (3, 1)),
            ("down", "drag", (7, 1), (3, 1), (4, 1)),
            ("drag", "up", (7, 1), (4, 1), (3, 0)),
            ("up", "drag", (7, 1), (3, 0), (4, 1)),
        ):
            msg = touch2_message(p1_ph, (150, 400), (250, 500), phase2=p2_ph)
            assert len(msg) == 0x1e8 and struct.unpack_from("<II", msg, 0) == (0xa0, 3)
            for idx, (exp_mask, exp_pressed), exp_id, exp_pt in (
                (0, exp_col, (0x00400002, 1), (150, 400)),
                (1, exp_f1, (1, 2), (150, 400)),
                (2, exp_f2, (2, 3), (250, 500)),
            ):
                base = 8 + idx * 0xa0
                assert struct.unpack_from("<II", msg, base + 16) == exp_id
                assert struct.unpack_from("<I", msg, base + 24)[0] == exp_mask
                assert struct.unpack_from("<dd", msg, base + 28) == (exp_pt[0] / SIZE[0], exp_pt[1] / SIZE[1])
                assert struct.unpack_from("<II", msg, base + 68) == (exp_pressed, exp_pressed)
        for bad_phase in ("hover", "", "cancel"):
            try:
                touch2_message(bad_phase, (150, 400), (250, 500))
            except ValueError:
                pass
            else:
                raise AssertionError(("accepted unknown touch phase", bad_phase))
        # Short drag2 emits a drag at the endpoints before up; anchored drag2 marks the fixed finger stationary.
        main(["drag2", "100", "300", "200", "300", "104", "300", "196", "300", "--duration=0", "--delta=10", "--spool", sp])
        assert records() == [
            touch2_message("down", (100, 300), (200, 300)),
            touch2_message("drag", (104, 300), (196, 300)),
            touch2_message("up", (104, 300), (196, 300)),
        ]
        os.unlink(sp)
        main(["drag2", "100", "300", "200", "300", "100", "300", "260", "300", "--duration=0", "--delta=30", "--spool", sp])
        assert records() == [
            touch2_message("down", (100, 300), (200, 300)),
            touch2_message("stationary", (100, 300), (230, 300), phase2="drag"),
            touch2_message("up", (100, 300), (260, 300)),
        ]
        os.unlink(sp)
        # Zero-movement drag2 emits only down and up (no redundant stationary frames, even with sub-ULP delta).
        main(["drag2", "0", "300", "200", "300", "5e-324", "300", "200", "300", "--duration=0", "--delta=5e-324", "--spool", sp])
        assert records() == [
            touch2_message("down", (0, 300), (200, 300)),
            touch2_message("up", (5e-324, 300), (200, 300)),
        ]
        os.unlink(sp)
        # Pinch inward, outward and diagonal (45 deg reproduces the Mac oracle axis).
        main(["pinch", "200", "450", "0.5", "--spread=100", "--duration=0", "--delta=25", "--spool", sp])
        assert records() == [
            touch2_message("down", (150, 450), (250, 450)),
            touch2_message("drag", (175, 450), (225, 450)),
            touch2_message("up", (175, 450), (225, 450)),
        ]
        os.unlink(sp)
        main(["pinch", "200", "450", "2.0", "--spread=60", "--duration=0", "--delta=15", "--spool", sp])
        assert records() == [
            touch2_message("down", (170, 450), (230, 450)),
            touch2_message("drag", (155, 450), (245, 450)),
            touch2_message("up", (140, 450), (260, 450)),
        ]
        os.unlink(sp)
        diag_spread = math.hypot(100, 100)
        main(["pinch", "200", "450", "0.5", "--spread=%r" % diag_spread, "--angle=45", "--duration=0", "--delta=50", "--spool", sp])
        diag = records()
        assert len(diag) == 3
        assert math.isclose(struct.unpack_from("<d", diag[0], 8 + 0xa0 + 28)[0], 150 / SIZE[0], rel_tol=1e-12)
        assert math.isclose(struct.unpack_from("<d", diag[0], 8 + 0xa0 + 36)[0], 400 / SIZE[1], rel_tol=1e-12)
        assert math.isclose(struct.unpack_from("<d", diag[0], 8 + 2 * 0xa0 + 28)[0], 250 / SIZE[0], rel_tol=1e-12)
        assert math.isclose(struct.unpack_from("<d", diag[0], 8 + 2 * 0xa0 + 36)[0], 500 / SIZE[1], rel_tol=1e-12)
        assert math.isclose(struct.unpack_from("<d", diag[2], 8 + 0xa0 + 28)[0], 175 / SIZE[0], rel_tol=1e-12)
        assert math.isclose(struct.unpack_from("<d", diag[2], 8 + 2 * 0xa0 + 28)[0], 225 / SIZE[0], rel_tol=1e-12)
        os.unlink(sp)
        # Pinch along screen edges with 90/180 degree angles snaps near-zero trig components cleanly.
        main(["pinch", "0", "450", "0.5", "--spread=100", "--angle=90", "--duration=0", "--delta=25", "--spool", sp])
        assert records() == [
            touch2_message("down", (0, 400), (0, 500)),
            touch2_message("drag", (0, 425), (0, 475)),
            touch2_message("up", (0, 425), (0, 475)),
        ]
        os.unlink(sp)
        main(["pinch", "200", "0", "0.5", "--spread=100", "--angle=180", "--duration=0", "--delta=25", "--spool", sp])
        assert records() == [
            touch2_message("down", (250, 0), (150, 0)),
            touch2_message("drag", (225, 0), (175, 0)),
            touch2_message("up", (225, 0), (175, 0)),
        ]
        os.unlink(sp)
        for bad_args, reason in (
            (["tap2", "-1", "400", "250", "500"], "within the screen"),
            (["tap2", "150", "400", "250", "500", "--duration=-1"], "non-negative"),
            (["drag2", "100", "300", "200", "300", "150", "300", "250", "300", "--delta=0"], "positive"),
            (["drag2", "100", "300", "200", "300", "150", "300", "250", "300", "--delta=1e-308"], "too small"),
            (["drag2", "100", "300", "200", "300", "150", "300", "250", "300", "--delta=1e-20"], "too small"),
            (["pinch", "200", "450", "1"], "not 1"),
            (["pinch", "200", "450", "0"], "positive"),
            (["pinch", "200", "450", "2", "--spread=0"], "positive"),
            (["pinch", "10", "450", "2", "--spread=40"], "within the screen"),
            (["pinch", "200", "450", "2", "--spread=1e-300"], "no touch movement"),
        ):
            try:
                main(bad_args + ["--spool", sp])
            except SystemExit as error:
                assert reason in str(error), (bad_args, error)
            else:
                raise AssertionError(("accepted invalid two-finger args", bad_args))
            assert not os.path.exists(sp)
        # Validate points, --duration and --delta before requiring --spool.
        for bad_args, reason in (
            (["drag2", "-1", "300", "200", "300", "150", "300", "250", "300"], "within the screen"),
            (["drag2", "100", "300", "200", "300", "150", "300", "250", "300", "--delta=0"], "positive"),
            (["pinch", "200", "450", "2", "--duration=-1"], "non-negative"),
            (["pinch", "200", "450", "2", "--delta=0"], "positive"),
        ):
            try:
                main(bad_args)
            except SystemExit as error:
                assert reason in str(error), (bad_args, error)
            else:
                raise AssertionError(("spool checked before validation", bad_args))
        # Mac wheel units, axes and sign conventions.
        for dx, dy, dz, units, exp_flags in (
            (-12.5, 0.0, 0.0, "lines", 0),
            (12.5, -40.0, 0.5, "lines", 0),
            (3.0, -40.0, 0.5, "pixels", SCROLL_FLAG_PIXEL_UNITS),
            (-8.0, 16.0, -1.25, "pixels", SCROLL_FLAG_PIXEL_UNITS),
        ):
            msg = scroll_message(dx, dy, dz, units=units)
            assert len(msg) == 168
            assert struct.unpack_from("<III", msg, 0) == (0xa0, 1, 6)
            flags, got_dx, got_dy, got_dz, target = struct.unpack_from("<IdddI", msg, 24)
            assert (flags, got_dx, got_dy, got_dz, target) == (exp_flags, dx, dy, dz, SCROLL_TARGET)
            assert (flags & SCROLL_FLAG_MOUSE_EVENT) == 0
            assert struct.unpack_from("<I", msg, 152)[0] == 0x100
        try:
            scroll_message(0, -40, units="points")
        except ValueError:
            pass
        else:
            raise AssertionError("accepted unknown scroll units")
        main(["scroll", "3", "-40", "--units=pixels", "--dz=0.5", "--target=7", "--spool", sp])
        reg, wheel = records()
        assert reg == mouse_connection_message(7)
        assert wheel == scroll_message(3.0, -40.0, 0.5, flags=SCROLL_FLAG_PIXEL_UNITS, target=7)
        assert struct.unpack_from("<IdddI", wheel, 24) == (0x04, 3.0, -40.0, 0.5, 7)
        os.unlink(sp)
        for bad_args, reason in (
            (["scroll", "abc", "-40"], "must be a number"),
            (["scroll", "0", "-40", "--units=points"], "lines or pixels"),
            (["scroll", "0", "-40", "--dz=nan"], "finite"),
            (["scroll", "0", "-40", "--at=201,710", "--units=pixels"], "wheel scroll only"),
            (["scroll", "0", "-40", "--at=201,710", "--dz=0.5"], "wheel scroll only"),
        ):
            try:
                main(bad_args + ["--spool", sp])
            except SystemExit as error:
                assert reason in str(error), (bad_args, error)
            else:
                raise AssertionError(("accepted invalid scroll args", bad_args))
            assert not os.path.exists(sp)
    return n


VALUE_OPTS = ("duration", "delta", "udid", "home", "spool", "size", "target", "at", "units", "dz", "spread", "angle")
FLAG_OPTS = ("home-indicator",)
OPTS = VALUE_OPTS + FLAG_OPTS


def run(command, words, opts):
    """the entry sim_ui.py (14.INIX-811) calls: command is one of COMMANDS, words its positional arguments, opts a dict of OPTS"""
    fn, n = COMMANDS[command]
    if len(words) < n or (n != 1 and len(words) != n) or (command == "text" and len(words) != 1):
        sys.exit("sim-ui ui %s: wrong number of arguments\n%s" % (command, __doc__))
    a = dict(opts)
    a["pos"] = list(words)
    size = SIZE
    if a.get("size"):
        w, h = a["size"].lower().split("x")
        size = (float(w), float(h))
    fn(a, size)


def main(argv):
    """sim_input.py [--json] ui COMMAND WORDS... [--udid U] [--home D] [--spool F] ...   (idb's shape; `--self-test` runs the checks)"""
    argv = [x for x in argv if x != "--json"]
    if argv[:1] == ["--self-test"]:
        return self_test()
    if argv[:1] == ["ui"]:
        argv = argv[1:]
    if not argv or argv[0] not in COMMANDS:
        sys.exit(__doc__)
    cmd, words, opts = argv[0], [], {}
    rest = argv[1:]
    while rest:
        v = rest.pop(0)
        option, equals, value = v.partition("=")
        if option == "--at":
            if "at" in opts:
                sys.exit("sim-ui: --at may be specified only once")
            if not equals:
                if not rest or rest[0].startswith("--"):
                    sys.exit("sim-ui: --at needs a value")
                value = rest.pop(0)
            opts["at"] = value
        elif not equals and v.startswith("--") and v[2:] in FLAG_OPTS:
            opts[v[2:]] = True
        elif option.startswith("--") and option[2:] in VALUE_OPTS:
            if not equals:
                if not rest or rest[0].partition("=")[0] == "--at":
                    sys.exit("sim-ui: %s needs a value" % v)
                value = rest.pop(0)
            opts[option[2:]] = value
        else:
            words.append(v)
    run(cmd, words, opts)


if __name__ == "__main__":
    main(sys.argv[1:])
