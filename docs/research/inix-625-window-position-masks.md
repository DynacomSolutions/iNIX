# INIX-625: AppKit window position masks

Task: 4.INIX-625, follow-up from INIX-618 (#639). Date 2026-11-03. Gate: the Linux output is byte-equal to Xcode 26.0 (17A324) and Xcode 27.0 (27A266a), or the input is refused with a reason; 0 WRONG.

Before this row, macnib.py wrote a window's `initialPositionMask` only with all four struts. Storyboards with any other mask were refused (PosPartial, PosRight at 12 targets). XIB windows ignored the mask: they always wrote the four-strut flags and the document's origin, which would have been WRONG for any other mask, or for a XIB window without one. No fixture had that shape, so nothing was reported.

## Oracle runs

| Run | Xcode | What |
|---|---|---|
| 41537393851 | 26.0 | `ib-oracle.yml` variant `masks625` on commit 25878f74 |
| 41537398531 | 27.0 | the same |

Fixtures: `examples/ib-fixtures/macos625`, written by `scripts/ib/gen_fixtures_625.py`:
- `Sb<struts>`: the 16 combinations of left, right, top and bottom struts on a storyboard window (from `macos618/PosAll`); `SbNone` is a mask element with no strut.
- `Xib<struts>`: the same 16 on a XIB window (from `macos/MainMenu.xib`), plus `XibNoMask`.
- `SbRTAt`, `SbNoneAt`: two of them at another document origin (37, 611).

Each was compiled at deployment targets 12.0 and 27.0. All 70 compiles exited 0 on both Xcodes. Evidence: `docs/research/artifacts/inix-625/oracle` (Xcode 26.0) and `oracle-xcode27`.

## Rule

Only two things change with the mask: `NSWTFlags` and `NSWindowRect`. Every other object in the nib is the same as with four struts. Both Xcodes, both targets, storyboards and XIBs agree.

**Flags.** The mask is 4 bits at bit 19 of `NSWTFlags` (the rest is 1610612736):
- horizontal: left only 1, right only 2, both or neither 3;
- vertical: bottom only 8, top only 4, both or neither 12;
- the value is horizontal | vertical, except left with bottom (AppKit's default anchoring), which is 0.

| | B | T | TB | none |
|---|---|---|---|---|
| L | 0 | 5 | 13 | 13 |
| R | 10 | 6 | 14 | 14 |
| LR | 11 | 7 | 15 | 15 |
| none | 11 | 7 | 15 | 15 |

No mask is the same as a mask without struts: 15, as before (macos618/App*).

**Rectangle.** An axis without a strut is centred on the design screen, in half points: x = (screen width − width) / 2, y = (screen height − height) / 2. An axis with a strut keeps the document's origin. So a window without a mask is centred on both axes, also in a XIB (`XibNoMask`: `{{720, 392.5}, {480, 270}}` on 1920 × 1055), and `SbRTAt` keeps (37, 611).

**Refused:** a mask with any other attribute, a value other than `YES`, or a child element (not seen in any document Xcode writes).

## Results

| Check | Xcode 26.0 | Xcode 27.0 |
|---|---|---|
| macos625 at 12.0 and 27.0 (35 documents each, 142 files) | 142 byte-equal | 142 byte-equal |
| macos618/PosPartial, PosRight; macos623-*/PosPartial, PosRight (11 targets) | byte-equal (were refused) | byte-equal |
| `ibcompare` over every fixture | 2,440 of 2,442 nibs byte-equal, the two known (SizeClasses, Window view) | the same |
| refused | none | none |
| WRONG | 0 | 0 |

`scripts/ib/selftest.py` checks the counts, that nothing is refused, and that a mask with `NO` or an unknown attribute is refused in a storyboard and in a XIB.

## Reproduce

```sh
gh workflow run ib-oracle.yml --ref inix-625 -f ref=<sha> -f variants=masks625 -f runner=xcode26   # and runner=xcode27
gh run view <id> --log > log.txt && python3 -I scripts/ib/extract_oracle.py log.txt OUT
python3 -I scripts/ib/selftest.py; INIX_IB_XCODE=27 python3 -I scripts/ib/ibcompare.py
```
