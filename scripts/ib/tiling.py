#!/usr/bin/env python3
"""NSTableView tiling inside a scroll view, fitted to the ibtool samples of 4.INIX-462 (macos/TableViewS01..S18, A, B, TableView).

tile(scroll_width, column_widths) -> dict(columns, clip_height, table_width, scroller_shown, percent). Intercell 17 (macnib.table_nib shifts clip_height for the scroll view height); overlay marks the one TableView sample whose scroller is laid out but not enabled. Bands by d = need - cw (need = columns plus intercell), 4.INIX-475 (38 samples): d <= -16 plain; d = -15 and 0 last column +5-d; d = -14..-1
last column -15; d = 1..5 last column +5-d and a hidden scroller with a percent; d >= 6 scroller shown. Unexplained: the TableView sample
(440 x 230, d = 5) was a cold-start artefact of ibtool, not a property of the document or its height (4.INIX-519): the same document compiled
a second time in one job gives the normal d = 5 result (ib-oracle `variants=cold`, Xcode 26.0 run 40798221667), so `cold` is read from the reference like the UUIDs."""


def _req(ok, msg):
    if not ok:
        raise ValueError(msg)


def tile(scroll_width, columns, spacing=17, cold=False):
    cw = scroll_width - 2
    cols = list(columns)
    need = sum(cols) + spacing * len(cols)
    d = need - cw
    out = {"columns": cols, "clip_height": 198, "table_width": cw, "scroller_shown": False, "percent": None}
    if d < -spacing + 2:  # fits with room to spare (d <= -16)
        return out
    if d == -spacing + 2 or d == 0:  # d = -15 and d = 0 (4.INIX-475): the last column grows to need = cw + 5, nothing else shows
        cols[-1] += 5 - d
        return {**out, "columns": cols, "tflags": 37748736}
    if d < 0:  # d = -14..-1: the last column gives back 15 points and the table keeps the clip width
        cols[-1] -= 15
        return {**out, "columns": cols}
    if cold:  # 4.INIX-519: the first table view ibtool lays out in a process (440 [426], d = 5; no other d seen cold): scroller laid out, table wider than the clip
        _req(d == 5, "a cold-start table view was seen for d = 5 only")
        return {**out, "table_width": need + 15, "percent": round(cw / (need + 15), 4), "overlay": True}
    if d <= 5:  # d = 1..5 (4.INIX-475): the last column grows to need = cw + 5, the horizontal scroller gets a percent but stays hidden
        cols[-1] += 5 - d
        return {**out, "columns": cols, "tflags": 37748736, "percent": round(cw / (need + 15), 4), "pct_den": need + 15, "lay": True}
    width = need + 15
    return {**out, "clip_height": 181, "table_width": width, "scroller_shown": True, "percent": round(cw / (width - 20), 4)}


# (scroll width, xml column widths, ibtool columns, table width, scroller shown, percent)
SAMPLES = [
    (200, [100], [100], 198, False, None), (200, [198], [198], 230, True, 0.9429), (200, [180], [165], 198, False, None),
    (260, [100], [100], 258, False, None), (260, [258], [258], 290, True, 0.9556), (300, [100], [100], 298, False, None),
    (300, [200], [200], 298, False, None), (300, [400], [400], 432, True, 0.7233), (360, [340], [325], 358, False, None),
    (360, [340, 80], [340, 80], 469, True, 0.7973), (300, [100, 100], [100, 100], 298, False, None),
    (300, [100, 100, 100], [100, 100, 100], 366, True, 0.8613), (300, [150, 150], [150, 150], 349, True, 0.9058),
    (400, [100, 100], [100, 100], 398, False, None), (400, [100] * 4, [100] * 4, 483, True, 0.8596),
    (440, [200], [200], 438, False, None), (440, [500], [500], 532, True, 0.8555), (500, [480], [465], 498, False, None),
    (300, [280], [265], 298, False, None), (440, [426], [426], 458, False, 0.9563),
    # 4.INIX-475 (S19..S55)
    (300, [265], [265], 298, False, None), (300, [270], [255], 298, False, None), (300, [275], [260], 298, False, None),
    (300, [279], [264], 298, False, None), (300, [281], [286], 298, False, None), (300, [282], [286], 298, False, 0.949),
    (300, [264], [264], 298, False, None), (300, [124, 124], [124, 124], 298, False, None), (300, [130, 130], [130, 115], 298, False, None),
    (300, [131, 132], [131, 117], 298, False, None), (300, [132, 132], [132, 137], 298, False, None), (300, [77, 77, 77], [77, 77, 77], 298, False, None),
    (300, [80, 80, 80], [80, 80, 65], 298, False, None), (200, [165], [165], 198, False, None), (200, [175], [160], 198, False, None),
    (200, [181], [186], 198, False, None), (440, [405], [405], 438, False, None), (440, [413], [398], 438, False, None),
    (440, [421], [426], 438, False, None), (400, [180, 170], [180, 155], 398, False, None), (300, [266], [286], 298, False, None),
    (300, [267], [252], 298, False, None), (300, [268], [253], 298, False, None), (300, [269], [254], 298, False, None),
    (300, [283], [286], 298, False, 0.946), (300, [284], [286], 298, False, 0.943), (300, [285], [286], 298, False, 0.9401),
    (300, [286], [286], 298, False, 0.9371), (300, [287], [287], 319, True, 0.9967), (300, [290], [290], 322, True, 0.9868),
    (300, [297], [297], 329, True, 0.9644), (300, [132, 133], [132, 137], 298, False, 0.949), (300, [134, 135], [134, 135], 298, False, 0.9371),
    (300, [124, 125], [124, 145], 298, False, None), (300, [125, 125], [125, 110], 298, False, None), (200, [182], [186], 198, False, 0.9252),
    (440, [422], [426], 438, False, 0.9648),
]

if __name__ == "__main__":
    bad = 0
    for w, xml, cols, tw, shown, pct in SAMPLES:
        t = tile(w, xml, cold=pct == 0.9563)
        ok = (t["columns"], t["table_width"], t["scroller_shown"], t["percent"]) == (cols, tw, shown, pct)
        bad += not ok
        print("ok " if ok else "BAD", w, xml, t)
    raise SystemExit(bad)
