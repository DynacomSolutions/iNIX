#!/usr/bin/env python3
"""Offline checks for the comparison report. Test data never enters a real run."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import benchmark  # noqa: E402
import compare  # noqa: E402

REVISION = "a" * 40


def example(host, factor):
    system, arch, engine = benchmark.HOSTS[host]
    times = []
    for multiplier in (3, 1, 2):
        sample = {key: multiplier * factor for key in benchmark.STAGES}
        sample.update(build=5 * multiplier * factor, total=6 * multiplier * factor)
        times.append(sample)
    return dict(schema=1, host=host, os=system, architecture=arch, engine=engine,
                workload_sha256=benchmark.workload_hash(), commit=REVISION, warmups=1,
                tools={"clang": "test", "swift": "test"}, os_release="test",
                samples_seconds=times, resource_sha256=["b" * 64] * len(times),
                stdout_hex=benchmark.EXPECTED.hex(), signature_verified=True,
                colour="AccentColor #3366ccff")


class Reports(unittest.TestCase):
    def setUp(self):
        self.rows = [example("linux-x86_64", 4), example("xcode", 2), example("linux-arm64", 1)]

    def test_files_and_ratio_direction(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            paths = []
            for row in self.rows:
                path = out / (row["host"] + ".json")
                path.write_text(json.dumps(row))
                paths.append(path)
            subprocess.run([sys.executable, "-I", HERE / "compare.py", "--commit", REVISION,
                            "--output", out, *paths], check=True, stdout=subprocess.PIPE)
            result = json.loads((out / "benchmark-results.json").read_text())
            summary = (out / "benchmark-summary.md").read_text()
        self.assertEqual(result["measured_samples"], 3)
        self.assertEqual(result["stages"]["build"]["median_seconds"]["xcode"], 20)
        self.assertEqual(result["stages"]["total"]["median_seconds"]["xcode"], 24)
        self.assertEqual(result["stages"]["execute"]["ratio_vs_xcode"],
                         {"xcode": 1, "linux-x86_64": 2, "linux-arm64": 0.5})
        self.assertEqual(result["stages"]["total"]["arm64_speedup_vs_x86_64"], 4)
        self.assertIn("24.0000 s (1.00×) | 48.0000 s (2.00×) | 12.0000 s (0.50×) | 4.00×", summary)

    def test_mismatched_evidence(self):
        for key, bad in (("commit", "c" * 40), ("architecture", "x86_64"),
                         ("engine", "dxrun under QEMU"), ("workload_sha256", "d" * 64),
                         ("stdout_hex", ""), ("signature_verified", False), ("colour", "red"),
                         ("resource_sha256", ["x"] * 3), ("samples_seconds", [])):
            with self.subTest(field=key), self.assertRaises(ValueError):
                compare.compare([*self.rows[:2], {**self.rows[2], key: bad}], REVISION)
        for rows in (self.rows[:2], [*self.rows[:2], self.rows[1]]):
            with self.assertRaises(ValueError):
                compare.compare(rows, REVISION)

    def test_invalid_timings(self):
        for key, bad in (("swift", 0), ("link", -1), ("clang", True), ("sign", float("nan")),
                         ("execute", float("inf")), ("total", 1), ("build", 1), ("extra", 1)):
            rows = copy.deepcopy(self.rows)
            rows[0]["samples_seconds"][0][key] = bad
            with self.subTest(key=key, value=bad), self.assertRaises(ValueError):
                compare.compare(rows, REVISION)

    def test_wrong_host_and_empty_run_fail_before_preparation(self):
        with patch.object(benchmark, "host_id", return_value="linux-x86_64"), \
                patch.object(benchmark, "prepare") as prepare:
            for host, count in (("xcode", 1), ("linux-arm64", 1), ("linux-x86_64", 0)):
                with self.assertRaises(ValueError):
                    benchmark.benchmark(host, count)
            prepare.assert_not_called()

    def test_swift_and_link_commands_by_host(self):
        import struct

        macho_header = struct.pack("<II", 0xFEEDFACF, 0x0100000C)
        for host in ("xcode", "linux-arm64"):
            calls = []

            def fake_command(argv, cwd=None, env=None):
                calls.append(list(argv))
                if argv[:3] == ["xcrun", "--sdk", "macosx"]:
                    if argv[3] == "--show-sdk-path":
                        return b"/SDKs/MacOSX.sdk\n"
                    return f"/xcode/{argv[4]}\n".encode()
                if argv == ["xcodebuild", "-version"]:
                    return b"Xcode 26.6\n"
                if len(argv) == 2 and argv[1] == "--version":
                    return b"tool 1.0\n"
                if argv[0] == "./render" or (argv[0] == "sh" and argv[-1] == "/render"):
                    return benchmark.EXPECTED
                return b""

            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                work = root / "work"
                work.mkdir()
                (work / "render").write_bytes(macho_header)
                with patch.object(benchmark, "command", side_effect=fake_command), \
                        patch.object(benchmark, "tool", side_effect=lambda name: f"/bin/{name}"), \
                        patch.object(benchmark, "make_static"), \
                        patch.object(benchmark, "check_resource", return_value="b" * 64):
                    _, trial = benchmark.prepare(host, root)
                    trial(work)

            swift_call = next(c for c in calls if "palette.o" in c)
            link_call = next(c for c in calls if "render" in c and c[0] not in ("./render", "sh"))
            if host == "xcode":
                target = f"arm64-apple-macos{benchmark.DEPLOYMENT}"
                self.assertNotIn("Embedded", swift_call)
                self.assertNotIn("-enable-experimental-feature", swift_call)
                self.assertEqual(swift_call[swift_call.index("-target") + 1], target)
                self.assertIn("-L", link_call)
                self.assertEqual(link_call[link_call.index("-L") + 1], "/SDKs/MacOSX.sdk/usr/lib/swift")
                self.assertIn("-lswiftCore", link_call)
            else:
                self.assertIn("-enable-experimental-feature", swift_call)
                self.assertIn("Embedded", swift_call)
                self.assertEqual(swift_call[swift_call.index("-target") + 1], "arm64-apple-none-macho")
                self.assertNotIn("-lswiftCore", link_call)


if __name__ == "__main__":
    unittest.main()
