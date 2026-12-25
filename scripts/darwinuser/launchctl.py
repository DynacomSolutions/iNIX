#!/usr/bin/env python3
"""10.INIX-751: a Linux stand-in for the `launchctl` that installs and runs launchd jobs (a user agent, or a daemon in the system domain).

Written from Apple's published interfaces, launchctl(1) and launchd.plist(5), and fitted to what Apple's launchctl and launchd answer on
a Mac (the oracle: scripts/darwinuser/launchd751.sh on a Mac runner, docs/research/artifacts/inix-751/). It speaks no launchd protocol:
Apple's own /bin/launchctl under dxrun still has no launchd to talk to (10.INIX-738).

  launchctl bootstrap DOMAIN PLIST...        load the jobs and start those with RunAtLoad or KeepAlive
  launchctl bootout DOMAIN/LABEL | DOMAIN [PLIST...]     stop (SIGTERM, then SIGKILL after ExitTimeOut) and unload
  launchctl print DOMAIN | DOMAIN/LABEL      state, pid, runs, last exit code, as launchctl print shows them
  launchctl list [LABEL]                     PID, last status and label of each job of the caller's domain; one job as a dictionary
  launchctl kickstart [-k] [-p] DOMAIN/LABEL start now (-k: kill the running instance first; -p: print the pid)
  launchctl kill SIGNAL DOMAIN/LABEL         send a signal (name or number) to the running job
  launchctl load [-w] PLIST... | unload [-w] PLIST...    the legacy forms, in the caller's gui domain
  launchctl enable | disable DOMAIN/LABEL    recorded and shown by print-disabled; a disabled job does not start on bootstrap

Domains: gui/<uid> and user/<uid> of the caller (gui/<uid> as on a Mac with a login session; INIX_LAUNCHD_GUI=0 leaves it out, as on a
headless Mac, where scripts then fall back to the system domain), and system (root only, as on a Mac).

A job runs as launchd runs it: in a session of its own, cwd WorkingDirectory or /, stdin StandardInPath or /dev/null, stdout and stderr
appended to StandardOutPath and StandardErrorPath (else /dev/null), launchd's environment (the oracle's names) plus EnvironmentVariables,
Umask, UserName (root only). A Mach-O program runs under dxrun (scripts/darwinuser/run.sh, or INIX_DARWIN_RUN, with DXRUN_NET=1: the
network); any other program (a Linux ELF, a script) runs as it is. KeepAlive (true, or SuccessfulExit and Crashed), RunAtLoad,
ThrottleInterval (default 10) and ExitTimeOut (default 5) behave as launchd's.

Each loaded job has a supervisor process (this file, --inix-supervise) that starts, restarts and stops it, in the state folder
INIX_LAUNCHD_STATE (default $XDG_RUNTIME_DIR/inix-launchd, else ~/.local/state/inix-launchd). A supervisor lives as long as the job is
loaded; in a CI job it lives until the job's end, as a launchd service lives until the Mac shuts down.
"""
import json
import os
import plistlib
import pwd
import shutil
import signal
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
SIGNALS = {n[3:]: int(getattr(signal, n)) for n in dir(signal) if n.startswith("SIG") and not n.startswith("SIG_") and n[3:].isupper()}
# Darwin's numbers where they differ from Linux's (bsd/sys/signal.h): launchctl kill takes Darwin numbers
DARWIN_SIGNUM = {7: "EMT", 10: "BUS", 12: "SYS", 16: "URG", 17: "STOP", 18: "TSTP", 19: "CONT", 20: "CHLD", 23: "IO", 30: "USR1", 31: "USR2"}
SIGNAL_TEXT = {1: "Hangup", 2: "Interrupt", 3: "Quit", 4: "Illegal instruction", 5: "Trace/BPT trap", 6: "Abort trap", 9: "Killed",
               11: "Segmentation fault", 13: "Broken pipe", 14: "Alarm clock", 15: "Terminated", 7: "Bus error", 10: "User defined signal 1",
               12: "User defined signal 2"}  # Linux numbers -> Darwin's strsignal text
LINUX_TO_DARWIN = {7: 10, 10: 30, 12: 31, 17: 20, 19: 17, 20: 18, 18: 19, 23: 16, 29: 23, 31: 12}


def state_root():
    r = os.environ.get("INIX_LAUNCHD_STATE")
    if not r:
        x = os.environ.get("XDG_RUNTIME_DIR")
        r = os.path.join(x, "inix-launchd") if x and os.path.isdir(x) else os.path.expanduser("~/.local/state/inix-launchd")
    os.makedirs(r, mode=0o700, exist_ok=True)
    return r


def session_tmp():
    """10.INIX-902: the folder that every dxrun job of this stand-in shares as Darwin's /tmp (DXRUN_TMP), so that the jobs see each other's files and
    sockets as the processes of one launchd do. A DXRUN_TMP of the caller is used as it is. Else, with an absolute TMPDIR, it is
    dxrun-tmp in the state folder, made on the first job and removed with the last one (bootout_label). None without TMPDIR: dxrun uses /tmp as before."""
    t = os.environ.get("DXRUN_TMP")
    if t:
        return t
    if not (os.environ.get("TMPDIR") or "").startswith("/"):
        return None
    p = os.path.join(state_root(), "dxrun-tmp")
    os.makedirs(p, mode=0o700, exist_ok=True)
    return p


def drop_session_tmp():
    """The stand-in's own dxrun-tmp goes when no job is loaded in any domain (a caller's DXRUN_TMP is never removed)."""
    r = state_root()
    p = os.path.join(r, "dxrun-tmp")
    if not os.path.isdir(p):
        return
    for dom in os.listdir(r):
        dd = os.path.join(r, dom)
        if dom != "dxrun-tmp" and os.path.isdir(dd) and any(os.path.isfile(os.path.join(dd, x, "job.json")) for x in os.listdir(dd) if os.path.isdir(os.path.join(dd, x))):
            return
    shutil.rmtree(p, ignore_errors=True)


def err(msg, rc):
    sys.stderr.write(msg + "\n")
    sys.exit(rc)


# ---- domains ----

def domains():
    uid = os.getuid()
    d = ["user/%d" % uid]
    if os.environ.get("INIX_LAUNCHD_GUI", "1") != "0":
        d.append("gui/%d" % uid)
    if uid == 0:
        d.append("system")
    return d


def domain_dir(dom):
    return os.path.join(state_root(), dom.replace("/", "_"))


def split_target(t):
    """DOMAIN or DOMAIN/LABEL -> (domain, label or None); domain None if it is not a domain form"""
    if t == "system" or t.startswith("system/"):
        return "system", (t[7:] or None) if t != "system" else None
    for kind in ("gui", "user", "login", "pid"):
        if t.startswith(kind + "/"):
            rest = t[len(kind) + 1:]
            num, _, label = rest.partition("/")
            return "%s/%s" % (kind, num), (label or None)
    return None, None


def check_domain(dom, verb):
    """the Mac's answers for a domain the caller may not use (oracle 43564967909)"""
    if dom in domains():
        return
    if verb == "print":
        if dom == "system":
            return  # any user may read the system domain
        if dom.startswith("user/"):
            err("Could not print domain: 1: Operation not permitted", 1)
        err("Bad request.\nCould not find domain for %s" % domain_text(dom), 112)
    sys.exit(failed(verb, 5, "Input/output error"))


def jobs_of(dom):
    d = domain_dir(dom)
    if not os.path.isdir(d):
        return []
    return sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "job.json")))


def job_dir(dom, label):
    return os.path.join(domain_dir(dom), label)


def load_json(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(p, v):
    t = p + ".%d.tmp" % os.getpid()
    with open(t, "w") as f:
        json.dump(v, f)
    os.replace(t, p)


def status_of(dom, label):
    return load_json(os.path.join(job_dir(dom, label), "status.json"), {}) or {}


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie is not running
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def loaded(dom, label):
    d = job_dir(dom, label)
    if not os.path.isfile(os.path.join(d, "job.json")):
        return False
    s = load_json(os.path.join(d, "status.json"), {}) or {}
    if alive(s.get("supervisor")):
        return True
    shutil.rmtree(d, ignore_errors=True)  # a supervisor that died (its CI job's end): the job is gone with it
    return False


# ---- plists ----

def read_plist(path):
    try:
        with open(path, "rb") as f:
            return plistlib.load(f), None
    except FileNotFoundError:
        return None, 2
    except PermissionError:
        return None, 1
    except Exception:
        return None, 22


def job_type(dom):
    return {"system": "LaunchDaemon"}.get(dom.split("/")[0], "LaunchAgent")


# ---- bootstrap / bootout ----

ROOT_HINT = "Try re-running the command as root for richer errors.\n"


def failed(verb, code, text):
    """launchctl's error line; the Mac adds the root hint for a caller that is not root"""
    sys.stderr.write("%s failed: %d: %s\n" % (verb, code, text))
    if os.getuid() != 0:
        sys.stderr.write({"Load": "Try running `launchctl bootstrap` as root for richer errors.\n",
                          "Unload": "Try running `launchctl bootout` as root for richer errors.\n"}.get(verb, ROOT_HINT))
    return code


def bootstrap(dom, paths, verb="Bootstrap"):
    check_domain(dom, verb)
    rc = 0
    for path in paths:
        path = os.path.abspath(path)
        pl, e = read_plist(path)
        if pl is None or not isinstance(pl, dict):
            rc = failed(verb, 5, "Input/output error")
            continue
        label = pl.get("Label")
        if not isinstance(label, str) or not (pl.get("Program") or pl.get("ProgramArguments")):
            rc = failed(verb, 5, "Input/output error")
            continue
        if loaded(dom, label):
            rc = failed(verb, 5, "Input/output error")
            continue
        if pl.get("UserName") and os.getuid() != 0 and pl["UserName"] != pwd.getpwuid(os.getuid()).pw_name:
            rc = failed(verb, 1, "Operation not permitted")
            continue
        start_supervisor(dom, label, pl, path)
    return rc


def start_supervisor(dom, label, pl, path):
    import subprocess
    d = job_dir(dom, label)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, mode=0o700)
    disabled = (load_json(os.path.join(domain_dir(dom), ".disabled.json"), {}) or {}).get(label, pl.get("Disabled", False))
    write_json(os.path.join(d, "job.json"), {"label": label, "domain": dom, "path": path, "plist": plist_jsonable(pl), "disabled": bool(disabled)})
    p = subprocess.Popen([sys.executable, "-I", os.path.realpath(__file__), "--inix-supervise", d], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    # loaded once the supervisor has written its status (it then counts as launchd's job)
    end = time.time() + 10
    while time.time() < end and not (load_json(os.path.join(d, "status.json"), {}) or {}).get("supervisor"):
        time.sleep(0.05)
    return p.pid


def plist_jsonable(v):
    if isinstance(v, dict):
        return {k: plist_jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plist_jsonable(x) for x in v]
    if isinstance(v, bytes):
        return v.hex()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def bootout_label(dom, label, verb="Boot-out"):
    if not loaded(dom, label):
        sys.stderr.write("%s failed: 3: No such process\n" % verb)
        return 3
    d = job_dir(dom, label)
    s = status_of(dom, label)
    sup = s.get("supervisor")
    try:
        os.kill(sup, signal.SIGTERM)
    except ProcessLookupError:
        pass
    # launchctl bootout returns when the job has stopped and is unloaded
    job = load_json(os.path.join(d, "job.json"), {}) or {}
    end = time.time() + int(job.get("plist", {}).get("ExitTimeOut", 5)) + 15
    while time.time() < end and alive(sup):
        time.sleep(0.05)
    shutil.rmtree(d, ignore_errors=True)
    drop_session_tmp()  # 10.INIX-902
    return 0


def bootout(args):
    dom, label = split_target(args[0])
    if dom is None:
        bad_target("bootout")
    check_domain(dom, "Boot-out")
    if label:
        return bootout_label(dom, label)
    if len(args) == 1:
        # the whole domain: every job of it
        for l in jobs_of(dom):
            bootout_label(dom, l)
        return 0
    rc = 0
    for path in args[1:]:
        pl, _ = read_plist(os.path.abspath(path))
        if not isinstance(pl, dict) or not isinstance(pl.get("Label"), str):
            sys.stderr.write("Boot-out failed: 5: Input/output error\n")
            rc = 5
            continue
        r = bootout_label(dom, pl["Label"])
        rc = rc or r
    return rc


# ---- print / list ----

def fmt_status(s):
    if s.get("last_signal"):
        return "last terminating signal", "%s: %d" % (SIGNAL_TEXT.get(s["last_signal"], "Signal"), LINUX_TO_DARWIN.get(s["last_signal"], s["last_signal"]))
    if "last_exit" in s and s["last_exit"] is not None:
        return "last exit code", "%d" % s["last_exit"]
    return "last exit code", "(never exited)"


def print_service(dom, label):
    if not loaded(dom, label):
        err('Bad request.\nCould not find service "%s" in domain for %s' % (label, domain_text(dom)), 113)
    d = job_dir(dom, label)
    job = load_json(os.path.join(d, "job.json"), {}) or {}
    s = status_of(dom, label)
    pl = job.get("plist", {})
    argv = pl.get("ProgramArguments") or [pl.get("Program")]
    running = s.get("state") == "running" and alive(s.get("pid"))
    inherited, default, env = job_env_parts(job)
    out = ["%s/%s = {" % (dom, label),
           "\tactive count = %d" % (1 if running else 0),
           "\tpath = %s" % job.get("path", ""),
           "\ttype = %s" % job_type(dom),
           "\tstate = %s" % ("running" if running else "not running"),
           "",
           "\tprogram = %s" % (pl.get("Program") or argv[0]),
           "\targuments = {"]
    out += ["\t\t%s" % a for a in argv]
    out += ["\t}", ""]
    if pl.get("WorkingDirectory"):
        out.append("\tworking directory = %s" % pl["WorkingDirectory"])
    if pl.get("StandardInPath"):
        out.append("\tstdin path = %s" % pl["StandardInPath"])
    if pl.get("StandardOutPath"):
        out.append("\tstdout path = %s" % pl["StandardOutPath"])
    if pl.get("StandardErrorPath"):
        out.append("\tstderr path = %s" % pl["StandardErrorPath"])
    for name, block in (("inherited environment", inherited), ("default environment", default), ("environment", env)):
        if block:
            out.append("\t%s = {" % name)
            out += ["\t\t%s => %s" % (k, v) for k, v in block.items()]
            out += ["\t}", ""]
    out.append("\tdomain = %s" % dom)
    if pl.get("UserName"):
        out.append("\tusername = %s" % pl["UserName"])
    out.append("\tminimum runtime = %d" % int(pl.get("ThrottleInterval", 10)))
    out.append("\texit timeout = %d" % int(pl.get("ExitTimeOut", 5)))
    out.append("\truns = %d" % s.get("runs", 0))
    if running:
        out.append("\tpid = %d" % s["pid"])
    k, v = fmt_status(s)
    out.append("\t%s = %s" % (k, v))
    out += ["", "\tspawn type = daemon (3)"]
    props = []
    if keepalive_always(pl):
        props.append("keepalive")
    if pl.get("RunAtLoad"):
        props.append("runatload")
    if not pl.get("Program"):
        props.append("inferred program")
    out += ["", "\tproperties = %s" % " | ".join(props), "}"]
    print("\n".join(out))
    return 0


def domain_text(dom):
    kind, _, num = dom.partition("/")
    if kind == "system":
        return "system"
    return "%s: %s" % ({"gui": "user gui", "user": "user"}.get(kind, kind), num)


def print_domain(dom):
    check_domain(dom, "print")
    out = ["%s = {" % dom, "\ttype = %s" % ("system" if dom == "system" else dom.split("/")[0]), "", "\tservices = {"]
    for l in jobs_of(dom):
        if not loaded(dom, l):
            continue
        s = status_of(dom, l)
        pid = s.get("pid") if s.get("state") == "running" and alive(s.get("pid")) else None
        out.append("\t\t%8s\t%6s\t%s" % (pid if pid else "0", last_status(s), l))
    out += ["\t}", "}"]
    print("\n".join(out))
    return 0


def last_status(s):
    if s.get("last_signal"):
        return "%d" % -LINUX_TO_DARWIN.get(s["last_signal"], s["last_signal"])
    return "%d" % (s.get("last_exit") or 0)


def caller_domain():
    uid = os.getuid()
    if uid == 0:
        return "system"
    return "gui/%d" % uid if os.environ.get("INIX_LAUNCHD_GUI", "1") != "0" else "user/%d" % uid


def list_jobs(args):
    dom = caller_domain()
    if args:
        label = args[0]
        if not loaded(dom, label):
            err('Could not find service "%s" in domain for port' % label, 113)
        job = load_json(os.path.join(job_dir(dom, label), "job.json"), {}) or {}
        s = status_of(dom, label)
        pl = job.get("plist", {})
        argv = pl.get("ProgramArguments") or [pl.get("Program")]
        lines = ["{"]
        if pl.get("StandardOutPath"):
            lines.append('\t"StandardOutPath" = "%s";' % pl["StandardOutPath"])
        lines.append('\t"LimitLoadToSessionType" = "%s";' % ("System" if dom == "system" else "Aqua" if dom.startswith("gui/") else "Background"))
        if pl.get("StandardErrorPath"):
            lines.append('\t"StandardErrorPath" = "%s";' % pl["StandardErrorPath"])
        lines.append('\t"Label" = "%s";' % label)
        lines.append('\t"OnDemand" = %s;' % ("false" if keepalive_always(pl) else "true"))
        lines.append('\t"LastExitStatus" = %s;' % last_wait_status(s))
        if s.get("state") == "running" and alive(s.get("pid")):
            lines.append('\t"PID" = %d;' % s["pid"])
        lines.append('\t"Program" = "%s";' % (pl.get("Program") or argv[0]))
        lines.append('\t"ProgramArguments" = (')
        lines += ['\t\t"%s";' % a for a in argv]
        lines.append("\t);")
        lines.append("};")
        print("\n".join(lines))
        return 0
    print("PID\tStatus\tLabel")
    for l in jobs_of(dom):
        if not loaded(dom, l):
            continue
        s = status_of(dom, l)
        pid = s.get("pid") if s.get("state") == "running" and alive(s.get("pid")) else None
        print("%s\t%s\t%s" % (pid if pid else "-", last_status(s), l))
    return 0


def last_wait_status(s):
    """LastExitStatus of launchctl list: the wait status (exit code << 8, or the signal number)"""
    if s.get("last_signal"):
        return "%d" % LINUX_TO_DARWIN.get(s["last_signal"], s["last_signal"])
    return "%d" % ((s.get("last_exit") or 0) << 8)


# ---- kickstart / kill ----

def need_service(t, verb):
    dom, label = split_target(t)
    if dom is None or not label:
        bad_target(verb.lower())
    check_domain(dom, verb)
    if not loaded(dom, label):
        err('Could not find service "%s" in domain for %s' % (label, domain_text(dom)), 113)
    return dom, label


def kickstart(args):
    kill_first = print_pid = False
    while args and args[0].startswith("-"):
        kill_first |= "k" in args[0]
        print_pid |= "p" in args[0]
        args = args[1:]
    if not args:
        return usage()
    dom, label = need_service(args[0], "Kickstart")
    d = job_dir(dom, label)
    s = status_of(dom, label)
    if s.get("state") == "running" and alive(s.get("pid")) and not kill_first:
        if print_pid:
            print(s["pid"])
        return 0
    old = s.get("start_seq", 0)
    with open(os.path.join(d, "kick"), "w") as f:
        f.write("k" if kill_first else "")
    os.kill(s["supervisor"], signal.SIGUSR1)
    end = time.time() + 60
    while time.time() < end:
        s = status_of(dom, label)
        if s.get("start_seq", 0) > old and s.get("pid"):
            if print_pid:
                print(s["pid"])
            return 0
        time.sleep(0.05)
    return 0


def kill_job(args):
    if len(args) < 2:
        return usage()
    sig = args[0].upper()
    if sig.startswith("SIG"):
        sig = sig[3:]
    if sig.isdigit():
        n = int(sig)
        name = DARWIN_SIGNUM.get(n)
        num = SIGNALS.get(name, n) if name else n
    elif sig in SIGNALS:
        num = SIGNALS[sig]
    else:
        err("Invalid signal.\nUsage: launchctl kill <signal-number|signal-name> <service-target>", 64)
    dom, label = need_service(args[1], "Kill")
    s = status_of(dom, label)
    if not (s.get("state") == "running" and alive(s.get("pid"))):
        err("No process to signal.", 3)
    os.kill(s["pid"], num)
    return 0


# ---- legacy load / unload, enable / disable ----

def load_legacy(args, unload=False):
    write = False
    paths = []
    for a in args:
        if a in ("-w", "-F"):
            write |= a == "-w"
        elif not a.startswith("-"):
            paths.append(a)
    dom = caller_domain()
    rc = 0
    for p in paths:
        pl, _ = read_plist(os.path.abspath(p))
        if not isinstance(pl, dict) or not isinstance(pl.get("Label"), str):
            sys.stderr.write("%s: No such file or directory\n" % p if pl is None else "%s: Invalid property list\n" % p)
            rc = rc or 1
            continue
        label = pl["Label"]
        dis = os.path.join(domain_dir(dom), ".disabled.json")
        if write:
            os.makedirs(domain_dir(dom), exist_ok=True)
            m = load_json(dis, {}) or {}
            m[label] = unload
            write_json(dis, m)
        if unload:
            if loaded(dom, label):
                bootout_label(dom, label, "Unload")
            else:
                failed("Unload", 5, "Input/output error")
            continue
        if loaded(dom, label):
            failed("Load", 5, "Input/output error")
            continue
        start_supervisor(dom, label, pl, os.path.abspath(p))
    return rc


def enable(args, on):
    dom, label = split_target(args[0]) if args else (None, None)
    if dom is None or not label:
        bad_target("enable")
    check_domain(dom, "Enable" if on else "Disable")
    os.makedirs(domain_dir(dom), exist_ok=True)
    dis = os.path.join(domain_dir(dom), ".disabled.json")
    m = load_json(dis, {}) or {}
    m[label] = not on
    write_json(dis, m)
    return 0


def print_disabled(args):
    dom = args[0] if args else caller_domain()
    check_domain(dom, "print")
    m = load_json(os.path.join(domain_dir(dom), ".disabled.json"), {}) or {}
    print("disabled services = {")
    for k in sorted(m):
        print('\t"%s" => %s' % (k, "disabled" if m[k] else "enabled"))
    print("}")
    return 0


# ---- the job: environment and spawn ----

def ssh_sock():
    """launchd's SSH_AUTH_SOCK of a gui domain: the host's agent socket when there is one, else a path under the state folder with no
    listener (on the Mac, launchd starts ssh-agent on demand there; here a client finds no agent, as on a Mac with no keys)"""
    return os.environ.get("SSH_AUTH_SOCK") or os.path.join(state_root(), "com.apple.launchd.inix", "Listeners")


def job_env_parts(job):
    """(inherited, default, environment) as launchctl print shows them: the domain's inherited variables (gui: SSH_AUTH_SOCK), the
    default PATH, and the job's own: OSLogRateLimit, EnvironmentVariables (plist order), XPC_SERVICE_NAME"""
    pl = job.get("plist", {})
    inherited = {"SSH_AUTH_SOCK": ssh_sock()} if job["domain"].startswith("gui/") else {}
    default = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
    env = {"OSLogRateLimit": "64"}
    for k, v in (pl.get("EnvironmentVariables") or {}).items():
        env[k] = str(v)
    env["XPC_SERVICE_NAME"] = job["label"]
    return inherited, default, env


def job_env(job, pw):
    """the environment the job's process starts with (oracle: HOME LOGNAME OSLogRateLimit PATH SHELL SSH_AUTH_SOCK TMPDIR USER XPC_FLAGS
    XPC_SERVICE_NAME, and the plist's EnvironmentVariables)"""
    pl = job.get("plist", {})
    try:
        upw = pwd.getpwnam(pl["UserName"]) if pl.get("UserName") else pw
    except KeyError:
        upw = pw
    inherited, default, own = job_env_parts(job)
    env = {"HOME": upw.pw_dir, "USER": upw.pw_name, "LOGNAME": upw.pw_name, "SHELL": upw.pw_shell or "/bin/sh",
           "TMPDIR": os.environ.get("TMPDIR", "/tmp/"), "XPC_FLAGS": "0x0"}
    env.update(inherited)
    env.update(default)
    env.update(own)
    return env


def is_macho(path):
    try:
        with open(path, "rb") as f:
            m = f.read(4)
    except OSError:
        return False
    return m in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")


def keepalive_always(pl):
    k = pl.get("KeepAlive")
    return k is True or isinstance(k, dict)


def want_restart(pl, code, sig):
    k = pl.get("KeepAlive")
    if k is True:
        return True
    if isinstance(k, dict):
        if "SuccessfulExit" in k and sig is None and (code == 0) == bool(k["SuccessfulExit"]):
            return True
        if "Crashed" in k and (sig is not None) == bool(k["Crashed"]):
            return True
    return False


SESSION_VARS = ("INIX_DARWIN_SESSION", "INIX_DARWIN_RUN", "INIX_MACHBROKER", "INIX_LSHOST_MACOS", "INIX_WSHOST_MACOS")


def spawn(job):
    pl = job["plist"]
    argv = [str(a) for a in (pl.get("ProgramArguments") or [pl["Program"]])]
    prog = str(pl.get("Program") or argv[0])
    pw = pwd.getpwuid(os.getuid())
    env = job_env(job, pw)
    host = dict(env)
    cmd = [prog] + argv[1:]
    if is_macho(prog):
        # under dxrun with the network on; the job's environment is the program's, dxrun's own settings stay out of it
        run = os.environ.get("INIX_DARWIN_RUN") or os.path.join(HERE, "run.sh")
        # 10.INIX-753: the settings of darwin-run's macOS session (the installed session.sh, run.sh, machbroker and lshost: run.sh's own
        # folder has no session.sh once setup installs it as darwin-run), so the job joins the CI job's session as a Mac agent runs in the
        # user's login session; kept out of the job's own environment as dxrun's settings are
        keep = {k: v for k, v in os.environ.items() if k.startswith("DXRUN_") or k in ("DXRUN", "DXROOT", "QEMU", "DXTRAP") + SESSION_VARS}
        host = dict(keep, **env)
        host["DXRUN_NET"] = "1"
        hide = [k for k in ("DXRUN", "DXROOT", "QEMU", "DXTRAP") + SESSION_VARS if k in keep] + ["IBToolNeverDeque", "PWD", "SHLVL", "OLDPWD", "_"]
        host["DXRUN_GUEST_ENV"] = ":".join(hide)
        host.setdefault("TMPDIR", os.environ.get("TMPDIR", "/tmp"))
        st = session_tmp()  # 10.INIX-902: one Darwin /tmp for all the jobs; dxrun does not own it
        if st:
            host["DXRUN_TMP"] = st
        cmd = ["sh", run, "0", prog] + argv[1:]
    pid = os.fork()
    if pid:
        return pid
    try:
        os.setsid()
        os.umask(int(pl.get("Umask", 0o22)))
        os.chdir(pl.get("WorkingDirectory") or "/")
        i = os.open(pl.get("StandardInPath") or "/dev/null", os.O_RDONLY)
        o = os.open(pl.get("StandardOutPath") or "/dev/null", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        e = os.open(pl.get("StandardErrorPath") or "/dev/null", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        os.dup2(i, 0)
        os.dup2(o, 1)
        os.dup2(e, 2)
        os.closerange(3, 4096)
        if os.getuid() == 0 and pl.get("UserName"):
            upw = pwd.getpwnam(pl["UserName"])
            os.initgroups(upw.pw_name, upw.pw_gid)
            os.setgid(upw.pw_gid)
            os.setuid(upw.pw_uid)
        for s in (signal.SIGTERM, signal.SIGUSR1, signal.SIGCHLD, signal.SIGINT, signal.SIGHUP, signal.SIGPIPE):
            signal.signal(s, signal.SIG_DFL)
        signal.pthread_sigmask(signal.SIG_SETMASK, [])
        os.execvpe(cmd[0], cmd, host)
    except BaseException as x:
        try:
            os.write(2, ("launchd stand-in: exec %s: %s\n" % (cmd[0], x)).encode())
        finally:
            os._exit(78)  # EX_CONFIG, launchd's code for a job it could not spawn


def supervise(d):
    job = load_json(os.path.join(d, "job.json"))
    pl = job["plist"]
    throttle = int(pl.get("ThrottleInterval", 10))
    exit_timeout = int(pl.get("ExitTimeOut", 5))
    st = {"supervisor": os.getpid(), "state": "not running", "runs": 0, "pid": None, "last_exit": None, "last_signal": None, "start_seq": 0}
    flags = {"stop": False, "kick": False}
    signal.signal(signal.SIGTERM, lambda *_: flags.__setitem__("stop", True))
    signal.signal(signal.SIGUSR1, lambda *_: flags.__setitem__("kick", True))
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    write_json(os.path.join(d, "status.json"), st)
    pending = not job.get("disabled") and bool(pl.get("RunAtLoad") or keepalive_always(pl))
    next_at = 0.0
    started = 0.0

    def stop_job():
        pid = st["pid"]
        if not pid:
            return
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        end = time.time() + exit_timeout
        while time.time() < end:
            r, w = os.waitpid(pid, os.WNOHANG)
            if r:
                return w
            time.sleep(0.05)
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        _, w = os.waitpid(pid, 0)
        return w

    while True:
        if flags["stop"]:
            stop_job()
            sys.exit(0)
        if flags["kick"]:
            flags["kick"] = False
            k = ""
            try:
                with open(os.path.join(d, "kick")) as f:
                    k = f.read()
            except OSError:
                pass
            if st["pid"] and "k" in k:
                w = stop_job()
                record_exit(st, w)
                st["pid"] = None
                st["state"] = "not running"
            pending = True
            next_at = 0.0
        if st["pid"]:
            r, w = os.waitpid(st["pid"], os.WNOHANG)
            if r:
                record_exit(st, w)
                st["pid"] = None
                st["state"] = "not running"
                code, sig = st["last_exit"], st["last_signal"]
                if want_restart(pl, code, sig):
                    pending = True
                    # launchd: a job that ran for less than ThrottleInterval starts again when that much time has passed since its start
                    next_at = max(time.time(), started + throttle)
                write_json(os.path.join(d, "status.json"), st)
        if pending and not st["pid"] and time.time() >= next_at:
            pending = False
            started = time.time()
            st["pid"] = spawn(job)
            st["runs"] += 1
            st["start_seq"] += 1
            st["state"] = "running"
            write_json(os.path.join(d, "status.json"), st)
        time.sleep(0.1)


def record_exit(st, w):
    if w is None:
        return
    if os.WIFSIGNALED(w):
        st["last_signal"] = os.WTERMSIG(w)
        st["last_exit"] = None
    else:
        st["last_exit"] = os.WEXITSTATUS(w)
        st["last_signal"] = None


TARGET_HELP = ("<service-target> takes a form of <domain-target>/<service-id>.\n"
               "Please refer to `man launchctl` for explanation of the <domain-target> specifiers.")
USAGE = {"print": "Usage: launchctl print <domain-target> | <service-target>",
         "bootout": "Usage: launchctl bootout [--wait] <domain-target> [service-path1, service-path2, ...] | <service-target>\n"
                    "        --wait  Waits for bootout to complete before returning. Only applicable\n"
                    "                to a single service target. (WARNING: this may block\n"
                    "                indefinitely).",
         "bootstrap": "Usage: launchctl bootstrap <domain-target> [service-path, service-path2, ...]",
         "kickstart": "Usage: launchctl kickstart [-k] [-p] <service-target>",
         "kill": "Usage: launchctl kill <signal-number|signal-name> <service-target>"}


def bad_target(cmd):
    err("Unrecognized target specifier.\n%s\n%s" % (USAGE.get(cmd, "Usage: launchctl %s <target>" % cmd), TARGET_HELP), 64)


def usage():
    sys.stderr.write("Usage: launchctl <subcommand> ... | help [subcommand]\n")
    return 64


def unknown(cmd):
    """the Mac prints its whole help after an unknown subcommand, exit 1; the start of it, as far as the oracle recorded it"""
    sys.stderr.write("Unrecognized subcommand: %s\nUsage: launchctl <subcommand> ... | help [subcommand]\n"
                     "Many subcommands take a target specifier that refers to a domain or service\n"
                     "within that domain. The available specifier forms are:\n\n"
                     "system/[service-name]\n"
                     "Targets the system-wide domain or service within. Root privileges are required\n"
                     "to make modifications.\n" % cmd)
    return 1


def main(argv):
    if len(argv) >= 2 and argv[0] == "--inix-supervise":
        supervise(argv[1])
        return 0
    if not argv:
        return usage()
    cmd, args = argv[0], argv[1:]
    if cmd == "bootstrap":
        if not args:
            return usage()
        dom, label = split_target(args[0])
        if dom is None or label:
            bad_target("bootstrap")
        return bootstrap(dom, args[1:])
    if cmd == "bootout":
        return bootout(args) if args else usage()
    if cmd == "print":
        if not args:
            return usage()
        dom, label = split_target(args[0])
        if dom is None:
            bad_target("print")
        if label:
            check_domain(dom, "print")
            return print_service(dom, label)
        return print_domain(dom)
    if cmd == "list":
        return list_jobs(args)
    if cmd == "kickstart":
        return kickstart(args)
    if cmd == "kill":
        return kill_job(args)
    if cmd in ("load", "unload"):
        return load_legacy(args, unload=cmd == "unload")
    if cmd in ("enable", "disable"):
        return enable(args, cmd == "enable")
    if cmd == "print-disabled":
        return print_disabled(args)
    return unknown(cmd)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
