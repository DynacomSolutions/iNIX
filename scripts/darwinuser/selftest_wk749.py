#!/usr/bin/env python3
"""10.468 (was 10.INIX-951): offline self-test of wk749_linux.sh snapshot gating and wk749_snap.py oracle comparison.

Exercises wk749_linux.sh end to end with stub clang, machbroker, and darwin-run binaries (no dxrun or Mac needed):
  1. WK749_SNAP=require with no Mac oracle PNG in WK749_ORACLE_DIR -> exits 0, logs oracle PENDING.
  2. Auto-discovery uses a leading-dash directory, ranks run IDs numerically, and skips matching directories.
  3. WK749_SNAP=require with auto-discovered mac-wkpage-*.png mismatch -> exits 1, writes diff.png with mismatch detail.
  4. Explicit WK749_ORACLE overrides WK749_ORACLE_DIR (including a leading-dash path).
  5. WK749_SNAP=require with explicit missing WK749_ORACLE -> exits 1 immediately without running wkpage.
  6. WK749_SNAP=require with WK749_ORACLE_REQUIRE=1 and empty WK749_ORACLE_DIR -> exits 1 immediately.
  7. WK749_SNAP=require with WK749_ORACLE=none skips oracle compare even when mac-wkpage-*.png exists.
  8. WK749_SNAP=require retries on cold GPU WKErrorDomain 1 and passes oracle compare on attempt 2.
  9. WK749_SNAP=require fails when wk: snap is missing or centre is not red.
 10. WK749_SNAP unset (optional mode) exits 0 even when no snapshot is captured.
 11. WK749_SNAP=require retries WebContent termination (rc=1) up to WK749_RETRIES and recovers on attempt 3.
 12. WK749_SNAP=require retries a timed-out cold boot (rc=124) and recovers on attempt 2.
 13. Non-retryable navigation failure (rc=2) fails immediately without retrying.
 14. Long wk: logs keep both the opening lines and the final wk: failure marker.
 15. WKErrorDomain 102 is not matched as WKErrorDomain 1 and does not retry.
 16. Post-reload wk: fail is never retried even when earlier output mentions WebContent termination.
 17. Invalid or out-of-range WK749_RETRIES falls back to the default of 2 retries.

On Linux, also check that both broker socket paths preserve inherited fds 8 and 9 and clean up after a failed command.
"""
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import imgcmp
import wk749_snap

SCRIPT = os.path.join(HERE, "wk749_linux.sh")


def make_png(path, w, h, fn):
    buf = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 4
            buf[i:i + 4] = bytes(fn(x, y))
    imgcmp.write_png(path, w, h, bytes(buf))
    return path


def write_exec(path, text):
    with open(path, "w") as fh:
        fh.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def make_stubs(base):
    stubs = os.path.join(base, "stubs")
    os.makedirs(stubs)

    clang = write_exec(
        os.path.join(stubs, "clang"),
        "#!/bin/sh\n"
        "out=\n"
        "while [ $# -gt 0 ]; do\n"
        "  if [ \"$1\" = -o ]; then out=$2; shift 2; continue; fi\n"
        "  shift\n"
        "done\n"
        "[ -n \"$out\" ] && printf '#!/bin/sh\\nexit 0\\n' > \"$out\" && chmod +x \"$out\"\n",
    )

    broker = write_exec(
        os.path.join(stubs, "machbroker"),
        "#!%s\n"
        "import os, signal, socket, sys, time\n"
        "sock_path = sys.argv[sys.argv.index('-socket') + 1]\n"
        "if os.path.exists(sock_path): os.unlink(sock_path)\n"
        "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
        "if sys.platform != 'linux':\n"
        "    os.chdir(os.path.dirname(sock_path) or '.')\n"
        "    sock_path = os.path.basename(sock_path)\n"
        "s.bind(sock_path)\n"
        "s.listen(5)\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
        "while True:\n"
        "    time.sleep(1)\n" % sys.executable,
    )

    runner = write_exec(
        os.path.join(stubs, "run.sh"),
        "#!/bin/sh\n"
        "set -eu\n"
        f"{shlex.quote(sys.executable)} -c 'import os, socket, sys; "
        "sys.platform == \"linux\" and socket.socket(socket.AF_UNIX).connect(os.environ[\"DXRUN_BROKER\"])'\n"
        "count_file=${STUB_COUNT_FILE:-}\n"
        "n=1\n"
        "if [ -n \"$count_file\" ]; then\n"
        "  if [ -f \"$count_file\" ]; then n=$(( $(cat \"$count_file\") + 1 )); fi\n"
        "  printf '%s' \"$n\" > \"$count_file\"\n"
        "fi\n"
        "snap_out=\n"
        "for a in \"$@\"; do snap_out=$a; done\n"
        "printf 'wk: created\\nwk: loading\\nwk: start\\nwk: response mime=text/html canShow=1 url=page.html\\nwk: commit\\nwk: finish\\nwk: js iNIX page 42 320\\n'\n"
        "mode=${STUB_MODE:-good}\n"
        "if [ \"$mode\" = retry_good ] && [ \"$n\" = 1 ]; then\n"
        "  printf 'wk: snap fail cold gpu (WKErrorDomain 1)\\n'\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$mode\" = webcontent_then_good ] && [ \"$n\" -le 2 ]; then\n"
        "  printf 'wk: webcontent terminated\\n'\n"
        "  exit 1\n"
        "fi\n"
        "if [ \"$mode\" = timeout_then_good ] && [ \"$n\" = 1 ]; then\n"
        "  exit 124\n"
        "fi\n"
        "if [ \"$mode\" = nav_fail ]; then\n"
        "  printf 'wk: failprov sandbox denied\\n'\n"
        "  exit 2\n"
        "fi\n"
        "if [ \"$mode\" = wk_error_102 ]; then\n"
        "  printf 'error (WKErrorDomain 102)\\n' >&2\n"
        "  exit 1\n"
        "fi\n"
        "if [ \"$mode\" = post_reload_fail ]; then\n"
        "  printf 'wk: webcontent terminated, reloading\\nwk: start\\nwk: fail navigation failed (WKErrorDomain 2)\\n'\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$mode\" = many_retries_timeout ]; then\n"
        "  i=0\n"
        "  while [ $i -lt 25 ]; do\n"
        "    printf 'wk: snap retry An unknown error occurred (WKErrorDomain 1)\\n'\n"
        "    i=$((i + 1))\n"
        "  done\n"
        "  printf 'wk: snap timeout\\n'\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$mode\" = no_snap ]; then\n"
        "  printf 'wk: snap timeout\\n'\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"$mode\" = bad_centre ]; then\n"
        "  printf 'wk: snap 320x240\\nwk: snap centre 255 255 255\\n'\n"
        "  cp \"$STUB_PNG\" \"$snap_out\"\n"
        "  exit 0\n"
        "fi\n"
        "printf 'wk: snap 320x240\\nwk: snap centre 255 0 0\\n'\n"
        "cp \"$STUB_PNG\" \"$snap_out\"\n"
        "exit 0\n",
    )
    return clang, broker, runner


def run_case(base, name, stubs, png_path, extra_env=None, mode="good"):
    clang, broker, runner = stubs
    case_dir = os.path.join(base, name)
    out_dir = os.path.join(case_dir, "out")
    os.makedirs(out_dir)
    count_file = os.path.join(case_dir, "runs.txt")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "INIX_CLANG": clang,
        "INIX_SDK_MACOSX": case_dir,
        "INIX_MACHBROKER": broker,
        "DXRUN": case_dir,
        "DXROOT": case_dir,
        "INIX_LSHOST_MACOS": case_dir,
        "INIX_DARWIN_RUN": runner,
        "STUB_PNG": png_path,
        "STUB_MODE": mode,
        "STUB_COUNT_FILE": count_file,
    }
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        ["bash", SCRIPT, out_dir],
        cwd=base,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    runs = int(open(count_file).read().strip()) if os.path.exists(count_file) else 0
    return proc.returncode, proc.stdout + proc.stderr, out_dir, runs


def test_broker_fds(base, broker):
    if sys.platform != "linux":
        return
    for tmpdir in ("short", os.path.join(base, "long-" + "path-" * 22)):
        run_dir = os.path.join(base, tmpdir)
        os.mkdir(run_dir)
        env = dict(os.environ, TMPDIR=tmpdir, MACHBROKER=broker, DXRUN_TMP="")
        env.pop("MACHBROKER_LOG", None)
        proc = subprocess.run(
            ["sh", "-c", """exec sh "$@" 8<<'FD8' 9<<'FD9'
fd eight
FD8
fd nine
FD9
""", "broker-fds", os.path.join(HERE, "broker.sh"), sys.executable, "-c", r"""
import os
import socket

with socket.socket(socket.AF_UNIX) as client:
    client.connect(os.environ["DXRUN_BROKER"])
with os.fdopen(8) as fd8, os.fdopen(9) as fd9:
    assert fd8.read() == "fd eight\n"
    assert fd9.read() == "fd nine\n"
raise SystemExit(23)
"""],
            cwd=base,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == 23, (tmpdir, proc.returncode, proc.stdout, proc.stderr)
        assert not os.listdir(run_dir), run_dir


def main():
    assert wk749_snap.self_test() == 0, "wk749_snap.self_test failed"

    base = os.path.abspath(tempfile.mkdtemp(prefix="wk749-selftest.", dir=os.environ.get("INIX_SELFTEST_DIR") or None))
    try:
        stubs = make_stubs(base)
        test_broker_fds(base, stubs[1])
        good_png = make_png(
            os.path.join(base, "good.png"),
            320,
            240,
            lambda x, y: (0, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (255, 0, 0, 255),
        )
        near_png = make_png(
            os.path.join(base, "near.png"),
            320,
            240,
            lambda x, y: (4, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (252, 2, 0, 255),
        )
        far_png = make_png(
            os.path.join(base, "far.png"),
            320,
            240,
            lambda x, y: (0, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (245, 10, 0, 255),
        )
        white_png = make_png(
            os.path.join(base, "white.png"),
            320,
            240,
            lambda x, y: (255, 255, 255, 255),
        )

        empty_oracle_dir = os.path.join(base, "oracle-empty")
        os.makedirs(empty_oracle_dir)

        pinned_oracle_dir = os.path.join(base, "-captures")
        os.makedirs(pinned_oracle_dir)
        shutil.copy2(far_png, os.path.join(pinned_oracle_dir, "mac-wkpage-999.png"))
        shutil.copy2(good_png, os.path.join(pinned_oracle_dir, "mac-wkpage-1000.png"))
        matching_dir = os.path.join(pinned_oracle_dir, "mac-wkpage-2000.png")
        os.makedirs(matching_dir)
        shutil.copy2(far_png, os.path.join(matching_dir, "mac-wkpage-3000.png"))
        shutil.copy2(far_png, os.path.join(base, "-reference.png"))

        # 1. A long output path also tests the broker's socket address on Linux.
        rc, out, _, runs = run_case(
            base, "pending-" + "long-path-" * 10, stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir},
        )
        assert rc == 0 and "wk749: oracle PENDING" in out and "wk749: ok" in out and runs == 1, (rc, runs, out)

        # 2. Select run 1000 over 999 and skip the directory for run 2000.
        rc, out, _, runs = run_case(
            base, "auto-pass", stubs, near_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": "-captures"},
        )
        assert rc == 0 and "PENDING" not in out and "oracle 100.0000% within 8/255" in out and "wk749: ok" in out and runs == 1, (rc, runs, out)

        # 3. Auto-discovered mac-wkpage-*.png mismatch -> fails without retrying and writes diff.png
        rc, out, out_dir, runs = run_case(
            base, "auto-fail", stubs, far_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": pinned_oracle_dir},
        )
        assert rc == 1 and runs == 1 and "oracle pixel mismatch" in out and "wk749: FAIL wk749_snap.py" in out, (rc, runs, out)
        assert imgcmp.read_png(os.path.join(out_dir, "diff.png"))[:2] == (320, 240)

        # 4. Explicit WK749_ORACLE overrides WK749_ORACLE_DIR (pass and fail)
        rc, out, _, _ = run_case(
            base, "explicit-pass", stubs, far_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": pinned_oracle_dir, "WK749_ORACLE": "-reference.png"},
        )
        assert rc == 0 and "oracle 100.0000% within 8/255" in out, (rc, out)

        rc, out, _, _ = run_case(
            base, "explicit-fail", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir, "WK749_ORACLE": far_png},
        )
        assert rc == 1 and "oracle pixel mismatch" in out, (rc, out)

        # 5. Missing explicit WK749_ORACLE fails immediately without running wkpage
        rc, out, _, runs = run_case(
            base, "missing-oracle", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE": os.path.join(base, "no-such.png")},
        )
        assert rc == 1 and "WK749_ORACLE not found" in out and runs == 0, (rc, runs, out)

        # 6. WK749_ORACLE_REQUIRE=1 fails immediately when no pinned oracle exists
        rc, out, _, runs = run_case(
            base, "require-oracle", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir, "WK749_ORACLE_REQUIRE": "1"},
        )
        assert rc == 1 and "WK749_ORACLE_REQUIRE=1" in out and runs == 0, (rc, runs, out)

        # 7. WK749_ORACLE=none skips oracle compare even when pinned PNG exists
        rc, out, _, _ = run_case(
            base, "oracle-none", stubs, far_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": pinned_oracle_dir, "WK749_ORACLE": "none"},
        )
        assert rc == 0 and "PENDING" not in out and "oracle " not in out and "wk749: ok" in out, (rc, out)

        # 8. Cold GPU retry recovers and passes oracle compare on attempt 2
        rc, out, _, runs = run_case(
            base, "cold-retry", stubs, near_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": pinned_oracle_dir},
            mode="retry_good",
        )
        assert rc == 0 and "retrying snapshot (attempt 2 of 3) after cold GPU boot" in out and runs == 2 and "wk749: ok" in out, (rc, runs, out)

        # 9. Missing snapshot or bad centre fails under WK749_SNAP=require
        rc, out, _, _ = run_case(
            base, "no-snap", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir},
            mode="no_snap",
        )
        assert rc == 1 and "FAIL no 'wk: snap WxH'" in out, (rc, out)

        rc, out, _, _ = run_case(
            base, "bad-centre", stubs, white_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir},
            mode="bad_centre",
        )
        assert rc == 1 and "FAIL snapshot centre is not red" in out, (rc, out)

        # 10. Optional mode (WK749_SNAP unset) passes without snapshot
        rc, out, _, runs = run_case(
            base, "optional", stubs, good_png,
            {"WK749_ORACLE_DIR": empty_oracle_dir},
            mode="no_snap",
        )
        assert rc == 0 and "snapshot (not required)" in out and "wk749: ok" in out and runs == 1, (rc, runs, out)

        # 11. WebContent termination (rc=1) retries and recovers on attempt 3
        rc, out, _, runs = run_case(
            base, "webcontent-retry", stubs, near_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": pinned_oracle_dir},
            mode="webcontent_then_good",
        )
        assert rc == 0 and runs == 3 and "attempt 3 of 3" in out and "wk749: ok" in out, (rc, runs, out)

        # 12. Timed-out cold boot (rc=124) retries and recovers on attempt 2
        rc, out, _, runs = run_case(
            base, "timeout-retry", stubs, near_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": pinned_oracle_dir},
            mode="timeout_then_good",
        )
        assert rc == 0 and runs == 2 and "wk749: ok" in out, (rc, runs, out)

        # 13. Non-retryable navigation failure stops on attempt 1
        rc, out, _, runs = run_case(
            base, "nav-fail", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir},
            mode="nav_fail",
        )
        assert rc == 1 and runs == 1 and "wk: failprov sandbox denied" in out, (rc, runs, out)

        # 14. Long wk: output preserves the final failure line and respects WK749_RETRIES
        ev_dir = os.path.join(base, "evidence")
        rc, out, _, runs = run_case(
            base, "long-log", stubs, good_png,
            {
                "WK749_SNAP": "require",
                "WK749_ORACLE_DIR": empty_oracle_dir,
                "WK749_RETRIES": "0",
                "INIX_SIM_EVIDENCE_DIR": ev_dir,
            },
            mode="many_retries_timeout",
        )
        assert rc == 1 and runs == 1 and "wk lines omitted" in out and "wk: snap timeout" in out, (rc, runs, out)
        assert os.path.isfile(os.path.join(ev_dir, "wk749", "run.txt"))
        assert os.path.isfile(os.path.join(ev_dir, "wk749", "run.err.log"))

        # 15. WKErrorDomain 102 is non-retryable (must not match WKErrorDomain [12])
        rc, out, _, runs = run_case(
            base, "wk-error-102", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir},
            mode="wk_error_102",
        )
        assert rc == 1 and runs == 1, (rc, runs, out)

        # 16. Post-reload wk: fail is non-retryable even when rc=0 and WKErrorDomain 2 appeared
        rc, out, _, runs = run_case(
            base, "post-reload-fail", stubs, good_png,
            {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir},
            mode="post_reload_fail",
        )
        assert rc == 1 and runs == 1 and "wk: fail navigation failed" in out, (rc, runs, out)

        # 17. Invalid or out-of-range WK749_RETRIES falls back to default (2 retries -> 3 attempts)
        for label, bad_val in [("invalid", "abc"), ("out-of-range", "9"), ("negative", "-1")]:
            rc, out, _, runs = run_case(
                base, f"retries-{label}", stubs, good_png,
                {"WK749_SNAP": "require", "WK749_ORACLE_DIR": empty_oracle_dir, "WK749_RETRIES": bad_val},
                mode="no_snap",
            )
            assert rc == 1 and runs == 3, (label, bad_val, rc, runs, out)

        print("wk749 selftest: ok (17 gate and oracle cases)")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
