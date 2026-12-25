# 4.INIX-626: Interface Builder font metrics for non-ASCII titles and non-system fonts

Follow-up from 4.INIX-618 (#639). ibtool runs Auto Layout over a view's constrained controls and writes the solved frames into the nib, so a frame depends on
the width of each title in its font. Until now macnib.py had metrics for printable ASCII in the 13 pt system font only (`font_widths_618.json`), archived only
the `system` and `menu` meta fonts, and refused every other document.

Gate: equal to the Xcode 26 and Xcode 27 ibtool oracles, or refused with a reason; 0 WRONG.

## Where the metrics feed into the nib

* `font()` writes the cell's `NSFont` (`NSName`, `NSSize`, `NSfFlags`, for a text style also `NSTextStyleDescriptor` and `NSHasWidth`).
* `solve_frames()` turns each constrained push button and label into a rigid box of its intrinsic size and solves the edge and centre constraints; the
  intrinsic size comes from `text_width(title, font)`.
* On the stale path (a view with controls that have no metrics) the document's frames stand when each button's width agrees with the measured one.

## Oracle runs

`ib-oracle.yml` row `macos626` (target 12.0, variant `metrics626`): 77 storyboards from `scripts/ib/gen_fixtures_626.py`, compiled with ibtool, then
`scripts/ib/fontmetrics626.swift` loads every view nib with `NSNib` and prints, per control, the title, the runtime font, the intrinsic size and the typographic
width, and per runtime font the advances of the repertoire, every pair whose width differs from the sum of its advances, and the CJK advances and pair samples
(13 pt system font only).

| lane | run | Xcode | macOS |
|---|---|---|---|
| Xcode 26 | 41548557470 | 26.0 (17A324) | 26.5 (25F71) |
| Xcode 27 | 41548561996 | 27.0 (27A266a) | 26.5 |

Outputs in `docs/research/artifacts/inix-626/{oracle,oracle-xcode27}` (compiled nibs, logs, `fontmetrics626.txt.gz`, `run-id.txt`). The two lanes give the same
metrics and the same nibs. An earlier pair of runs (41546983347, 41546987970) lost the macos626 output: macOS `base64` writes one line, and the multi-megabyte
line was dropped from the job log; the step now wraps at 76 columns, prints the metrics last and drops pair differences below 1e-6.

Fixtures:

* `G01`–`G04`: 20 push buttons each in the system font with non-ASCII titles (Latin-1, Greek, Cyrillic, Latin Extended, CJK, kana, Hangul, emoji,
  combining marks, Hebrew, Arabic, Thai, Devanagari, a tab, ligatures).
* `F<font>`: 16 push buttons (10 ASCII and 6 Latin, Greek and Cyrillic titles) in each of 55 fonts: the `system` meta font at 9 to 24 pt, every other meta font,
  the weights, six text styles and 15 named fonts.
* `T<font>`: 6 labels in each of 17 fonts.

## Findings (identical on Xcode 26 and 27)

1. **Push buttons**: all 960 frames equal AppKit's intrinsic size, `ceil(width) + 24` by `24`, in every font and size, including 24 pt and CJK titles.
   The title width is the only per-font input.
2. **Labels** (hugging 251/750, pinned on one edge per axis): the alignment rect is `ceil(width)` by the font's label height; the frame is 2 points wider on
   each side, so `(leading − 2, top, ceil(width) + 4, height)`. Heights: system 9/10/11/12/13/14/17/24 pt give 11/13/14/15/16/17/20/28; bold 13, the
   SF text styles, Helvetica 13 and Times 13 give 16; Menlo 13 gives 15.
3. **Width model**: the sum of the advances plus each pair's difference from the sum of its two advances matches all 1038 measured titles in the repertoire
   exactly (to 1e-6), in all 39 runtime fonts.
4. **NSFont archive**: depends on the meta font and size, not only on the runtime font. Examples: `system` 9 pt and `miniSystem` give NSfFlags 3614, 11 pt
   and `smallSystem` 3100, 12 pt 4883, other sizes 1044; `label` 2843; `toolTip` 2329; `palette` 1815; `menuBar` 4112 at 14 pt; `user` is Helvetica 12 with
   273; `fixedUser` is Menlo 10 with 530; a named font is its name and size with int8 16; `LucidaGrande` and `SFMono-Regular` resolve to the system font
   (1044). Text styles are archived as the system font (bold for headline) at their size, int8 16, with a font descriptor naming
   `UICTFontTextStyle{Body,Caption1,Footnote,Headline,Title1,Title0}`; `titleBar` is system bold 13 with 787 and the Headline descriptor. The pop-up button's
   `menu` font keeps 1558 (Controls.storyboard); on a push button `menu` gives 1044.
5. **Sharing**: ibtool archives one NSFont per nib for most fonts but one per control for `fixedUser`, `label` 12, `menuBar` and `message` 11; it shares a
   catalog colour by name across controls.
6. `metaFont="userFixedPitch"` without a name does not compile in ibtool ("font name is required").
7. **CJK** (13 pt system font): every advance of U+3000–30FF, U+4E00–9FFF, U+AC00–D7A3 and U+FF01–FF9F was measured, but CJK pairs are not always
   additive: 4,800 of 1,244,919 sampled pairs differ (for example after a Hangul syllable before some Latin, Greek and Han characters, and Han before the
   two-dot leader).

## Implementation

* `scripts/ib/make_metrics_626.py` builds `scripts/ib/font_metrics_626.json.gz` (2.7 MB) from both lanes and asserts they agree, that every button is
  `ceil(width) + 24` by `24`, and that the 13 pt system font matches `font_widths_618.json` for ASCII (to its 6 decimals). It holds, per runtime font, the
  repertoire advances, the pair differences and the label height; per document font spec (the `<font>` attributes) the runtime font and the archived NSFont
  fields and sharing; and the CJK advances, the measured non-additive pairs and the CJK pair rule. `--check` compares with the committed table.
  `make_developer_dir.py` installs it.
* `macnib.font(…, measured=True)` (push buttons and labels) archives any of the 56 measured specs as ibtool does and refuses any other font with its spec.
* `macnib.text_width(title, font)` uses the per-font table. A CJK pair is accepted when it was sampled, or when its kind was sampled often enough with no
  exception: a CJK class next to one repertoire character on one side with at least 300 samples (2337 rules), or two CJK classes with at least 1000 samples
  (Han–Han, Hangul–Hangul, Han then Hangul). Anything else is refused.
* `solve_frames` solves push buttons in any measured font and labels with a measured height and one constraint per axis; a stretched label stays a control
  without metrics, as before. The stale path checks button widths in any measured font.

## Results

`scripts/ib/ibcompare.py` corpus `macos626` (target 12.0), both lanes:

| lane | documents equal | files equal | refused | WRONG |
|---|---|---|---|---|
| Xcode 26 | 74 | 222 | 3 | 0 |
| Xcode 27 | 74 | 222 | 3 | 0 |

Per title (`text_width` against the oracle's intrinsic width, 960 buttons and 102 labels): 1038 equal, 24 refused, 0 WRONG on both lanes. Every other corpus
is unchanged (macos 349 equal and the known Window difference; macos618, macos618b–e and macos623 at 11 targets equal or refused as before).

Refused documents:

| document | reason |
|---|---|
| FUserFixed | `userFixedPitch` without a name does not compile in ibtool either |
| G03 | the kana pair `ひら` (and other kana, CJK punctuation and fullwidth pairs) was not measured |
| G04 | emoji, combining marks, Hebrew, Arabic, Thai, Devanagari and the tab are outside the measured repertoire |

Still refused: fonts and sizes not in the table, characters outside the repertoire (Latin-1, Latin Extended-A, Greek, Cyrillic, general punctuation, € and ™
in every font; CJK only in the 13 pt system font), unmeasured CJK pairs, and right-to-left or complex scripts, whose width depends on shaping.
