#!/usr/bin/env python3
"""14.INIX-936 offline self-test: verify lshost dead-service ResetAtClose + nanosecond Indigo timestamps,
dxrun MAP_MEM_NAMED_CREATE shared memfd mapping, and siminput_linux.sh TouchProbe delivery gate."""
import os
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = os.path.dirname(os.path.abspath(__file__))
LSHOST = os.path.join(HERE, "fixtures", "lshost.c")
MACH = os.path.join(HERE, "dxrun", "mach.c")
SIMINPUT = os.path.join(HERE, "siminput_linux.sh")


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def check_lshost(src):
    # every other lane keeps main's sink behaviour: the Mac-like HID service needs the Indigo spool (14.INIX-936, ws821 regression)
    assert "static int hid_live(void) { return getenv(\"LSHOST_INDIGO\") != NULL; }" in src, "hid_live helper missing"
    assert 'if (!hid_live() && !strcmp(n, "com.apple.iohideventsystem")) return 1;' in src, (
        "com.apple.iohideventsystem may be a sink only without the Indigo spool"
    )
    assert "!hid_live() && e < nreg" in src.replace("e = 0; !hid_live() && e < nreg", "!hid_live() && e < nreg"), (
        "the MIG 70000 reply must stay off when the Indigo spool is on"
    )
    assert "name && !hid_live() && is_hid_service(name)" in src, (
        "the separate check-in receive right must stay off when the Indigo spool is on"
    )
    assert "static int port_is_dead(mach_port_t p)" in src, "port_is_dead helper missing"
    assert "MACH_PORT_TYPE_DEAD_NAME" in src, "port_is_dead must detect MACH_PORT_TYPE_DEAD_NAME"
    assert "static void reset_dead_service(int e)" in src, "reset_dead_service helper missing"
    assert "if (!hid_live() || e < 0 || !reg[e].moved" in src, "reset_dead_service must act only with the Indigo spool"
    assert "if (e >= 0) reset_dead_service(e);" in src, "serve_one must call reset_dead_service"
    assert "reply_unknown(m.h.msgh_remote_port, REPLY_ID, rpid, rver, 1103);" in src, (
        "duplicate check-in of a live service must return BOOTSTRAP_SERVICE_ACTIVE (1103)"
    )
    assert "static int is_hid_service(const char *n)" in src, "is_hid_service helper missing"
    assert "!is_hid_service(reg[e].name)) return;" in src, (
        "reset_dead_service must act on the host HID service only (ws821 sees no other change)"
    )
    assert "name && hid_live() && is_hid_service(name) && (id == ROUTINE_CHECKIN" in src, (
        "the duplicate check-in refusal (1103) must apply to the host HID service only"
    )
    assert "static unsigned long long indigo_now_ns(void)" in src, "indigo_now_ns helper missing"
    assert "mach_timebase_info(&tb)" in src, "indigo_now_ns must convert ticks via mach_timebase_info"
    assert "unsigned long long ts = indigo_now_ns();" in src, "indigo_pump must stamp nanosecond timestamps"


def check_dxrun_mach(src):
    assert "int memfd; u64 memfdoff; u32 memfdprot; int memcopy;" in src, (
        "dx_port must track memcopy separately from srcaddr"
    )
    assert "if (pp && !(perm & MAP_MEM_NAMED_CREATE) && pfd <= 0 && !src)" in src, "mementry_make must refuse a parent that has no bytes to copy"
    assert "(dx.memshare ? p->memcopy : !p->srcaddr)" in src, (
        "mementry_dropped must keep MAP_MEM_NAMED_CREATE memfd alive until NOSENDERS"
    )
    assert re.search(
        r"p->memcopy\s*=\s*\(perm\s*&\s*MAP_MEM_VM_COPY\)\s*!=\s*0;", src
    ), "mementry_make must set p->memcopy for MAP_MEM_VM_COPY"
    assert "(dx.memshare ? (MAP_MEM_VM_COPY | MAP_MEM_NAMED_CREATE) : MAP_MEM_VM_COPY)" in src, (
        "mementry_make must back MAP_MEM_NAMED_CREATE entries with a memfd only under DXRUN_MEMSHARE"
    )
    assert "if (dx.memshare && p->memfd > 0 && !p->memcopy)" in src, (
        "mementry_map must preserve private-copy semantics for MAP_MEM_VM_COPY entries"
    )
    assert "int lfl = copy ? L_MAP_PRIVATE : L_MAP_SHARED;" in src, (
        "mementry_map must map local memfd entries MAP_SHARED when !copy"
    )
    assert "out[3] = (u32)lsys0(dx.memshare ? L_gettid : L_getpid); out[4] = (u32)dp->memfd;" in src, (
        "DXK_ENTRY must reply with L_gettid so /proc/<tid>/fd/<memfd> works if main thread exits"
    )


def check_wiring():
    assert 'env.setdefault("DXRUN_MEMSHARE", "1")' in read_text(os.path.join(HERE, "simlaunch.py")), (
        "simlaunch.py must set DXRUN_MEMSHARE with the Indigo spool only"
    )
    assert "DXRUN_MEMSHARE" in read_text(os.path.join(HERE, "dxrun", "main.c")), "dxrun main.c must read DXRUN_MEMSHARE"


def check_siminput(src):
    assert "siminput: KNOWN" not in src, "siminput_linux.sh must not allow 0-line KNOWN bypass"
    assert "head -n 24 \"$MAC_REF\"" in src, "siminput_linux.sh must compare all 6 taps (24 Mac lines)"
    assert 'button "tapped 2" field "ab" taps 2' in src, "siminput_linux.sh must enforce button tapped 2 and field ab"
    assert "key_to 5 ab" in src and 'grep -aq "field \\"$want\\""' in src, "siminput_linux.sh must wait for field ab before swipes"
    assert "export SIMCTL_CHILD_INIX_TOUCHPROBE_NO_SPEECH=1" in src, "siminput_linux.sh must set INIX_TOUCHPROBE_NO_SPEECH for the app"


def check_legacy_hid_before_gestures(src):
    tap_summary = src[src.index("tap_summary()"):src.index("\nfail()")]
    probe = src.split('  swipes_complete || fail ', 1)[1].split("\n", 1)[1]
    probe = probe.split('  : > "$DONE"', 1)[0]
    gate = src[src.index('if [ ! -f "$OUT/siminput-gate.txt" ]'):src.index("\nMAC_REF=")]
    harness = r"""
set -uo pipefail
OUT=$1
gesture_probe=$2
LOG=$OUT/touchprobe.txt
tap_log=$OUT/tap/hidtap-test.log
fail() { echo "lane failed: $*"; exit 7; }
run_gesture_checks() {
  printf 'msgtap: 2.0 recv #34 id 0 bits 0x1100 size 352\n' >> "$tap_log"
  echo "gesture input sent"
}
""" + tap_summary + "\n" + probe + gate
    for legacy_touches, probe_enabled, expected_exit in ((29, "1", 7), (30, "1", 0), (30, "0", 0)):
        with TemporaryDirectory() as directory:
            os.mkdir(os.path.join(directory, "tap"))
            with open(os.path.join(directory, "tap", "hidtap-test.log"), "w", encoding="utf-8") as log:
                for index, size in enumerate([352] * legacy_touches + [192] * 4):
                    print(f"msgtap: 1.0 recv #{index} id 0 bits 0x1100 size {size}", file=log)
            with open(os.path.join(directory, "touchprobe.txt"), "w", encoding="utf-8") as log:
                print("touchprobe: touch ended", file=log)
            run = subprocess.run(
                ["bash", "-c", harness, "test", directory, probe_enabled],
                capture_output=True, text=True,
            )
        assert (("gesture input sent" in run.stdout) == (probe_enabled == "1")), run
        assert run.returncode == expected_exit, run
        assert f"received {legacy_touches} touch and 4 key Indigo messages" in run.stdout, run
        if expected_exit:
            assert f"lane failed: backboardd got {legacy_touches} touch and 4 key" in run.stdout, run


def check_gesture_reporting():
    script = os.path.join(HERE, "siminput_gestures.sh")
    harness = r"""
set -uo pipefail
source "$1"
OUT=$2
LOG=$OUT/touchprobe.txt
result=$3
printf 'touchprobe: gesture scroll baseline 0.000,0.000\n' > "$LOG"
fail() { echo "lane failed: $*"; exit 7; }
run_ui() { echo "input: $*"; }
wait_ticks() { :; }
wait_gesture() { echo "event 123"; }
wait_scroll_change() { echo 123; }
gesture_frame() {
  local name=$1
  frame_hash=baseline
  if [ "$name" = "tap2" ] && [ "$result" = "mismatch" ]; then
    gesture_fail "tap2: no changed frame"
  fi
  echo "gesture frame $name"
}
run_gesture_checks
echo "legacy checks ran"
"""
    for strict, result, expected_exit, expected_result in (
        ("0", "match", 0, "legacy checks ran"),
        ("0", "mismatch", 0, "gesture checks differ (report only)"),
        ("1", "match", 0, "legacy checks ran"),
        ("1", "mismatch", 7, "lane failed: gesture checks did not pass"),
    ):
        env = dict(os.environ, SIMINPUT_GESTURES=strict, SIMINPUT_GESTURES_PROBE="1")
        with TemporaryDirectory() as directory:
            run = subprocess.run(
                ["bash", "-c", harness, "test", script, directory, result],
                env=env, capture_output=True, text=True,
            )
        assert run.returncode == expected_exit, run
        assert expected_result in run.stdout, run
        assert ("legacy checks ran" in run.stdout) == (expected_exit == 0), run
        assert ("tap2: no changed frame" in run.stderr) == (result == "mismatch"), run
        assert ("gesture frame tap2\n" in run.stdout) == (result == "match"), run
        for input_command, name in (("drag2", "drag2"), ("scroll 0 -40 --at 201,710", "scroll"), ("button home --home-indicator", "home")):
            assert f"input: {input_command}" in run.stdout, run
            assert f"gesture frame {name}\n" in run.stdout, run


def check_touchprobe(src):
    # 14.INIX-936: the field has an empty input view, so that the software keyboard does not stall the main thread for minutes (CI run 47556863336)
    assert "fld.inputView = [[UIView alloc]" in src, "touchprobe.m must give the field an empty input view (no software keyboard)"
    assert src.count('getenv("INIX_TOUCHPROBE_NO_SPEECH")') == 2, "touchprobe.m must gate the input view and the dictation callback no-op on INIX_TOUCHPROBE_NO_SPEECH"
    assert "dictationConnnectionDidChangeAvailability:" in src, "touchprobe.m must stop the dictation availability loop (docs/research/inix-936-keyboard-stall.md)"


def main():
    check_lshost(read_text(LSHOST))
    check_dxrun_mach(read_text(MACH))
    check_wiring()
    siminput = read_text(SIMINPUT)
    check_siminput(siminput)
    check_legacy_hid_before_gestures(siminput)
    check_gesture_reporting()
    check_touchprobe(read_text(os.path.join(HERE, "fixtures", "touchprobe.m")))
    subprocess.run([sys.executable, "-I", os.path.join(HERE, "siminput_frames.py"), "--self-test"], check=True)
    print("hid936_selftest: ok (lshost ResetAtClose + ns timestamps, dxrun MAP_MEM_NAMED_CREATE memfd, siminput delivery gate)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
