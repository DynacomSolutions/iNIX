#!/usr/bin/env python3
"""10.INIX-804: offline self-test of wshost wiring in scripts/darwinuser/session.sh (no QEMU or Darwin root needed)."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SESSION = os.path.join(HERE, "session.sh")
fails = []


def write_exec(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)


def check(name, ok, why=""):
    if not ok:
        fails.append(name)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": " + why))


def make_fakes(root):
    # Fake Darwin root passing `session.sh check`
    dxroot = os.path.join(root, "dxroot")
    write_exec(os.path.join(dxroot, "usr/sbin/securityd"), "#!/bin/sh\nexit 0\n")
    write_exec(os.path.join(dxroot, "usr/bin/security"), "#!/bin/sh\nexit 0\n")
    os.makedirs(os.path.join(dxroot, "var/db/mds/messages"), exist_ok=True)

    # Fake machbroker: creates UNIX socket and sleeps until killed
    broker = os.path.join(root, "bin/machbroker")
    write_exec(
        broker,
        "#!/usr/bin/env python3\n"
        "import os, signal, socket, sys, time\n"
        "sock_path = sys.argv[sys.argv.index('-socket') + 1]\n"
        "os.chdir(os.path.dirname(os.path.abspath(sock_path)))\n"
        "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
        "s.bind(os.path.basename(sock_path))\n"
        "s.listen(5)\n"
        "signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))\n"
        "while True: time.sleep(0.1)\n",
    )

    # Fake lshost and wshost executables (dispatched by fake run.sh)
    lshost = os.path.join(root, "bin/lshost-macos")
    wshost = os.path.join(root, "bin/wshost-macos")
    wshost_fail = os.path.join(root, "bin/wshost-fail")
    for p in (lshost, wshost, wshost_fail):
        write_exec(p, "#!/bin/sh\nexit 0\n")

    # Fake run.sh: simulates lshost, wshost --serve, and /usr/bin/security
    run_sh = os.path.join(root, "bin/run.sh")
    write_exec(
        run_sh,
        "#!/bin/sh\n"
        "set -eu\n"
        "t=$1; shift\n"
        "prog=$1; shift\n"
        "case \"$prog\" in\n"
        "  */lshost-macos)\n"
        "    echo 'lshost: check-in \"com.apple.SecurityServer\"' >> \"$LSHOST_LOG\"\n"
        "    echo '1001' > \"$DXRUN_BOOTSTRAP_PUBLISH\"\n"
        "    trap 'exit 0' TERM INT\n"
        "    while :; do sleep 0.1; done\n"
        "    ;;\n"
        "  */wshost-macos)\n"
        "    echo \"wshost: serving upstream=$DXRUN_BOOTSTRAP launchd=$DXRUN_LAUNCHD args=$*\"\n"
        # Keep one daemon alive for the SIGKILL pass.
        "    trap '' TERM\n"
        "    echo '2002' > \"$DXRUN_BOOTSTRAP_PUBLISH\"\n"
        "    while :; do sleep 0.1; done\n"
        "    ;;\n"
        "  */wshost-fail)\n"
        "    echo 'wshost: simulated crash' >&2\n"
        "    exit 1\n"
        "    ;;\n"
        "  /usr/bin/security)\n"
        "    exit 0\n"
        "    ;;\n"
        "  *) exit 1 ;;\n"
        "esac\n",
    )
    sess_copy = os.path.join(root, "bin/darwin-session")
    shutil.copy2(SESSION, sess_copy)
    return {
        "DXRUN": "/bin/true",
        "DXROOT": dxroot,
        "INIX_MACHBROKER": broker,
        "INIX_LSHOST_MACOS": lshost,
        "INIX_WSHOST_MACOS": wshost,
        "INIX_DARWIN_RUN": run_sh,
        "HOME": os.path.join(root, "home"),
        "TMPDIR": os.path.join(root, "tmp"),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "_wshost_fail": wshost_fail,
        "_session": sess_copy,
    }


def run_sess(args, env):
    e = {k: v for k, v in env.items() if not k.startswith("_")}
    return subprocess.run(["sh", env["_session"]] + args, env=e, capture_output=True, text=True, timeout=30)


def running_pids(pids):
    running = []
    for pid in pids:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue
        if stat.rsplit(")", 1)[1].split()[0] != "Z":
            running.append(pid)
    return running


def main():
    tmp = tempfile.mkdtemp(prefix="selftest-session-wshost804.")
    try:
        os.makedirs(os.path.join(tmp, "home"), exist_ok=True)
        os.makedirs(os.path.join(tmp, "tmp"), exist_ok=True)
        env = make_fakes(tmp)

        # Case 1: with INIX_WSHOST_MACOS, wshost fronts lshost and publishes bootstrap 2002
        d1 = os.path.join(tmp, "sess-ws")
        r = run_sess(["ensure", d1], env)
        check("with-wshost: ensure succeeds", r.returncode == 0, f"rc={r.returncode} err={r.stderr!r}")
        re = run_sess(["env", d1], env)
        check(
            "with-wshost: env publishes wshost bootstrap",
            re.returncode == 0 and "DXRUN_BOOTSTRAP=2002" in re.stdout.splitlines(),
            f"rc={re.returncode} out={re.stdout!r} err={re.stderr!r}",
        )
        wslog = open(os.path.join(d1, "wshost.log")).read() if os.path.exists(os.path.join(d1, "wshost.log")) else ""
        check(
            "with-wshost: wshost got lshost upstream and --serve",
            "upstream=1001" in wslog and "args=--serve" in wslog and f"launchd={env['INIX_WSHOST_MACOS']}" in wslog,
            f"wslog={wslog!r}",
        )
        pid_file = Path(d1, "pids")
        pids = pid_file.read_text().split() if pid_file.exists() else []
        check("with-wshost: all three session processes are running", len(pids) == 3 and running_pids(pids) == pids)
        trap_env = {k: v for k, v in env.items() if not k.startswith("_")}
        trap_env["DXRUN_BROKER"] = os.path.join(d1, "broker.sock")
        try:
            rs = subprocess.run(
                [
                    "sh", "-c",
                    """trap 'sh "$1" stop "$2" || exit $?' EXIT; exit 0""",
                    "session-parent", env["_session"], d1,
                ],
                env=trap_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            remaining = running_pids(pids)
            deadline = time.monotonic() + 2
            while remaining and time.monotonic() < deadline:
                time.sleep(0.05)
                remaining = running_pids(remaining)
        finally:
            if pid_file.exists():
                run_sess(["stop", d1], env)
        check(
            "with-wshost: parent with inherited broker exits 0 after stop in EXIT trap",
            rs.returncode == 0,
            f"rc={rs.returncode} err={rs.stderr!r}",
        )
        check(
            "with-wshost: stop ends session processes and cleans bootstrap files",
            not remaining
            and not os.path.exists(os.path.join(d1, "bootstrap"))
            and not os.path.exists(os.path.join(d1, "lshost-bootstrap"))
            and not pid_file.exists(),
            f"running PIDs={remaining} err={rs.stderr!r}",
        )

        # Case 2: DXRUN_NO_WINDOWSERVER=1 skips wshost and publishes lshost bootstrap 1001 directly
        d2 = os.path.join(tmp, "sess-nows")
        env_nows = dict(env, DXRUN_NO_WINDOWSERVER="1")
        r = run_sess(["ensure", d2], env_nows)
        check("no-wshost: ensure succeeds", r.returncode == 0, f"rc={r.returncode} err={r.stderr!r}")
        re = run_sess(["env", d2], env_nows)
        check(
            "no-wshost: env publishes lshost bootstrap",
            re.returncode == 0 and "DXRUN_BOOTSTRAP=1001" in re.stdout.splitlines() and not os.path.exists(os.path.join(d2, "wshost.log")),
            f"rc={re.returncode} out={re.stdout!r}",
        )
        run_sess(["stop", d2], env_nows)

        # Case 3: failing wshost marks session failed and cleans up
        d3 = os.path.join(tmp, "sess-fail")
        env_fail = dict(env, INIX_WSHOST_MACOS=env["_wshost_fail"])
        r = run_sess(["ensure", d3], env_fail)
        check(
            "fail-wshost: ensure fails cleanly",
            r.returncode != 0 and os.path.exists(os.path.join(d3, "failed")) and not os.path.exists(os.path.join(d3, "pids")),
            f"rc={r.returncode} err={r.stderr!r}",
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"selftest_session_wshost804: {'PASS' if not fails else f'FAIL {fails}'}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
