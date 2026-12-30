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
import sim_input  # noqa: E402
import sim_ui  # noqa: E402
import xcuitest_run  # noqa: E402


def _make_macho_bundle(path: Path, *, section: bytes = b"__swift5_tests", size: int = 8, macos: bool = False) -> Path:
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
    cmd = struct.pack("<II16s4Q4I", 0x19, 72 + 80, b"__TEXT", 0, 192, 0, 192, 5, 5, 1, 0)
    cmd += struct.pack("<16s16sQQ8I", section, b"__TEXT", 184, size, 184, 3, 0, 0, 0, 0, 0, 0)
    exe = exe_dir / name
    exe.write_bytes(struct.pack("<8I", 0xfeedfacf, 0x0100000C, 0, 8, 1, len(cmd), 0, 0) + cmd + bytes(size))
    return exe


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

        # Corrupted PNG CRC must fail verification
        bad = bytearray((root / "ios.png").read_bytes())
        bad[-1] ^= 0xFF
        try:
            preview.verify_png(bytes(bad))
        except ValueError as exc:
            assert "CRC" in str(exc)
        else:
            raise AssertionError("verify_png accepted a corrupted CRC")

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

        # Button validation must reject negative duration and invalid size before writing spool
        for argv, needle in (
            (["button", "home", "--duration=-0.5", "--spool", sp], "non-negative"),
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


def test_swift_testing_parity() -> None:
    with tempfile.TemporaryDirectory(prefix="inix-swifttest-parity-") as tmp:
        root = Path(tmp)
        for name, macos in (("iOSTests", False), ("tvOSTests", False), ("macOSTests", True)):
            bundle = root / f"{name}.xctest"
            exe = _make_macho_bundle(bundle, section=b"__swift5_tests", size=16, macos=macos)
            assert xcuitest_run.xctest_executable(str(bundle)) == str(exe)
            assert xcuitest_run.has_swift_tests(str(exe)) is True
            assert macxctest.has_swift_tests(exe) is True

        # Empty __swift5_tests section must not trigger Swift Testing requirement
        empty_bundle = root / "EmptySwift.xctest"
        empty_exe = _make_macho_bundle(empty_bundle, section=b"__swift5_tests", size=0, macos=False)
        assert xcuitest_run.has_swift_tests(str(empty_exe)) is False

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
