#!/usr/bin/env python3
"""7.INIX-563f: the render agent's display lists and pictures from an actool run under dxrun (scripts/darwinuser/icon563.sh).
  rbtree563.py tree STDERR             the RB_PRINT_TREE blocks of the run's stderr, placeholder ids folded to N (they count up per run)
  rbtree563.py compare [--require-equal] OURS.car MAC.car   the flattened 1024 px pictures (idiom 1, default gamut and memory class) per appearance: EQ or DIFF, with exact / within one / rms / max
  rbtree563.py verify RUN_DIR MAC.car --specular {on,off} --max-error LEVELS   require live Metal pass traces and Mac pixel parity
  rbtree563.py selftest                the committed trees and comparisons in docs/research/artifacts/inix-563 (the specular pass is the two glassHighlight draws)"""
import argparse, os, re, struct, sys
from pathlib import Path
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
if os.environ.get("INIX_PYDEPS"):
    sys.path.append(os.environ["INIX_PYDEPS"])
from car import CarError

ART = Path(HERE).parents[1] / "docs" / "research" / "artifacts" / "inix-563"
APPEARANCES = {0: "light", 1: "dark", 10: "tinted"}
SIDE = 1024

def tree(text):
    out, on = [], False
    for l in text.splitlines():
        if l.startswith(("(render-", "(renderer")): on = True
        elif not l.startswith(" "): on = False
        if on: out.append(re.sub(r"placeholder\(\d+,", "placeholder(N,", l))
    return "\n".join(out) + "\n"

def pictures(path):
    import numpy as np, selftest_icon503 as T
    out = {}
    for key, name, c in T.renditions(Path(path).read_bytes()):
        k = dict(key)
        appearance = APPEARANCES.get(k.get("appearance", 0))
        if (not name.startswith(T.FLAT) or k.get("idiom") != 1 or appearance is None
                or k.get("display_gamut") or k.get("memory_class")):
            continue
        if struct.unpack_from("<II", c, 12) != (SIDE, SIDE):
            continue
        if appearance in out:
            raise ValueError(f"{path}: multiple 1024 px {appearance} pictures")
        pixels = T.flat_pixels(c)[1]
        out[appearance] = np.frombuffer(pixels, np.uint8).reshape(-1, 4)
    return out

def compare_pictures(ours, mac, max_error=0):
    import numpy as np

    lines = []
    passed = True
    for appearance in sorted(APPEARANCES.values()):
        actual = ours.get(appearance)
        expected = mac.get(appearance)
        if any(p is None or p.shape != (SIDE * SIDE, 4) for p in (actual, expected)):
            lines.append(f"{appearance:7} REFUSED missing or other size")
            passed = False
            continue
        delta = np.abs(actual.astype(np.int16) - expected).max(axis=1)
        maximum = int(delta.max())
        passed &= maximum <= max_error
        status = "EQ" if maximum == 0 else "DIFF"
        rms = np.sqrt(np.mean(delta.astype(float) ** 2))
        lines.append(
            f"{appearance:7} {status} exact {np.mean(delta == 0):.4f} "
            f"within1 {np.mean(delta <= 1):.4f} rms {rms:.3f} max {maximum}"
        )
    return passed, lines

def compare(ours, mac, max_error=0):
    return compare_pictures(pictures(ours), pictures(mac), max_error)

def highlights(t):
    return re.findall(r'\(draw \(alpha ([0-9.]+)\) \(blend plus_lighter\)\s+\(CTM [^)]*\) \(rect "[^"]*"\)\s+\(shader "glassHighlight\(([^"]*)\)"', t)

MASK = '(shader "simplifiedShapeAwareGradientMask('
HIGHLIGHT = '(shader "glassHighlight('
GLOW = re.compile(
    r'\(draw \(alpha 0\.0299988\) \(blend plus_lighter\)\s+'
    r'\(CTM [^)]*\) \(rect "[^"]*"\)\s+\(shader "glow\('
)
DITHER = re.compile(
    r'\(draw\s+(?:\(alpha (?P<alpha>[^)]*)\)\s+)?(?:\(blend (?P<blend>[^)]*)\)\s+)?\(CTM [^)]*\)\s+'
    r'\(rect "0 0 1024 1024"\)\s+\(image "placeholder\(N, 1024, 1024, 1\)"\)\s+'
    r'\(image-transform "scale\(1024\)"\) \(tint-color "rgb\(0, 0, 0\)"\)'
)
DISTANCE_PASS = "(distance (format "
DISTANCE = DISTANCE_PASS + "1) (edges 3)"
GPU_SUMMARY = re.compile(
    r"softmtl: gpu: summary: [0-9]+ runs on mtlhost \([0-9]+ dispatches, ([0-9]+) draws\), "
    r"([0-9]+) runs failed, ([0-9]+) dispatches or draws skipped \(pipeline not on the host\), "
    r"([0-9]+) not carried"
)
# The live fixture and square probes use 72 draw batches. The renderer can
# exit without emitting its summary, so check the measured host totals too.
EXPECTED_DRAWS = {True: (146, 149), False: (143,)}


def live_passes(stderr, gpu, specular):
    """Check the Xcode 27 traces for a probe with one glass layer."""
    if not re.search(r"^mtlhost: .* on .*\(llvmpipe \(", gpu, re.M):
        raise ValueError("expected a Lavapipe host")
    batches = re.findall(r"^mtlhost: completed ([1-9][0-9]*) draws$", gpu, re.M)
    draws = sum(map(int, batches))
    if draws not in EXPECTED_DRAWS[specular] or len(batches) != 72:
        raise ValueError(f"incomplete GPU draw trace: {draws} draws across {len(batches)} batches")
    if re.search(r"^softmtl: (?:not executed|ignored)", stderr, re.M):
        raise ValueError("expected completed GPU draws with no skipped work")
    diagnostic = re.search(r"^softmtl: gpu: (?!summary:|bridge to mtlhost on ).*$", stderr, re.M)
    if diagnostic:
        raise ValueError(f"Metal GPU diagnostic: {diagnostic.group()}")
    summaries = re.findall(r"^softmtl: gpu: summary:.*$", stderr, re.M)
    if summaries:
        reported_draws = 0
        for line in summaries:
            summary = GPU_SUMMARY.fullmatch(line)
            if not summary:
                raise ValueError("invalid Metal summary")
            completed, failed, skipped, uncarried = map(int, summary.groups())
            if failed or skipped or uncarried:
                raise ValueError("Metal summary reports failed, skipped or uncarried work")
            reported_draws += completed
        if reported_draws != draws:
            raise ValueError(f"Metal summary reports {reported_draws} draws but the host completed {draws}")

    blocks = re.split(r"(?m)^(?=\(render(?:er|[-]))", tree(stderr))
    if any(block.startswith("(render-cg") for block in blocks):
        raise ValueError("found a CoreGraphics render")
    distance_renders = [block for block in blocks if DISTANCE_PASS in block]
    if len(distance_renders) != len(APPEARANCES) or any(
        not block.startswith("(renderer\n  (root-texture (size 1026 1026)")
        or block.count(DISTANCE) != 1
        or block.count(DISTANCE_PASS) != 1
        for block in distance_renders
    ):
        raise ValueError("expected one distance field in each of three 1026 px Metal renders")

    masked = [block for block in blocks if MASK in block]
    if len(masked) != len(APPEARANCES):
        raise ValueError("expected three appearance renders with an edge mask")
    if any(DITHER.search(block) for block in blocks if MASK not in block):
        raise ValueError("unexpected dither outside an appearance render")
    expected = ["0.300049", "0.0800171"] if specular else []
    if sum(block.count(HIGHLIGHT) for block in blocks) != len(masked) * len(expected):
        raise ValueError("unexpected plus_lighter glassHighlight draws")
    for block in masked:
        if not block.startswith("(renderer\n  (root-texture (size 1024 1024)"):
            raise ValueError("expected a 1024 px Metal render with an edge mask")
        masks = block.count(MASK)
        glow = list(GLOW.finditer(block))
        dither = list(DITHER.finditer(block))
        if masks != 1 or len(glow) != 1 or block.count('(shader "glow(') != 1:
            raise ValueError("expected one edge mask and one plus_lighter glow")
        if (len(dither) != 1 or dither[0].group("alpha", "blend") != ("0.0499878", "plus_darker")
                or not dither[0].start() < block.index(MASK) < glow[0].start()):
            raise ValueError("expected the dither, edge mask and glow in order")
        if (block.count(HIGHLIGHT) != len(expected)
                or [alpha for alpha, _ in highlights(block)] != expected):
            raise ValueError("unexpected plus_lighter glassHighlight draws")
    return draws, len(batches)


def selftest_compare_cli(trace, gpu):
    import subprocess
    import tempfile
    from unittest.mock import patch
    from selftest_icon503 import FLAT
    from watchcar import Cat, IDIOM_PHONE, csi, write_car

    def rendition(width, height, first_pixel):
        pixels = first_pixel + b"\0\0\0\xff" * (width * height - 1)
        raw_mlec = b"MLEC" + struct.pack("<III", 2, 0, len(pixels)) + pixels
        return csi(12, FLAT + "test.png", 0, width, height, 100, b"BGRA", b"", raw_mlec)

    def save(path, renditions):
        cat = Cat(ios=True)
        cat.appearances = cat.dim2 = True
        for appearance, picture in renditions.items():
            cat.add((appearance, 0, 1, IDIOM_PHONE, 0, 1, 1, 85, 220), picture)
        path.write_bytes(write_car(cat, "26.0", "iphoneos"))

    black = rendition(SIDE, SIDE, b"\0\0\0\xff")
    changed = rendition(SIDE, SIDE, b"\0\0\xff\xff")
    # Keep the pixel count equal so only the CAR dimension filter can reject it.
    wrong_size = rendition(SIDE // 2, SIDE * 2, b"\0\0\0\xff")

    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as folder:
        reference = Path(folder) / "reference.car"
        candidate = Path(folder) / "candidate.car"
        save(reference, dict.fromkeys(APPEARANCES, black))
        with patch("selftest_icon503.renditions", return_value=[
            ((("idiom", 1),), FLAT, black),
            ((("idiom", 1), ("memory_class", 1)), FLAT, changed),
        ]):
            assert pictures(reference)["light"][0].tolist() == [0, 0, 0, 255]
        cases = (
            ("matching", {0: black, 1: black, 10: black}, "EQ"),
            ("differing", {0: black, 1: black, 10: changed}, "DIFF"),
            ("missing", {0: black, 1: black}, "REFUSED"),
            ("wrong-size", {0: black, 1: black, 10: wrong_size}, "REFUSED"),
        )
        command = [sys.executable, "-IB", os.path.abspath(__file__), "compare"]
        for name, renditions, status in cases:
            save(candidate, renditions)
            for flags, exit_status in (([], 0), (["--require-equal"], int(status != "EQ"))):
                result = subprocess.run(
                    [*command, *flags, str(candidate), str(reference)], capture_output=True, text=True,
                )
                assert result.returncode == exit_status, (name, flags, result)
                labels = [line.split()[:2] for line in result.stdout.splitlines()]
                assert labels == [["dark", "EQ"], ["light", "EQ"], ["tinted", status]], (name, result.stdout)

        run = Path(folder)
        (run / "stderr.txt").write_text(trace)
        (run / "mtlhost.log").write_text(gpu)
        assets = run / "Assets.car"
        verification = [
            *command[:-1], "verify", folder, str(reference), "--specular", "off", "--max-error", "0",
        ]
        assets.write_bytes(reference.read_bytes())
        result = subprocess.run(verification, capture_output=True, text=True)
        assert result.returncode == 0 and "\nPASS " in result.stdout, result
        gpu_log = run / "mtlhost.log"
        gpu_log.write_text(gpu.splitlines()[0] + "\nmtlhost: completed 1 draws\n")
        result = subprocess.run(verification, capture_output=True, text=True)
        assert result.returncode == 1 and "\nPASS " not in result.stdout, result
        assert "incomplete GPU draw trace" in result.stderr, result
        gpu_log.write_text(gpu)
        valid = reference.read_bytes()
        index_offset, = struct.unpack_from(">I", valid, 16)
        count, = struct.unpack_from(">I", valid, index_offset)
        bad_block = bytearray(valid)
        struct.pack_into(">II", bad_block, index_offset + 4 + 8 * (count - 1), len(valid), 1)
        for malformed, message in (
            (valid[:7], "not a BOMStore"),
            (valid[:12], "truncated BOM header"),
            (valid[:-1], "truncated BOM block index"),
            (bad_block, "outside file"),
        ):
            assets.write_bytes(malformed)
            candidate.write_bytes(malformed)
            for args in (verification, [*command, "--require-equal", str(candidate), str(reference)]):
                result = subprocess.run(args, capture_output=True, text=True)
                assert result.returncode == 1 and "\nPASS " not in result.stdout, result
                assert result.stderr.startswith("rbtree563: ") and message in result.stderr, result
                assert len(result.stderr.splitlines()) == 1, result

def selftest():
    import numpy as np
    from unittest import TestCase

    probes = ("sq-base", "sq-speculoff", "sq-red", "two-layers")
    trees = {name: (ART / f"tree-{name}.txt").read_text() for name in probes}
    assert tree("x\n(render-cg [0 0; 1 1]\n  (image \"placeholder(7, 1, 1, 1)\")\nlshost: y\n") == "(render-cg [0 0; 1 1]\n  (image \"placeholder(N, 1, 1, 1)\")\n"
    for name, capture in trees.items():
        blocks = re.split(r"(?m)^(?=\(render-)", capture)
        masked = [block for block in blocks if '(shader "simplifiedShapeAwareGradientMask(' in block]
        assert len(masked) == 3, name
        for block in masked:
            assert block.count('(shader "glow(') == 1, name
            assert block.index('(shader "simplifiedShapeAwareGradientMask(') < block.index('(shader "glow('), name
            draws = highlights(block)
            expected = [] if name == "sq-speculoff" else ["0.300049", "0.0800171"]
            assert [alpha for alpha, _ in draws] == expected, (name, draws)
            assert block.count('(shader "glassHighlight(') == len(expected), name
        assert capture.count("(distance (format 1) (edges 3)") >= len(masked), name

    assert highlights(trees["sq-red"]) == highlights(trees["sq-base"])
    edge_shaders = r'\(shader "((?:simplifiedShapeAwareGradientMask|glow)\([^"]*)"'
    assert re.findall(edge_shaders, trees["sq-base"]) == re.findall(edge_shaders, trees["sq-speculoff"])
    host = "mtlhost: /gpu on iNIX Metal on Vulkan (llvmpipe (LLVM))\n"
    for name in ("sq-base", "sq-speculoff"):
        trace = re.sub(r"(?m)^\(render-cg \[0 0; (\d+ \d+)\]",
                       r"(renderer\n  (root-texture (size \1)", trees[name])
        specular = name == "sq-base"
        draws = 149 if specular else 143
        gpu = host + "mtlhost: completed 2 draws\n" * 71 + f"mtlhost: completed {draws - 142} draws\n"
        summary = (
            f"softmtl: gpu: summary: 72 runs on mtlhost (0 dispatches, {draws} draws), "
            "0 runs failed, 0 dispatches or draws skipped (pipeline not on the host), 0 not carried\n"
        )
        connected = "softmtl: gpu: bridge to mtlhost on iNIX Metal on Vulkan (llvmpipe (LLVM))\n"
        assert live_passes(trace, gpu, specular) == (draws, 72)
        assert live_passes(connected + trace + summary, gpu, specular) == (draws, 72)
        for metal_summary in ("", summary):
            with TestCase().assertRaisesRegex(ValueError, "incomplete texture writeback"):
                live_passes(trace + "softmtl: gpu: incomplete texture writeback\n" + metal_summary, gpu, specular)
        concentrated_distance = trace.replace(DISTANCE, "", 3).replace(
            "(root-texture (size 1026 1026)", "(root-texture (size 1026 1026)\n  " + DISTANCE * 3, 1,
        )
        dither = DITHER.search(trace).group()
        duplicate_dither = trace.replace(dither, dither + "\n  " + dither.replace("0.0499878", "0.05"), 1)
        invalid_cases = [
            (trees[name], gpu, specular),
            (trace.replace(DISTANCE, "", 1), gpu, specular),
            (concentrated_distance, gpu, specular),
            (trace.replace(MASK, "", 1), gpu, specular),
            (trace.replace('(shader "glow(', "", 1), gpu, specular),
            (trace.replace("(blend plus_darker)", "(blend normal)", 1), gpu, specular),
            (duplicate_dither, gpu, specular),
            (trace, host, specular),
            (trace, host + "mtlhost: completed 1 draws\n", specular),
            (trace, gpu.replace("completed 2 draws", "completed 1 draws", 1), specular),
            (trace + "softmtl: gpu: not executed: draw\n", gpu, specular),
            (trace + summary.replace(f"{draws} draws", f"{draws - 1} draws"), gpu, specular),
        ]
        for counter in ("runs failed", "dispatches or draws skipped", "not carried"):
            invalid_cases.append((trace + summary.replace(f"0 {counter}", f"1 {counter}"), gpu, specular))
        if specular:
            invalid_cases.append((trace.replace(HIGHLIGHT, "", 1), gpu, specular))
        else:
            invalid_cases.append((trace + '(renderer\n  (draw (shader "glassHighlight(test)"))\n', gpu, specular))
            selftest_compare_cli(trace, gpu)
        for invalid, log, mode in invalid_cases:
            with TestCase().assertRaises(ValueError):
                live_passes(invalid, log, mode)
    cg = (ART / "cg-vs-mac27.txt").read_text()
    assert " EQ " not in cg and cg.count("DIFF") == 9

    flat = np.zeros((SIDE * SIDE, 4), dtype=np.uint8)
    complete = dict.fromkeys(APPEARANCES.values(), flat)
    equal, lines = compare_pictures(complete, complete)
    assert equal and len(lines) == 3 and all(" EQ " in line for line in lines), lines
    changed = flat.copy()
    changed[0, 0] = 255
    equal, lines = compare_pictures(complete, dict(complete, light=changed))
    assert not equal and lines[1].startswith("light   DIFF") and lines[1].endswith("max 255"), lines
    changed[0, 0] = 8
    assert compare_pictures(complete, dict(complete, light=changed), 8)[0]
    assert not compare_pictures(complete, dict(complete, light=changed), 7)[0]
    for incomplete in ({}, dict(dark=flat, light=flat), dict(complete, tinted=flat[:1])):
        equal, lines = compare_pictures(incomplete, incomplete, 8)
        assert not equal and lines[-1].startswith("tinted  REFUSED"), lines
    print("rbtree563 selftest: ok")

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tree").add_argument("stderr", type=Path)
    comparison = commands.add_parser("compare")
    comparison.add_argument("--require-equal", action="store_true", help="exit 1 unless all three pictures match")
    comparison.add_argument("ours")
    comparison.add_argument("mac")
    verification = commands.add_parser("verify")
    verification.add_argument("run", type=Path)
    verification.add_argument("mac", type=Path)
    verification.add_argument("--specular", choices=("on", "off"), required=True)
    verification.add_argument("--max-error", type=int, choices=range(9), required=True,
                              metavar="0..8", help="maximum absolute 8-bit channel error")
    commands.add_parser("selftest")
    args = parser.parse_args()
    if args.command == "tree":
        sys.stdout.write(tree(args.stderr.read_text(errors="replace")))
    elif args.command == "compare":
        try:
            equal, lines = compare(args.ours, args.mac)
        except (CarError, OSError, struct.error, ValueError) as error:
            print(f"rbtree563: {error}", file=sys.stderr)
            return 1
        print("\n".join(lines))
        return int(args.require_equal and not equal)
    elif args.command == "verify":
        try:
            stderr = (args.run / "stderr.txt").read_text(errors="replace")
            gpu = (args.run / "mtlhost.log").read_text(errors="replace")
            draws, batches = live_passes(stderr, gpu, args.specular == "on")
            print(f"Lavapipe completed {draws} draws across {batches} batches")
            print(f"Three appearances: distance, edge mask, glow, dither and specular {args.specular}")
            passed, lines = compare(args.run / "Assets.car", args.mac, args.max_error)
        except (CarError, OSError, struct.error, ValueError) as error:
            print(f"rbtree563: {error}", file=sys.stderr)
            return 1
        print("\n".join(lines))
        print(f"{'PASS' if passed else 'FAIL'} maximum allowed channel error {args.max_error}")
        return int(not passed)
    else:
        selftest()
    return 0

if __name__ == "__main__":
    sys.exit(main())
