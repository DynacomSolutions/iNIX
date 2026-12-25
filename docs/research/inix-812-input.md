# Simulator input (14.INIX-812)

How a tap, swipe or key reaches an app in the simulator that `sim-launch --springboard` starts. Mac facts come from xctest-oracle runs 45618879857 to 45623673333
(`scripts/darwinuser/oracleinput812.sh`). Evidence: `docs/research/artifacts/inix-812/`.

## What the Mac does

1. backboardd looks up `IndigoHIDRegistrationPort`. It sends one empty message (id 0, 24 bytes) to that port.
   The header makes a send right to backboardd's own port (bits 0x1413: copy send, make send).
2. The host answers on that right with two service messages (id 0, 136 bytes). Each holds an Indigo header (inner size 0x68, event type 1),
   a kind word (0x40000004 first, then 0x40000001), a flag byte and a UUID string.
3. The host sends each input to the same right as one message (id 0, no descriptors). The body is the Indigo message from its inner size word on:
   - touch: inner size 0xa0, event type 2, then two payloads of 0xa0 bytes (328 bytes, 352 with the header).
     Words per payload: event 0x0b, a 64-bit time, phase (3 down and up, 4 drag), the x and y ratios as doubles (point divided by the screen size in points), a pressed flag.
   - key: inner size 0xa0, event type 1, one payload (192 bytes with the header): event 2, direction (1 down, 2 up), the USB HID usage (page 7).
4. SimulatorKit builds the messages (`IndigoHIDMessageForMouseNSEvent` takes points and the screen size, not ratios).

## What iNIX does

- `fixtures/lshost.c` serves `IndigoHIDRegistrationPort` when `LSHOST_INDIGO` names a spool file. It keeps the send right,
  sends the two service messages, and sends each spool record to backboardd with the guest's time in every payload.
- `scripts/darwinuser/sim_input.py` (the input commands of `sim-ui`) builds the same bytes as the Mac and appends them to the spool: `tap`, `swipe`, `key`, `key-sequence`, `text`.
  `--self-test` compares 34 Mac messages byte by byte (time words masked). The runner cell is `darwinuser-sim-input-selftest`.
- `sim-launch --springboard` with `INIX_SIM_INPUT=1` makes an empty spool in the device data (`inix-indigo.spool`) and sets `LSHOST_INDIGO`. It is off by default: the springboard lane (14.INIX-865) has no Mac comparison with the HID system up.
- Lane `siminput` (`scripts/darwinuser/siminput_linux.sh`): TouchProbe (`fixtures/touchprobe.m`) gets the same inputs as the Mac run. Its touch and state lines must equal the Mac's.

## Shape of the CLI

The CLI follows `idb ui`: `tap X Y`, `swipe X1 Y1 X2 Y2`, `key CODE`, `text TEXT`. The device is `--udid` with `--home` (default `SIM_LAUNCH_HOME`).
14.INIX-811 adds `describe-all` to the same entry (`sim-ui`) and shares the device lookup.

## Not done yet

- The frame hash changes per input: it waits for the render cadence (14.INIX-916).
- Home button, two-finger touch and scroll: recorded and built, see `inix-937-input.md`.
- Keyboard modifiers, pressure: not recorded on the Mac yet.
