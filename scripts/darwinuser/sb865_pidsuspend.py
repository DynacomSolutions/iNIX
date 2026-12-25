#!/usr/bin/env python3
"""14.INIX-914: the pid_suspend record of an sb865 run (python3 -I sb865_pidsuspend.py [--pid PID]... LOG... | --self-test).
dxrun logs `dxrun: pid_suspend(PID) -> errno E, count C` and `dxrun: pid_resume(PID) -> errno E, count C` (DXRUN_TRACE_PIDSUSPEND=1, which the lane sets).
The Mac shows the app running all the time: its RunningBoard task state is 4 (running) at launch, connect, active, t10, t20 and t30
(docs/research/artifacts/inix-809/mac-screenprobe-44785027809.txt, which the lane compares line by line). When --pid is given, only those
watched PIDs (the foreground app) fail the check if left held: runningboardd may suspend idle background system apps (PosterBoard,
WidgetRenderer-Default, InputUI) after their launch assertions expire, and those are reported for visibility. Without --pid, every
suspended PID is checked. Each log is one caller's, so pairs are made per log (the lines carry no time) and the counts of all logs decide
whether a watched process stays held. It prints one line for the lane log; exit status 1 when a watched process stays held, 2 on a usage error."""
import os, re, sys

LINE = re.compile(r"dxrun: pid_(suspend|resume)\((-?\d+)\) -> errno (\d+), count (-?\d+)")
JOBREPLY = re.compile(r"lshost: jobreply .*?\bjob (\S+) result 0 pid (\d+)\b")
SPAWNED = re.compile(r"lshost: (?:job (\S+): )?spawned (\S+) pid (\d+)\b")


def analyse(logs, watch_pids=None):
    """(summary text, ok) for LOGS, a list of logs, each a list of lines (one log per caller: a line has no time, so only the order inside one
    log is known). A pair is a pid_suspend that the same log's pid_resume of the same pid follows. A process stays held when its pid_suspend
    calls that worked outnumber its pid_resume calls that worked, in all logs together (a resume by another caller counts).
    When WATCH_PIDS is given, only PIDs in WATCH_PIDS fail if left held; other suspended PIDs are reported as background pids."""
    watch = set(watch_pids) if watch_pids is not None else None
    sus, res = {}, {}  # pid -> worked calls, all logs
    pairs = {}         # pid -> pairs inside one log
    names = {}         # pid -> job label or executable basename from lshost lines
    tried = {"suspend": 0, "resume": 0}
    for lines in logs:
        open_s = {}    # pid -> pid_suspend calls of this log not resumed yet
        for ln in lines:
            mj = JOBREPLY.search(ln)
            if mj:
                p = int(mj.group(2))
                if p > 0: names[p] = mj.group(1)
            else:
                ms = SPAWNED.search(ln)
                if ms:
                    p = int(ms.group(3))
                    if p > 0: names.setdefault(p, ms.group(1) or os.path.basename(ms.group(2)))
            m = LINE.search(ln)
            if not m: continue
            what, pid, err = m.group(1), int(m.group(2)), int(m.group(3))
            tried[what] += 1
            if err: continue
            if what == "suspend": sus[pid] = sus.get(pid, 0) + 1; open_s[pid] = open_s.get(pid, 0) + 1
            else:
                res[pid] = res.get(pid, 0) + 1
                if open_s.get(pid): open_s[pid] -= 1; pairs[pid] = pairs.get(pid, 0) + 1

    def fmt_pid(p):
        return "pid %d (%s)" % (p, names[p]) if p in names else "pid %d" % p

    def fmt_detail(pids):
        return ", ".join("%s: %d suspend, %d resume, %d paired in one log" % (fmt_pid(p), sus[p], res.get(p, 0), pairs.get(p, 0)) for p in sorted(pids))

    if not tried["suspend"] and not tried["resume"]:
        return "no pid_suspend or pid_resume call in the logs: no app was suspended, as on the Mac (taskState 4 throughout)", True
    if not sus:
        return "no pid_suspend worked (%d pid_suspend, %d pid_resume calls): no app was suspended, as on the Mac" % (tried["suspend"], tried["resume"]), True

    if watch is None:
        held = sorted(p for p in sus if sus[p] > res.get(p, 0))
        detail = fmt_detail(sus)
        total = sum(sus.values())
        if held:
            return "FAIL: pid_suspend with no pid_resume after it, so the process stays held: pid %s (%s)" % (", ".join(map(str, held)), detail), False
        return ("pid_suspend only with a pid_resume after it, none left held (%s); %d suspend/resume pair%s in all, a deviation from the Mac, where the app's task state is 4 (running) throughout"
                % (detail, total, "" if total == 1 else "s")), True

    app_sus = {p: sus[p] for p in sus if p in watch}
    other_sus = {p: sus[p] for p in sus if p not in watch}
    bg_note = "; background pids: " + fmt_detail(other_sus) if other_sus else ""
    held = sorted(p for p in app_sus if app_sus[p] > res.get(p, 0))
    if held:
        return "FAIL: pid_suspend with no pid_resume after it, so the app stays held: pid %s (%s)%s" % (", ".join(map(str, held)), fmt_detail(app_sus), bg_note), False
    if not app_sus:
        return "app pid %s was not suspended, as on the Mac (taskState 4 throughout)%s" % (", ".join(map(str, sorted(watch))), bg_note), True
    detail = fmt_detail(app_sus)
    total = sum(app_sus.values())
    return ("pid_suspend only with a pid_resume after it, none left held (%s); %d suspend/resume pair%s in all, a deviation from the Mac, where the app's task state is 4 (running) throughout%s"
            % (detail, total, "" if total == 1 else "s", bg_note)), True


def self_test():
    S = "dxrun: pid_suspend(%d) -> errno %d, count %d"; R = "dxrun: pid_resume(%d) -> errno %d, count %d"
    cases = [
        ([], None, True, "no pid_suspend or pid_resume call"),
        ([["other line", "[1] read(3)"]], None, True, "no pid_suspend or pid_resume call"),
        ([[S % (7, 78, 0)]], None, True, "no pid_suspend worked"),
        ([[S % (7, 1, 1)]], None, True, "no pid_suspend worked"),
        ([[S % (7, 0, 1), R % (7, 0, 0)]], None, True, "pid 7: 1 suspend, 1 resume, 1 paired in one log"),
        ([[S % (7, 0, 1), R % (7, 0, 0), S % (7, 0, 1), R % (7, 0, 0)]], None, True, "pid 7: 2 suspend, 2 resume, 2 paired in one log"),
        ([[S % (7, 0, 1), R % (7, 0, 0), S % (7, 0, 1), R % (7, 0, 0)]], None, True, "2 suspend/resume pairs in all, a deviation from the Mac"),
        ([[S % (7, 0, 1)]], None, False, "pid 7"),
        ([[S % (7, 0, 1), S % (8, 0, 1), R % (7, 0, 0)]], None, False, "pid 8"),
        ([["x: " + S % (7, 0, 1) + " y", R % (7, 1, 0)]], None, False, "pid 7"),
        ([[R % (7, 1, 0)]], None, True, "no pid_suspend worked"),
        # the logs of two callers, in either order: the resume of one is in the log that comes first, the suspend in the second
        ([[R % (7, 0, 0)], [S % (7, 0, 1)]], None, True, "1 suspend/resume pair in all"),
        ([[S % (7, 0, 1)], [R % (7, 0, 0)]], None, True, "0 paired in one log"),
        # each caller pairs its own calls: two callers, each a pair, in the other order than the files
        ([[S % (7, 0, 1), R % (7, 0, 0)], [S % (7, 0, 1), R % (7, 0, 0)]], None, True, "2 suspend/resume pairs in all"),
        ([[S % (7, 0, 1)], [S % (7, 0, 1), R % (7, 0, 0)]], None, False, "pid 7"),
        # watched app pid: idle background system apps suspended by runningboardd pass and are reported with names
        ([["lshost: jobreply t=1.0 routine 0x3e9 job com.apple.PosterBoard result 0 pid 2708 done 0", S % (2708, 0, 1)]], [2917], True,
         "app pid 2917 was not suspended, as on the Mac (taskState 4 throughout); background pids: pid 2708 (com.apple.PosterBoard): 1 suspend, 0 resume, 0 paired in one log"),
        # watched app pid suspended and resumed, alongside a held background pid: passes with pair count on the app
        ([["lshost: jobreply t=1.0 routine 0x3e9 job com.apple.PosterBoard result 0 pid 2708 done 0",
           S % (2708, 0, 1), S % (2917, 0, 1), R % (2917, 0, 0)]], [2917], True,
         "1 suspend/resume pair in all"),
        # watched app pid left held fails even when background pids are also held
        ([[S % (2708, 0, 1), S % (2917, 0, 1)]], [2917], False, "so the app stays held: pid 2917"),
        # watched app pid with no pid_suspend calls in the logs
        ([["other line"]], [2917], True, "no pid_suspend or pid_resume call"),
    ]
    bad = []
    for logs, watch, ok, want in cases:
        text, got = analyse(logs, watch)
        if got != ok or want not in text: bad.append("%r (watch=%r): %r, %r (want %r, containing %r)" % (logs, watch, got, text, ok, want))
    for b in bad: print("sb865_pidsuspend self-test: FAIL " + b)
    print("sb865_pidsuspend self-test: %s (%d cases)" % ("FAIL" if bad else "ok", len(cases)))
    return 1 if bad else 0


def main(argv):
    if argv == ["--self-test"]: return self_test()
    watch = []
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "--pid" and i + 1 < len(argv):
            try:
                p = int(argv[i + 1])
                if p <= 0: raise ValueError
            except ValueError:
                print("usage: sb865_pidsuspend.py [--pid PID]... LOG... | --self-test", file=sys.stderr); return 2
            watch.append(p); i += 2
        else:
            print("usage: sb865_pidsuspend.py [--pid PID]... LOG... | --self-test", file=sys.stderr); return 2
    paths = argv[i:]
    if not paths:
        print("usage: sb865_pidsuspend.py [--pid PID]... LOG... | --self-test", file=sys.stderr); return 2
    logs = []
    for p in paths:
        try:
            with open(p, errors="replace") as f: logs.append(f.read().splitlines())
        except OSError as e:
            print("sb865_pidsuspend.py: %s" % e, file=sys.stderr); return 2
    text, ok = analyse(logs, watch or None)
    print("sb865: pid_suspend record: " + text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
