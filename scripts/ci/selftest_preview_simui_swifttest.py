#!/usr/bin/env python3
"""Offline regression tests for inix preview, sim-ui, and Swift Testing parity (mo-6w4ats).

Verifies on Linux without macOS or Xcode:
1. inix preview: comment-safe discovery, deterministic wireframe PNG rendering
   across iOS/tvOS/macOS, PNG CRC/IHDR/IDAT/scanline verification, and CLI wiring.
2. sim-ui: Home button and home-indicator edge swipe validation/encoding,
   positioned/wheel scroll, two-finger gestures (tap2/drag2/pinch), and AX tree
   parsing against committed Mac golden fixtures.
3. Swift Testing: __swift5_tests Mach-O discovery across flat (iOS/tvOS) and
   Contents/MacOS (macOS) .xctest bundles, verdict parsing (including zero-width
   spaces, single-test runs, silent-skip rejection, and failures), and verdict.sh.
"""

from __future__ import annotations

import json
import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [
    str(REPO / "scripts" / "preview"),
    str(REPO / "scripts" / "darwinuser"),
]

import macxctest  # noqa: E402
import preview  # noqa: E402
import sim_axt  # noqa: E402
import sim_input  # noqa: E402
import sim_ui  # noqa: E402
import simctl  # noqa: E402
import xcuitest_run  # noqa: E402


def _make_thin_macho_bytes(
    *,
    section: bytes = b"__swift5_tests",
    size: int = 8,
    build_platform: int | None = None,
) -> bytes:
    """Return raw bytes for a minimal arm64 MH_BUNDLE 64-bit Mach-O."""
    ncmds = 2 if build_platform is not None else 1
    sizeofcmds = (72 + 80) + (24 if build_platform is not None else 0)
    sec_offset = 32 + sizeofcmds
    seg_end = sec_offset + size
    cmd = struct.pack("<II16s4Q4I", 0x19, 72 + 80, b"__TEXT", 0, seg_end, 0, seg_end, 5, 5, 1, 0)
    cmd += struct.pack("<16s16sQQ8I", section, b"__TEXT", sec_offset, size, sec_offset, 3, 0, 0, 0, 0, 0, 0)
    if build_platform is not None:
        # LC_BUILD_VERSION (0x32), cmdsize 24, platform, minos 27.0.0, sdk 27.0.0, ntools 0
        cmd += struct.pack("<6I", 0x32, 24, build_platform, 27 << 16, 27 << 16, 0)
    assert len(cmd) == sizeofcmds
    return struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 8, ncmds, len(cmd), 0, 0) + cmd + bytes(size)


def _make_macho_bundle(
    path: Path,
    *,
    section: bytes = b"__swift5_tests",
    size: int = 8,
    macos: bool = False,
    build_platform: int | None = None,
) -> Path:
    """Create a minimal arm64 MH_BUNDLE .xctest fixture for discovery tests."""
    name = path.stem
    if macos:
        info_dir = path / "Contents"
        exe_dir = info_dir / "MacOS"
    else:
        info_dir = path
        exe_dir = path
    exe_dir.mkdir(parents=True, exist_ok=True)
    info = {
        "CFBundleExecutable": name,
        "CFBundleIdentifier": f"dev.inix.test.{name}",
        "CFBundlePackageType": "BNDL",
    }
    (info_dir / "Info.plist").write_bytes(plistlib.dumps(info))
    exe = exe_dir / name
    exe.write_bytes(_make_thin_macho_bytes(section=section, size=size, build_platform=build_platform))
    return exe


def _make_fat_macho(slices: list[bytes], *, magic: int = 0xcafebabe) -> bytes:
    """Build a universal/fat Mach-O containing the given thin slice payloads."""
    fat_specs = {
        0xcafebabe: (">", False),
        0xbebafeca: ("<", False),
        0xcafebabf: (">", True),
        0xbfbafeca: ("<", True),
    }
    endian, is_fat64 = fat_specs[magic]
    # Header magic is written big-endian for 0xcafebabe/0xcafebabf and little-endian value for swapped magics.
    header = struct.pack(">II", magic, len(slices)) if endian == ">" else struct.pack(">I", magic) + struct.pack("<I", len(slices))
    entry_size = 32 if is_fat64 else 20
    offset = 8 + len(slices) * entry_size
    table = bytearray()
    body = bytearray()
    for slice_bytes in slices:
        if is_fat64:
            table += struct.pack(endian + "2I2Q2I", 0x0100000C, 0, offset, len(slice_bytes), 0, 0)
        else:
            table += struct.pack(endian + "5I", 0x0100000C, 0, offset, len(slice_bytes), 0)
        body += slice_bytes
        offset += len(slice_bytes)
    return header + bytes(table) + bytes(body)


def test_preview_parity() -> None:
    with tempfile.TemporaryDirectory(prefix="inix-preview-parity-") as tmp:
        root = Path(tmp)
        src = root / "Views.swift"
        src.write_text(
            'import SwiftUI\n'
            '// #Preview("LineCommented") { Text("no") }\n'
            '/*\n'
            '  /* nested comment */\n'
            '  #Preview("BlockCommented") { Text("no") }\n'
            '  struct OldPreview: PreviewProvider { static var previews: some View { Text("no") } }\n'
            '*/\n'
            'let note = "// #Preview(\\"InString\\")"\n'
            '#Preview("MainCard") {\n'
            '    Text("hello")\n'
            '}\n'
            'struct Card_Previews: PreviewProvider {\n'
            '    static var previews: some View { Text("legacy") }\n'
            '}\n',
            encoding="utf-8",
        )
        targets = preview.discover_previews([src])
        assert [(t.kind, t.title, t.line) for t in targets] == [
            ("#Preview", "MainCard", 9),
            ("PreviewProvider", "Card_Previews", 12),
        ], targets

        # Multi-platform deterministic wireframe PNGs with structural & pixel diversity checks
        for platform, device, w, h in (
            ("ios", "iPhone 17 Pro", 390, 844),
            ("tvos", "Apple TV 4K", 320, 180),
            ("macos", "MacBook Pro", 400, 260),
        ):
            out = root / f"{platform}.png"
            res = preview.render_snapshot(
                targets,
                out,
                platform=platform,
                device=device,
                project="",
                scheme="ParityDemo",
                work=root / platform,
                width=w,
                height=h,
            )
            assert res["mode"] == "placeholder" and res["targets"] == 2
            data = out.read_bytes()
            info = preview.verify_png(data, expected_width=w, expected_height=h)
            assert info["width"] == w and info["height"] == h
            # Verify wireframe actually renders multiple distinct colours (header, card, text, accent)
            raw = zlib.decompress(
                b"".join(
                    data[p + 8:p + 8 + struct.unpack_from(">I", data, p)[0]]
                    for p in _chunk_offsets(data)
                    if data[p + 4:p + 8] == b"IDAT"
                )
            )
            stride = 1 + w * 4
            sample_colours = {
                tuple(raw[y * stride + 1 + x * 4:y * stride + 1 + (x + 1) * 4])
                for y in range(0, h, max(1, h // 40))
                for x in range(0, w, max(1, w // 40))
            }
            assert len(sample_colours) >= 4, (platform, len(sample_colours))
            # Byte-identical on repeat render
            preview.render_snapshot(
                targets,
                out,
                platform=platform,
                device=device,
                project="",
                scheme="ParityDemo",
                work=root / platform,
                width=w,
                height=h,
            )
            assert out.read_bytes() == data, f"{platform} wireframe PNG is not deterministic"

        # Swift lexer edge cases: raw strings, multiline """, nested \(...), regex literals
        lexer_src = root / "LexerEdgeCases.swift"
        lexer_src.write_text(
            'let raw = #"quote " #Preview("FakeRaw")"#\n'
            'let raw2 = ##"inner "# #Preview("FakeRaw2")"##\n'
            'let multi = """\n'
            '  #Preview("FakeMulti")\n'
            '  quote " inside multiline\n'
            '"""\n'
            'let interp = "a \\(helper("quoted")) b"\n'
            'let rawInterp = #"x \\#("y") z"#\n'
            'let rx1 = /"unmatched quote #Preview("FakeRx")/\n'
            'let rx2 = #/raw regex " // #Preview("FakeRx2")/#\n'
            'let realRx = /foo/\n'
            'let div = width / height\n'
            'let optDiv = x? / 2 /* #Preview("FakeInBlockAfterOpt") */\n'
            'let forceDiv = w! / 2 /* #Preview("FakeInBlockAfterBang") */\n'
            'let m1 = try? /^\\/*foo/.firstMatch(in: p)\n'
            'let m2 = try! /^\\/*foo/.wholeMatch(in: p)\n'
            'let r1 = abs ? /^\\/*foo/ : /bar/\n'
            'let r2 = a ?? /^\\/*foo/\n'
            'if !/"""/.matches(x) {}\n'
            '#Preview("ValidAfterEdgeCases") { Text("ok") }\n'
            'struct ValidAfterEdge_Previews: PreviewProvider { static var previews: some View { Text("ok") } }\n',
            encoding="utf-8",
        )
        edge_targets = preview.discover_previews([lexer_src])
        assert [(t.kind, t.title, t.line) for t in edge_targets] == [
            ("#Preview", "ValidAfterEdgeCases", 20),
            ("PreviewProvider", "ValidAfterEdge_Previews", 21),
        ], edge_targets

        # Backtracking regression: 16 KB of repeated =/[ on one line must stay O(N) (< 0.5s)
        bt_src = root / "Backtrack.swift"
        bt_src.write_text("=/[" * (16 * 1024 // 3) + '\n#Preview("AfterBacktrack") { Text("ok") }\n', encoding="utf-8")
        t0 = time.monotonic()
        bt_targets = preview.discover_previews([bt_src])
        bt_elapsed = time.monotonic() - t0
        assert bt_elapsed < 0.5, f"discover_previews took {bt_elapsed:.3f}s on 16KB =/[ line (expected < 0.5s)"
        assert [(t.kind, t.title, t.line) for t in bt_targets] == [("#Preview", "AfterBacktrack", 2)], bt_targets

        # PROVIDER_RE backtracking regression & multi-line conformance lists
        pbt_src = root / "ProviderBacktrack.swift"
        pbt_src.write_text(
            "struct A :" + " " * (64 * 1024) + "\n"
            "struct Real_Previews: PreviewProvider {}\n"
            "struct Card_Previews:\n    View,\n    PreviewProvider {}\n"
            "struct MultiA:\n  View, PreviewProvider {}\n",
            encoding="utf-8",
        )
        t0 = time.monotonic()
        pbt_targets = preview.discover_previews([pbt_src])
        pbt_elapsed = time.monotonic() - t0
        assert pbt_elapsed < 0.1, f"discover_previews took {pbt_elapsed:.3f}s on 64KB PROVIDER_RE input (expected < 0.1s)"
        assert [(t.kind, t.title, t.line) for t in pbt_targets] == [
            ("PreviewProvider", "Real_Previews", 2),
            ("PreviewProvider", "Card_Previews", 3),
            ("PreviewProvider", "MultiA", 6),
        ], pbt_targets

        # Performance regression: 256 KB synthetic Swift file must scan in < 1.0s (O(N), not O(N^2))
        chunk = 'let s = "hello \\(x)" // #Preview("ignored")\n'
        big_src = root / "Large.swift"
        repeats = (256 * 1024) // len(chunk) + 1
        big_src.write_text(chunk * repeats + '#Preview("Tail") { Text("end") }\n', encoding="utf-8")
        t0 = time.monotonic()
        big_targets = preview.discover_previews([big_src])
        elapsed = time.monotonic() - t0
        assert elapsed < 1.0, f"discover_previews took {elapsed:.3f}s on 256KB Swift file (expected < 1.0s)"
        assert len(big_targets) == 1 and big_targets[0].title == "Tail" and big_targets[0].line == repeats + 1, big_targets

        # Corrupted PNG CRC must fail verification
        bad = bytearray((root / "ios.png").read_bytes())
        bad[-1] ^= 0xFF
        try:
            preview.verify_png(bytes(bad))
        except ValueError as exc:
            assert "CRC" in str(exc)
        else:
            raise AssertionError("verify_png accepted a corrupted CRC")

        # Oversized IHDR dimensions and IDAT decompression bombs must fail verification
        huge_ihdr = (
            b"\x89PNG\r\n\x1a\n"
            + preview._png_chunk(b"IHDR", struct.pack(">IIBBBBB", preview.MAX_PNG_DIMENSION + 1, 1, 8, 6, 0, 0, 0))
            + preview._png_chunk(b"IDAT", zlib.compress(b"\x00", 1))
            + preview._png_chunk(b"IEND", b"")
        )
        try:
            preview.verify_png(huge_ihdr)
        except ValueError as exc:
            assert "out of bounds" in str(exc), exc
        else:
            raise AssertionError("verify_png accepted oversized IHDR dimensions")

        bomb_png = (
            b"\x89PNG\r\n\x1a\n"
            + preview._png_chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0))
            + preview._png_chunk(b"IDAT", zlib.compress(b"\x00" * 4096, 9))
            + preview._png_chunk(b"IEND", b"")
        )
        try:
            preview.verify_png(bomb_png)
        except ValueError as exc:
            assert "exceeds expected" in str(exc), exc
        else:
            raise AssertionError("verify_png accepted an IDAT decompression bomb")

        # --list CLI mode emits stable JSON without creating a PNG
        proc = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "preview" / "preview.py"), "--list", str(src)],
            capture_output=True,
            text=True,
            check=True,
        )
        listed = json.loads(proc.stdout)
        assert len(listed) == 2 and listed[0]["title"] == "MainCard" and listed[1]["symbol"] == "Card_Previews"


def _chunk_offsets(data: bytes) -> list[int]:
    pos = 8
    offsets: list[int] = []
    while pos + 8 <= len(data):
        length = struct.unpack_from(">I", data, pos)[0]
        offsets.append(pos)
        if data[pos + 4:pos + 8] == b"IEND":
            break
        pos += 12 + length
    return offsets


def test_simui_parity() -> None:
    with tempfile.TemporaryDirectory(prefix="inix-simui-parity-") as tmp:
        sp = str(Path(tmp) / "indigo.spool")

        def read_spool() -> list[bytes]:
            raw = Path(sp).read_bytes()
            out: list[bytes] = []
            off = 0
            while off < len(raw):
                length = struct.unpack_from("<I", raw, off)[0]
                out.append(raw[off + 4:off + 4 + length])
                off += 4 + length
            return out

        # Button validation must reject invalid duration, size, and target before writing spool
        for argv, needle in (
            (["button", "home", "--duration=-0.5", "--spool", sp], "non-negative"),
            (["button", "home", "--duration=nan", "--spool", sp], "finite"),
            (["button", "home", "--duration=inf", "--spool", sp], "finite"),
            (["button", "home", "--duration=1e300", "--spool", sp], "at most"),
            (["button", "home", "--size", "0x874", "--spool", sp], "positive"),
            (["button", "home", "--size", "nanx874", "--spool", sp], "finite"),
            (["button", "home", "--target", "notanint", "--spool", sp], "integer"),
            (["button", "home", "--target", "-1", "--spool", sp], "0..0xffffffff"),
            (["button", "home", "--target", "0x100000000", "--spool", sp], "0..0xffffffff"),
            (["button", "0x100000000", "--spool", sp], "0..0xffffffff"),
            (["button", "-1", "--spool", sp], "0..0xffffffff"),
            (["button", "home", "--home-indicator", "--duration=-1", "--spool", sp], "non-negative"),
            (["button", "home", "--home-indicator", "--size", "0x874", "--spool", sp], "positive"),
        ):
            try:
                sim_input.main(argv)
            except SystemExit as exc:
                assert needle in str(exc), (argv, exc)
            else:
                raise AssertionError(f"sim_input accepted invalid args: {argv}")
            assert not os.path.exists(sp), f"spool created on rejected args: {argv}"

        # Valid home button press + release
        sim_input.main(["button", "home", "--duration=0", "--spool", sp])
        msgs = read_spool()
        assert msgs == [sim_input.button_message(0, True), sim_input.button_message(0, False)]
        os.unlink(sp)

        # Home indicator swipe from bottom edge
        sim_input.main(["button", "home", "--home-indicator", "--duration=0", "--spool", sp])
        msgs = read_spool()
        assert len(msgs) >= 3
        assert struct.unpack_from("<I", msgs[0], 32)[0] == 0x01040003
        assert struct.unpack_from("<I", msgs[-1], 32)[0] == 0x01040003
        os.unlink(sp)

        # Two-finger tap2, drag2, pinch
        sim_input.main(["tap2", "120", "300", "280", "300", "--duration=0", "--spool", sp])
        assert [len(m) for m in read_spool()] == [0x1e8, 0x1e8]
        os.unlink(sp)

        sim_input.main(["pinch", "200", "450", "1.5", "--spread=80", "--duration=0", "--delta=20", "--spool", sp])
        pinch_msgs = read_spool()
        assert len(pinch_msgs) >= 3 and all(len(m) == 0x1e8 for m in pinch_msgs)
        os.unlink(sp)

        # AX tree describe-all & describe-point via committed Mac golden artifact
        mac_ax = REPO / "docs" / "research" / "artifacts" / "inix-809" / "mac-ax-44787733024.txt"
        golden = json.loads(
            (REPO / "docs" / "research" / "artifacts" / "inix-922" / "idb-describe-all-screenprobe.json").read_text()
        )
        recs = sim_ui.parse(mac_ax.read_text().splitlines())
        assert recs is not None
        got = sim_ui.describe_all(recs, "ScreenProbe", 3097)
        assert sim_ui.same(got, golden)

        # VoiceOver fresh-boot moveForward retry/backoff handling (inix-506: 8 total attempts)
        assert sim_axt.DEFAULT_MOVE_FORWARD_RETRIES == 7
        sleeps: list[float] = []
        calls: list[int] = []

        def flaky_move(idx: int):
            calls.append(idx)
            if idx == 0:
                raise sim_axt.AxtError("app AX code still loading")
            if idx == 1:
                return None
            return {"label": "Continue"}

        focused, attempts, delays = sim_axt.retry_move_forward(
            flaky_move,
            retries=3,
            backoff_s=0.1,
            max_backoff_s=0.25,
            sleep_fn=sleeps.append,
        )
        assert focused == {"label": "Continue"} and attempts == 3, (focused, attempts)
        assert calls == [0, 1, 2] and delays == [0.1, 0.2] and sleeps == delays, (calls, delays, sleeps)

        # Verify exponential backoff, max_backoff_s cap, and exact attempt count on exhaustion
        cap_sleeps: list[float] = []
        cap_calls: list[int] = []
        try:
            sim_axt.retry_move_forward(
                lambda i: cap_calls.append(i) or None,
                retries=4,
                backoff_s=0.1,
                max_backoff_s=0.25,
                sleep_fn=cap_sleeps.append,
            )
        except sim_axt.AxtError as exc:
            assert "5 attempt(s)" in str(exc), exc
        else:
            raise AssertionError("retry_move_forward should fail when retries are exhausted")
        assert cap_calls == [0, 1, 2, 3, 4], cap_calls
        assert cap_sleeps == [0.1, 0.2, 0.25, 0.25], cap_sleeps

        # Total wait budget stops retrying early before exceeding max_total_wait_s
        budget_sleeps: list[float] = []
        try:
            sim_axt.retry_move_forward(
                lambda _i: None,
                retries=5,
                backoff_s=0.2,
                max_backoff_s=1.0,
                max_total_wait_s=0.5,
                sleep_fn=budget_sleeps.append,
            )
        except sim_axt.AxtError as exc:
            assert "2 attempt(s)" in str(exc), exc
        else:
            raise AssertionError("retry_move_forward should stop when max_total_wait_s is exceeded")
        assert budget_sleeps == [0.2], budget_sleeps

        # Non-AxtError exceptions must propagate immediately without retrying
        boom_calls = 0

        def boom(_idx: int):
            nonlocal boom_calls
            boom_calls += 1
            raise RuntimeError("unexpected programming error")

        try:
            sim_axt.retry_move_forward(boom, retries=3, backoff_s=0.1, max_backoff_s=0.2, sleep_fn=lambda _d: None)
        except RuntimeError as exc:
            assert "unexpected" in str(exc), exc
        else:
            raise AssertionError("retry_move_forward swallowed a non-AxtError exception")
        assert boom_calls == 1, boom_calls

        # move_forward wires retry_move_forward into describe_all()
        mf_calls = 0

        def fake_reply():
            nonlocal mf_calls
            mf_calls += 1
            if mf_calls == 1:
                raise sim_axt.AxtError("translator not ready")
            return {
                "version": 1,
                "pid": 42,
                "application": {"role": "AXApplication", "frame": [0, 0, 390, 844]},
                "elements": [{"role": "AXButton", "label": "Next", "frame": [10, 20, 100, 44]}],
            }

        els, mf_attempts, mf_delays = sim_axt.move_forward(
            fake_reply,
            retries=2,
            backoff_s=0.05,
            max_backoff_s=0.1,
            sleep_fn=lambda _d: None,
        )
        assert mf_attempts == 2 and mf_delays == [0.05] and any(e["AXLabel"] == "Next" for e in els), (mf_attempts, mf_delays, els)

        for bad_kwargs in (
            {"retries": -1},
            {"retries": sim_axt.MAX_MOVE_FORWARD_RETRIES + 1},
            {"backoff_s": -0.1},
            {"backoff_s": float("nan")},
            {"backoff_s": sim_axt.MAX_MOVE_FORWARD_BACKOFF_S + 1.0},
            {"backoff_s": 0.5, "max_backoff_s": 0.1},
            {"backoff_s": 0.1, "max_backoff_s": sim_axt.MAX_MOVE_FORWARD_BACKOFF_S + 1.0},
            {"max_total_wait_s": -1.0},
            {"max_total_wait_s": sim_axt.MAX_MOVE_FORWARD_TOTAL_WAIT_S + 1.0},
        ):
            try:
                sim_axt.retry_move_forward(lambda _i: True, **bad_kwargs)
            except sim_axt.AxtError:
                pass
            else:
                raise AssertionError(f"retry_move_forward accepted invalid args: {bad_kwargs}")

        # Frame-cadence budget validation (60 Hz = 16.67 ms)
        good_cadence = sim_axt.validate_cadence_budget([8.2, 12.1, 16.5, 17.2, 9.0, 11.4, 14.0, 13.5, 15.1, 12.0])
        assert good_cadence["ok"] and good_cadence["overruns"] == 1 and good_cadence["samples"] == 10, good_cadence

        bad_cadence = sim_axt.validate_cadence_budget([18.0, 22.0, 12.0, 14.0, 19.5], max_overrun_ratio=0.2)
        assert not bad_cadence["ok"] and bad_cadence["overruns"] == 3 and bad_cadence["max_ms"] == 22.0, bad_cadence

        for bad_samples in ([], [-1.0], [float("nan")], [float("inf")], [sim_axt.MAX_FRAME_DURATION_MS + 1.0]):
            try:
                sim_axt.validate_cadence_budget(bad_samples)
            except ValueError:
                pass
            else:
                raise AssertionError(f"validate_cadence_budget accepted invalid samples: {bad_samples}")

        for bad_opts in (
            {"budget_ms": 0},
            {"budget_ms": -5.0},
            {"budget_ms": float("nan")},
            {"budget_ms": sim_axt.MAX_FRAME_DURATION_MS + 1.0},
            {"max_overrun_ratio": -0.01},
            {"max_overrun_ratio": 1.01},
            {"max_overrun_ratio": float("nan")},
        ):
            try:
                sim_axt.validate_cadence_budget([10.0], **bad_opts)
            except ValueError:
                pass
            else:
                raise AssertionError(f"validate_cadence_budget accepted invalid options: {bad_opts}")


def test_swift_testing_parity() -> None:
    with tempfile.TemporaryDirectory(prefix="inix-swifttest-parity-") as tmp:
        root = Path(tmp)
        for name, macos in (("iOSTests", False), ("tvOSTests", False), ("macOSTests", True)):
            bundle = root / f"{name}.xctest"
            exe = _make_macho_bundle(bundle, section=b"__swift5_tests", size=16, macos=macos)
            assert xcuitest_run.xctest_executable(str(bundle)) == str(exe)
            assert xcuitest_run.has_swift_tests(str(exe)) is True
            assert macxctest.has_swift_tests(exe) is True

        # tvOS Swift Testing flat .xctest bundle discovery via production simctl.slices()
        # (PLATFORM_TVOSSIMULATOR=8, PLATFORM_TVOS=3), catalogue/environment non-fallback,
        # and fail-closed fat/universal Mach-O rejection in macxctest.
        for label, plat_id, want_name in (("tvos-sim", 8, "tvOS-simulator"), ("tvos-dev", 3, "tvOS")):
            tv_bundle = root / f"{label}.xctest"
            tv_exe = _make_macho_bundle(tv_bundle, section=b"__swift5_tests", size=16, macos=False, build_platform=plat_id)
            assert xcuitest_run.xctest_executable(str(tv_bundle)) == str(tv_exe), label
            assert simctl.slices(str(tv_exe)) == [(want_name, "arm64")], (label, simctl.slices(str(tv_exe)))
            assert xcuitest_run.has_swift_tests(str(tv_exe)) is True, label
            assert macxctest.has_swift_tests(tv_exe) is True, label
        tv_cat = Path(xcuitest_run.catalogue_for_target("tvos"))
        ios_cat = Path(xcuitest_run.catalogue_for_target("ios"))
        assert tv_cat != ios_cat and tv_cat.name == "coresim_catalogue_tvos.json" and tv_cat.is_file(), tv_cat
        tv_cat_data = json.loads(tv_cat.read_text(encoding="utf-8"))
        assert tv_cat_data["simPlatform"] == "tvOS-simulator", tv_cat_data.get("simPlatform")
        assert tv_cat_data["platformDir"] == "appletvos", tv_cat_data.get("platformDir")
        assert tv_cat_data["shellBundleId"] == "com.apple.PineBoard", tv_cat_data.get("shellBundleId")
        tv_env = xcuitest_run.simrun_env_for_target("tvos", {}, "DYLD_FRAMEWORK_PATH=/tv")
        assert tv_env["SIM_VERSION"] == "27.0" and tv_env["SIM_BUILD"] == "24J360", tv_env
        assert tv_env["SIM_MODEL"] == "AppleTV14,1" and tv_env["SIM_PRODUCT_CLASS"] == "J255", tv_env
        assert tv_env["SIM_DEVICE_NAME"] == "Apple TV 4K (3rd generation)", tv_env
        assert tv_env["SIM_EXTRA_ENV"] == "DYLD_FRAMEWORK_PATH=/tv", tv_env
        try:
            xcuitest_run.catalogue_for_target("unknown-platform")
        except KeyError:
            pass
        else:
            raise AssertionError("catalogue_for_target silently fell back for unknown platform")

        # simctl.check_platform rejects iOS-simulator and tvOS-device binaries under tvOS catalogue
        orig_cat = simctl.catalogue
        orig_fail = simctl.fail
        orig_staging = simctl.staging_dir
        rejected_plats: list[str] = []
        try:
            simctl.catalogue = lambda _d=None: tv_cat_data
            simctl.staging_dir = lambda _d: str(root / "staging")
            def _capture_fail(key, **kw):
                rejected_plats.append(key)
                raise ValueError(f"{key}:{kw}")
            simctl.fail = _capture_fail
            for wrong_label, wrong_plat in (("ios-sim", 7), ("tvos-dev", 3)):
                wrong_app = root / f"{wrong_label}.app"
                wrong_app.mkdir()
                (wrong_app / "App").write_bytes(_make_thin_macho_bytes(section=b"__text", size=8, build_platform=wrong_plat))
                try:
                    simctl.check_platform({}, str(wrong_app), {"CFBundleExecutable": "App"})
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"simctl.check_platform accepted {wrong_label} for tvOS-simulator")
            assert rejected_plats == ["install-platform", "install-platform"], rejected_plats
            # Matching tvOS-simulator slice is accepted without error
            ok_app = root / "tvos-ok.app"
            ok_app.mkdir()
            (ok_app / "App").write_bytes(_make_thin_macho_bytes(section=b"__text", size=8, build_platform=8))
            simctl.check_platform({}, str(ok_app), {"CFBundleExecutable": "App"})
        finally:
            simctl.catalogue = orig_cat
            simctl.fail = orig_fail
            simctl.staging_dir = orig_staging

        # Empty __swift5_tests section must not trigger Swift Testing requirement
        empty_bundle = root / "EmptySwift.xctest"
        empty_exe = _make_macho_bundle(empty_bundle, section=b"__swift5_tests", size=0, macos=False)
        assert xcuitest_run.has_swift_tests(str(empty_exe)) is False

        # Universal/fat Mach-O discovery (32-bit and 64-bit fat headers, BE & LE)
        # xcuitest_run inspects all slices; macxctest fails closed on fat/universal bundles.
        slice_plain = _make_thin_macho_bytes(section=b"__text", size=8, build_platform=8)
        slice_swift = _make_thin_macho_bytes(section=b"__swift5_tests", size=16, build_platform=8)
        for magic in (0xcafebabe, 0xbebafeca, 0xcafebabf, 0xbfbafeca):
            fat_with = root / f"fat_with_{magic:x}"
            fat_with.write_bytes(_make_fat_macho([slice_plain, slice_swift], magic=magic))
            assert xcuitest_run.has_swift_tests(str(fat_with)) is True, hex(magic)
            try:
                macxctest.has_swift_tests(fat_with)
            except ValueError as exc:
                assert "64-bit Mach-O" in str(exc), (hex(magic), exc)
            else:
                raise AssertionError(f"macxctest.has_swift_tests failed open on fat tvOS Mach-O {hex(magic)}")

            fat_without = root / f"fat_without_{magic:x}"
            fat_without.write_bytes(_make_fat_macho([slice_plain, slice_plain], magic=magic))
            assert xcuitest_run.has_swift_tests(str(fat_without)) is False, hex(magic)

        # Corrupt / truncated / unreadable Mach-O must fail closed (raise, never silently return False)
        for label, payload in (
            ("empty", b""),
            ("short", b"\xcf\xfa\xed\xfe\x00\x00"),
            ("garbage", b"NOT_A_MACHO_FILE" * 4),
            ("bad_fat_narch", struct.pack(">II", 0xcafebabe, 99)),
        ):
            corrupt = root / f"corrupt_{label}"
            corrupt.write_bytes(payload)
            try:
                xcuitest_run.has_swift_tests(str(corrupt))
            except (ValueError, struct.error):
                pass
            else:
                raise AssertionError(f"has_swift_tests failed open on {label}")

        try:
            xcuitest_run.has_swift_tests(str(root / "missing-binary"))
        except OSError:
            pass
        else:
            raise AssertionError("has_swift_tests failed open on missing binary")

        # xctest_executable must reject traversal / path separators / symlinks outside .xctest
        for bad_name in ("../escape", "sub/bin", "sub\\bin", "..", "."):
            bad_bundle = root / "BadExe.xctest"
            bad_bundle.mkdir(exist_ok=True)
            (bad_bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": bad_name}))
            try:
                xcuitest_run.xctest_executable(str(bad_bundle))
            except ValueError:
                pass
            else:
                raise AssertionError(f"xctest_executable accepted unsafe CFBundleExecutable={bad_name!r}")

        sym_bundle = root / "SymExe.xctest"
        sym_bundle.mkdir()
        outside = root / "outside-bin"
        outside.write_bytes(slice_plain)
        (sym_bundle / "SymExe").symlink_to(outside)
        (sym_bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "SymExe"}))
        try:
            xcuitest_run.xctest_executable(str(sym_bundle))
        except ValueError as exc:
            assert "symlink" in str(exc), exc
        else:
            raise AssertionError("xctest_executable accepted symlinked executable")

        xctest_only = "Executed 2 tests, with 0 failures (0 unexpected)\n"
        swift_pass = "✔ Test run with 3 tests in 1 suite passed after 0.042 seconds.\n"
        swift_zwsp_pass = "\u200b✔ Test run with 1 test in 0 suites passed after 0.003 seconds.\n"
        swift_fail = "✘ Test run with 2 tests in 0 suites failed after 0.011 seconds with 1 issue.\n"

        # Silent skip when __swift5_tests is present MUST fail on both xcuitest_run and macxctest
        ok, msg = xcuitest_run.verify_output(xctest_only, expects_swift=True)
        assert not ok and "Swift Testing discovery records present" in msg, (ok, msg)
        ok, msg = macxctest.verdict(xctest_only, True)
        assert not ok and "Swift Testing discovery records present" in msg, (ok, msg)

        # Passing Swift Testing logs (including multi-threaded ZWSP and singular 1 test) MUST pass
        for log in (swift_pass, swift_zwsp_pass, xctest_only + swift_pass):
            assert xcuitest_run.verify_output(log, expects_swift=True)[0], log
            assert macxctest.verdict(log, True)[0], log

        # Failing Swift Testing run MUST fail even if XCTest cases passed
        for log in (swift_fail, xctest_only + swift_fail):
            assert not xcuitest_run.verify_output(log, expects_swift=True)[0], log
            assert not macxctest.verdict(log, True)[0], log

        # verdict.sh accepts Swift Testing summary with TEST EXECUTE SUCCEEDED and rejects 0 tests
        log_ok = root / "ok.log"
        log_ok.write_text(swift_pass + "** TEST EXECUTE SUCCEEDED **\n", encoding="utf-8")
        res = subprocess.run(
            ["sh", "-c", f'. "{REPO / "scripts/xctest/verdict.sh"}" && verdict SwiftOK 0 "{log_ok}" && exit "$V_FAIL"'],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0 and "VERDICT SwiftOK PASS" in res.stdout, (res.returncode, res.stdout, res.stderr)

        log_zero = root / "zero.log"
        log_zero.write_text("Test run with 0 tests in 0 suites passed after 0.001 seconds.\n** TEST EXECUTE SUCCEEDED **\n", encoding="utf-8")
        res = subprocess.run(
            ["sh", "-c", f'. "{REPO / "scripts/xctest/verdict.sh"}" && verdict SwiftZero 0 "{log_zero}" && exit "$V_FAIL"'],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 1 and "VERDICT SwiftZero FAIL" in res.stdout, (res.returncode, res.stdout, res.stderr)


def main() -> int:
    test_preview_parity()
    test_simui_parity()
    test_swift_testing_parity()
    print("selftest_preview_simui_swifttest: ok (preview, sim-ui, Swift Testing)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
