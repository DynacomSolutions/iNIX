# Home button, two-finger touch and scroll (14.INIX-937)

Mac facts come from xctest-oracle runs 46050083301, 46050842673, 46051560234 and 46052685022 (`scripts/darwinuser/oracle937.sh`, host tool
`fixtures/hidsend937.m`). Evidence: `docs/research/artifacts/inix-937/`. The tool calls SimulatorKit functions by name and prints each Indigo message as hex.
Nothing is disassembled. `sim_input.py --self-test` compares 40 of these messages byte by byte (time words and stack bytes masked).

## Messages

All messages start at the inner size word (0xa0). The mach header is lshost's.

- Button: `IndigoHIDMessageForButton(code, direction, target)`. Event type 1, one payload (168 bytes). Payload words: 0 is 2, 4 is the code, 5 is the direction (1 down, 2 up),
  6 is the target (0x33 hardware), 36 is 0x100. Codes captured: 0 (home), 1, 2, 500, 3000, 0x400002. The names in `sim-ui ui button` (home, lock, side-button, apple-pay, siri)
  are idb's public names. The Mac capture proves the bytes, not the names.
- Two-finger touch: the mouse function with a second point. Event type 3, three payloads (488 bytes).
  Payload 1 is the collection (words 4 and 5 are `0x00400002` and 1). Payload 2 is finger 1 (1 and 2). Payload 3 is finger 2 (2 and 3).
  `touch2_message` supports `down` (mask 3, pressed 1), `drag` (mask 4, pressed 1), `stationary` (mask 0, pressed 1) and `up` (mask 3, pressed 0), including independent per-finger phases when one contact stays stationary.
  `sim-ui ui drag2` emits a move at the endpoints for short drags and marks an unchanged finger as stationary.
  `sim-ui ui pinch X Y SCALE [--spread N] [--angle DEG]` dispatches a symmetric two-finger pinch or spread through `drag2`.
  The probe (TouchProbe) gets two `touch began`, then paired `touch moved` lines and two `touch ended` lines on the Mac.
- Scroll: `IndigoHIDMessageForScrollEvent` uses event type 1 and one payload (168 bytes).
  Payload word 0 is 6, word 4 contains flags, words 5 through 10 contain three doubles `(dx, dy, dz)` in `IOHIDEventCreateScrollEvent` order (horizontal, vertical, depth), and word 11 contains the service target.
  Word 36 is 0x100. The historical packet used flag 0x32 and target 1.
  SimulatorHID checks bit 4 (`0x10`) of the flags to select a mouse event instead of a scroll event.
  `--units lines` sets flag `0x00` (`kIOHIDEventOptionNone`). `--units pixels` sets flag `0x04` (`kIOHIDEventOptionPixelUnits`, `1 << 2`).
  Negative `dy` scrolls down (increases `contentOffset.y`), and negative `dx` scrolls right (increases `contentOffset.x`).
  `--dz Z` encodes the third axis double. `--units` and `--dz` apply to the wheel path only and are rejected with `--at`.

## Linux delivery

`sim-ui ui scroll DX DY --at X,Y` starts a touchscreen drag at the given screen point.
The deltas move the contact in screen points, within the display.
The command paces the moves so the scroll view can recognise the drag under Linux.
Short drags send a move at the clipped endpoint before releasing the contact.
If the clipped endpoint encodes the same touch coordinates as the start, the command returns an error before writing to the spool.
SimulatorHID treats the virtual mouse motion packet as relative.

Without `--at`, the command registers a virtual mouse and sends a wheel event at the current pointer position.
The mouse registration uses extended event subtype 5 at byte 24, measured from the inner size word.
`--target` selects a free mouse service ID from 1 to 49 for the wheel path. The default is service 1.
`--target 0x32` is a compatibility alias for service 1.
The legacy wheel path can write valid packets while the app's scroll offset stays fixed on Linux.
Use `--at X,Y` for direct touch scrolling.

`sim-ui ui button home --home-indicator` sends a bottom-edge flick on devices with a Home indicator.
The flick starts one point inside the lower edge and travels about 43 percent of the screen height in 0.3 seconds by default.
It uses Indigo's bottom-edge mask for each contact phase.
Use `sim-ui ui button home` for the hardware button packet.

The [iOS 27 failure log](https://github.com/DynacomSolutions/iNIX/actions/runs/48520441728/job/149069025148) shows both two-finger checks passing.
TouchProbe's vertical offset stayed at 130.000 and the scene stayed active after the original Home packet.
See [idb's Indigo definitions](https://github.com/facebook/idb/blob/19ba3e261a7609b1f1716a48aa45e76b889c3736/PrivateHeaders/SimulatorApp/Indigo.h) for the edge mask.

## Live gesture check

Set `SIMINPUT_GESTURES=1` to require the four additional checks after the original input sequence.
The CI siminput lane uses `SIMINPUT_GESTURES_PROBE=1` to report their results and frame hashes.
The probe reports paired contacts, a scroll offset change and the background transition after Home.
The lane checks for a newer frame with different visible pixels after each command.
The probe's scroll view and touch target also run on the Mac when `SIMCTL_CHILD_INIX_TOUCHPROBE_GESTURES=1` is set at launch.
Mac scroll units and the render cadence in 14.811 still need evidence.
