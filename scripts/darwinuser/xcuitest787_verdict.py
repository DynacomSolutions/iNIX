#!/usr/bin/env python3
"""mo-jd0wzg: say what went wrong in an XCUITest lane (vo789, xcuitest787), from the two logs it leaves. Standard library only.

  python3 -I scripts/darwinuser/xcuitest787_verdict.py DEVICE_LOG TEST_OUTPUT
  python3 -I scripts/darwinuser/xcuitest787_verdict.py --self-test

DEVICE_LOG is the launch-*.log of sim-launch, TEST_OUTPUT the output of xcuitest_run.py.

A lane fails far away from the fault. When backboardd dies, the test runner waits for it until the time limit, and all the lane can say is "no
tests executed". This names the first fault in the device log: a boot service that ended, a process that crashed, an app that was started twice,
or a boot that waits for a service. It then says how far the tests came. The last line counts the starts of apps, so that a green run shows them too.
It reports only: the exit code is 0 when it could read the logs. xcuitest_run.py decides if the lane passes.
"""
import os
import re
import sys

SPAWNED = re.compile(r"lshost: spawned (\S+) pid (\d+)$")
SERVICE_EXIT = re.compile(r"lshost: service pid (\d+) exited status (0x[0-9a-f]+)")
CRASH = re.compile(r"dxrun: crash record: signal (\d+) .* path (.+)$")
DYLD = re.compile(r"^dyld\[(\d+)\]: (.+)")
# launchd's replies to RunningBoard: 0x3e8 is a start, 0x3f1 the first step of a removal. "done 0" means that the process still runs
JOB_REPLY = re.compile(r"lshost: jobreply t=\S+ routine (0x3e8|0x3f1) job UIKitApplication:([^\s\[]+)\S* result \S+ pid (\d+) done ([01])")
WAIT = re.compile(r"lshost: no further program starts until (\S+) has removed (\S+)")
WAIT_END = re.compile(r"lshost: (?:removed|the service ended) after \d+ ms: ")
STOPPING = re.compile(r"lshost: ending \d+ spawned process|lshost: pid \d+ still up after SIGTERM")
CASE = re.compile(r"Test Case '-\[(?:\S+) (\w+)\]' (started|passed|failed)")
ERROR = re.compile(r"error: -\[\S+ \w+\] : (.+)")


def read_device(lines):
    """Return (faults in the order of the log, number of app starts, number of apps removed while they ran)."""
    names, said, faults = {}, {}, []
    starts = removed = 0
    crashes, wait = {}, None
    for line in lines:
        line = line.rstrip("\r\n")
        if STOPPING.search(line):
            break  # the lane ends the device: exits and crashes from here on are no faults
        m = SPAWNED.search(line)
        if m:
            names[m[2]] = os.path.basename(m[1])
            continue
        m = WAIT.search(line)
        if m or WAIT_END.search(line):
            wait = m
            continue
        m = DYLD.search(line)
        if m:
            said[m[1]] = m[2]
            continue
        m = SERVICE_EXIT.search(line)
        if m:
            why = ": " + said[m[1]] if m[1] in said else ""
            faults.append("the boot service %s (pid %s) ended with status %s%s" % (names.get(m[1], "?"), m[1], m[2], why))
            continue
        m = CRASH.search(line)
        if m:
            key = (os.path.basename(m[2]), m[1])
            crashes[key] = crashes.get(key, 0) + 1
            if crashes[key] == 1:
                faults.append("%s crashed with signal %s" % key)
            continue
        m = JOB_REPLY.search(line)
        if m and m[1] == "0x3e8":
            starts += 1
        elif m and m[4] == "0":
            removed += 1
            faults.append("RunningBoard removed %s (pid %s) while it ran, so it is started a second time" % (m[2], m[3]))
    if wait:
        faults.append("the boot still waits for %s to remove %s" % (wait[1], os.path.basename(wait[2])))
    return faults, starts, removed


def read_tests(text):
    """Say how far the tests came, or None when all of them passed."""
    if "Timed out while initiating daemon session" in text:
        return "testmanagerd did not answer the test runner in time"
    state = {}
    for name, what in CASE.findall(text):
        state[name] = what
    if not state:
        return "no test started"
    for name, what in state.items():
        if what == "started":
            return "%s did not end" % name
        if what == "failed":
            m = ERROR.search(text)
            return "%s failed%s" % (name, ": " + m[1] if m else "")
    return None


def report(device, tests):
    faults, starts, removed = read_device(device)
    out = ["first fault on the device: " + faults[0]] if faults else ["no fault on the device"]
    out += ["then: " + f for f in faults[1:6]]
    if len(faults) > 6:
        out.append("then: %d more" % (len(faults) - 6))
    out.append("tests: " + (read_tests(tests) or "all passed"))
    out.append("app starts: %d, apps removed while they ran: %d" % (starts, removed))
    return out


def self_test():
    root = "/r/RuntimeRoot"
    boot = [
        "lshost: spawned %s/usr/libexec/backboardd pid 3159" % root,
        "lshost: spawned %s/System/Library/CoreServices/PineBoard.app/PineBoard pid 3170" % root,
        "lshost: pid 3259 exited status 0x0",
    ]
    reply = "lshost: jobreply t=4323321.045 routine %s job UIKitApplication:uk.co.app[4a28][rb-legacy] result 0 pid %d done %d wait4 0x0 keys 3 bytes 72 endpoints 0"
    crash = "dxrun: crash record: signal %d esr 0x0 far 0x1 pc 0x1 lr 0x1 fp 0x7f insn 0x0 exe 0x100000000 dyld 0x7f path %s"
    started = "Test Case '-[UITests.UITests testA]' started.\n"
    passed = started + "Test Case '-[UITests.UITests testA]' passed (6.589 seconds).\n"

    # the tvOS fault: dyld aborts backboardd, and the runner dies because of it
    got = report(boot + [
        "dyld[3159]: Assertion failed: (kr == KERN_SUCCESS), function error, file Diagnostics.cpp, line 147.",
        "lshost: service pid 3159 exited status 0x86",
        crash % (5, root + "/Runner.app/XCTRunner"),
        crash % (5, root + "/Runner.app/XCTRunner"),
    ], "")
    assert got == [
        "first fault on the device: the boot service backboardd (pid 3159) ended with status 0x86: "
        "Assertion failed: (kr == KERN_SUCCESS), function error, file Diagnostics.cpp, line 147.",
        "then: XCTRunner crashed with signal 5",
        "tests: no test started",
        "app starts: 0, apps removed while they ran: 0",
    ], got

    # an app that was started twice: the first process still ran when its job was removed
    got = report(boot + [reply % ("0x3e8", 4029, 0), reply % ("0x3f1", 4029, 0), reply % ("0x3e8", 4040, 0)],
                 started + "/w/UITests.swift:41: error: -[UITests.UITests testA] : moveIn left the app: Dynamic Island\nTest Case '-[UITests.UITests testA]' failed (9.1 seconds).\n")
    assert got == [
        "first fault on the device: RunningBoard removed uk.co.app (pid 4029) while it ran, so it is started a second time",
        "tests: testA failed: moveIn left the app: Dynamic Island",
        "app starts: 2, apps removed while they ran: 1",
    ], got

    # a green run: the app ended before its job was removed, and the lane then ends the device
    got = report(boot + [reply % ("0x3e8", 3542, 0), reply % ("0x3f1", 3542, 1), "lshost: pid 3170 still up after SIGTERM: SIGKILL", "lshost: service pid 3170 exited status 0x9"], passed)
    assert got == ["no fault on the device", "tests: all passed", "app starts: 1, apps removed while they ran: 0"], got

    # a service that crashes when the lane ends the device is no fault, one that crashed before is
    ending, sound = "lshost: ending 18 spawned process(es)", crash % (5, root + "/AudioToolbox.framework/systemsoundserver")
    assert read_device(boot + [ending, sound]) == ([], 0, 0)
    assert read_device(boot + [sound, ending]) == (["systemsoundserver crashed with signal 5"], 0, 0)

    # the boot waits until containermanagerd has emptied its Staging folder: no fault when the wait ended, the only fault when it did not
    wait = "lshost: no further program starts until com.apple.containermanagerd has removed /d/data/Containers/Staging/inix-boot"
    for end in ("lshost: removed after 812 ms: /d/data/Containers/Staging/inix-boot", "lshost: the service ended after 812 ms: /d/data/Containers/Staging/inix-boot"):
        assert read_device([wait, end] + boot) == ([], 0, 0), end
    assert read_device(boot + [wait]) == (["the boot still waits for com.apple.containermanagerd to remove inix-boot"], 0, 0)

    assert read_tests(started) == "testA did not end"
    assert read_tests("Failed to initiate daemon session: Code=1000 \"Timed out while initiating daemon session.\"\n") == "testmanagerd did not answer the test runner in time"
    many = report([crash % (11, "/p/tool%d" % i) for i in range(9)], passed)
    assert many[0].endswith("tool0 crashed with signal 11") and many[6] == "then: 3 more", many
    print("xcuitest787_verdict self-test: ok")


def main(argv):
    if argv == ["--self-test"]:
        self_test()
        return 0
    if len(argv) != 2:
        sys.stderr.write("usage: xcuitest787_verdict.py DEVICE_LOG TEST_OUTPUT | --self-test\n")
        return 2
    try:
        with open(argv[0], errors="replace") as device, open(argv[1], errors="replace") as tests:
            for line in report(device, tests.read()):
                print("xcuitest787 verdict: " + line)
    except OSError as e:
        sys.stderr.write("xcuitest787 verdict: %s\n" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
