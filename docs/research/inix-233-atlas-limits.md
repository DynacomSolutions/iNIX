# 4.INIX-233: atlas limits from actool probes

> Superseded for the cut: 4.INIX-383 found it (18050 px of area per scale step, plus a block after the first cut) and replaced `ATLAS_BUDGET`; see `inix-383-atlas-cut.md`. The tables below are the 2x measurements it was found from.

Probe catalogues (solid-colour PNGs, watchOS, 2x unless stated) compiled with actool on the macOS runner: runs 39201351831 (area, sweep, budget, class, icon; 252 cars) and 39595501022 (fit2a, fit2b, fit2c; 372 cars). The cars were decoded offline with `selftest_atlas.oracle_atlases`. Raw cars are not committed.

## Proven

- Single bitmap area: 256x141 (36096), 188x192 (36096), 189x191 and 191x189 (36099) pack beside a smaller mate; 190x190 and 361x100 (36100) do not; 400x92, 128x289, 200x185, 300x123 do not. `ATLAS_MAX_AREA = 36099`. The earlier 32768 was wrong.
- A bitmap over the limit does not make its mate pack: the lone 20x20 and 21x21 stay layout 12 (`lone*`, `s233`). Exception, not modelled: two equal 36100 px bitmaps pack together (`pair190x190`, `pair361x100`), and the area probe `sq190` produced a 24x24 sheet for its 20x20 partner.
- Classes (`ZZZZPackedAsset-2.<opaque>.<gray>`): translucent RGBA 2.0.0, translucent GA8 2.0.1, opaque RGB 2.1.0, opaque G8 2.1.1; dimension1 numbers them in that order (`class-all4`). GA8 is 2.0.1, not 2.1.1.
- A class with one member is not packed (`b*n1`). Icon slots (square) follow the same classes (`icon-transl` 2.0.0, `icon-opaque` 2.1.0).
- The packer reproduces the real positions of 91, 23 and 4 member sheets exactly.

## Stays and cuts (members of one class; n stays, member n+1 starts a new sheet)

| Members | n stays | Sheet |
|---|---|---|
| 1x1 | no cut up to 40 | |
| 10x10 | no cut up to 70 | |
| 20x20 | 91 | 222x222 |
| 30x30 | 41 | 226x194 |
| 40x40 | 23 | 212x212 |
| 60x60 | 11 | 250x188 |
| 80x80 | 6 | 248x166 |
| 100x100 | 4 | 206x206 |
| 150x150 | 2 | 306x154 |
| 180x180 | 2 | 366x184 |
| 200x20 | 10 | 406x200 |
| 20x200 | 10 | 222x204 |
| 100x100 then 40x40 | 18 | 230x230 |
| 180x180 then 40x40 | 4 | 226x184 |
| 300x94 then 40x40 | 6 | 304x140 |
| 180, 120, 87 (iOS 3x) then 60 | 3 | 306x272 |
| 300x94, 84, 84 then 58 | 3 | 304x184 |

## Rejected cut models (none separates all stays from all cuts)

Sum of (w + h) over the members (the 800 of 4.INIX-184: 1x1 and 10x10 never cut, 40x40 stays at 1840); sum of w*h; sum of (w+g)(h+g) for g from -10 to 59; member count; sheet area; sheet side lengths; a power law of the member area; linear combinations of two of these. The raw area sum fits the 20, 30, 40 and 80 px squares and the big-first families (limit about 38800..39400) but not 60x60 (39600 stays), 100x100 and 200x20 (40000 stay), 300x94 + 84 + 84 (42312 stays) or the iOS 3x sheet (54369 stays). The cut member would also have fitted in a free node. `ATLAS_BUDGET = 800` stays as a documented shortcut; fit it in the follow-up row.

## Missing cars

Run 39595501022 printed 380 exit markers and 372 cars. The 8 without a car are `fit2c-s3-100x100n1..n8`: actool exited 0 but wrote no `Assets.car` (reason not established; the probes are the only 3x watch imagesets, so a 3x watch image is the likely cause), so the script printed only the exit file. 4.INIX-383: watchOS has only 2x images (actool warns `has an unassigned child` and writes no car); the 1x and 3x probes use iOS.
