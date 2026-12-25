#!/usr/bin/env python3
"""Classify every successful execve and every network syscall in an strace log from run.sh.

  scan_strace.py RUNDIR [--home HOME] [--downloads DIR] [--out scan.json]

execve classes: manifest toolchain/bundle/patched build/run-built (inside the manifest), host-pinned (allow-listed host tools with a recorded sha256, host-tools.json), harness (bash, python3, coreutils the
scripts call) and host-other (anything else on the build host: a hidden host dependency). Names that can reach a remote
builder or need Apple tooling are flagged as REMOTE_CAPABLE. Network: any AF_INET/AF_INET6 connect, sendto or bind to a non-loopback address is an attempt (loopback and bare socket() calls are counted separately);
AF_UNIX connects are listed separately (a host resolver or logger over a socket path is not a network connection but is reported).
"""
import argparse, collections, hashlib, json, os, re, sys

REMOTE = {"ssh", "scp", "sftp", "curl", "wget", "nc", "ncat", "rsync", "docker", "podman", "kubectl", "xcrun", "xcodebuild", "xcode-select", "codesign",
          "security", "tart", "ssh-agent", "telnet", "ftp"}
HARNESS = {"bash", "sh", "dash", "env", "python3", "nice", "timeout", "strace", "unshare", "cp", "mkdir", "sed", "find", "rm", "ln", "cat", "uname", "head", "tail", "sort", "tr", "basename", "dirname", "readlink", "ls", "touch", "chmod", "stat", "realpath", "mktemp", "rmdir", "mv", "true", "tee"}
EX = re.compile(r'^(\d+)\s+execve\("([^"]*)", \[(.*?)\], .*\) = 0$')
FAILED = re.compile(r'^\d+\s+execve\("([^"]*)", .*\) = -1 (E[A-Z]+)')
APPLE_NAMES = {"xcrun", "xcodebuild", "xcode-select", "codesign", "actool", "ibtool", "xcstringstool", "plutil", "mdfind", "sw_vers", "lipo", "otool", "dsymutil", "security", "momc", "mapc", "metal", "ditto", "hdiutil"}


def pinned_set(run):
    """Host tools pinned by host-tools.json (written by cells.sh), plus the helper trees their drivers start (gcc cc1 and
    collect2, git-core, the Go tool directory). Returns (exact real paths, prefixes)."""
    f = f"{run}/host-tools.json"
    if not os.path.exists(f): return set(), []
    tools = json.load(open(f))["tools"]; exact = set(); pre = []
    for n, v in tools.items():
        if v["source"] != "host": continue
        exact |= {v["path"], v["real"]}
        if n in ("gcc", "g++", "cc", "c++"): pre.append("/usr/lib/gcc/")
        if n == "git": pre.append("/usr/lib/git-core/")
    return exact, sorted(set(pre))


def classify(path, roots, pinned=(set(), [])):
    if not path.startswith("/"): return "run-built"  # ./configure, tools/*.sh: scripts of the unpacked sources
    if path in pinned[0] or os.path.realpath(path) in pinned[0] or any(path.startswith(p) for p in pinned[1]): return "host-pinned"
    for label, root in roots:
        if root and path.startswith(root):
            return label
    b = os.path.basename(path)
    if b in REMOTE: return "host-remote-capable"
    if b in HARNESS or b.startswith("python3"): return "harness"
    return "host-other"


OPEN = re.compile(r'^\d+\s+openat\([^,]+, "(/[^"]*)", [^)]*\) = (\d+)')
UNF = re.compile(r'^(\d+)\s+openat\([^,]+, "([^"]*)", .*<unfinished \.\.\.>$')  # strace -f splits an open another thread interrupts (2.INIX-211)
RES = re.compile(r'^(\d+)\s+<\.\.\. openat resumed>.*\)\s+= (-?\d+)')
# Reads that are the build host's own: system libraries, headers, crt files and config. Everything under the run, the
# downloads, the iNIX data folder, the home directory and the kernel pseudo file systems is excluded.
PSEUDO = ("/proc/", "/sys/", "/dev/", "/run/")


def host_read(path, inside):
    return not path.startswith(PSEUDO) and not any(path.startswith(r) for r in inside)


def host_read_bucket(path):
    if path.startswith("/usr/include/") or path.startswith("/usr/lib/clang/"): return "headers"
    b = os.path.basename(path)
    if re.search(r"(^crt.*\.o$|\.so(\.[0-9]+)*$|\.a$|\.o$)", b) or "/gcc/" in path: return "libraries"
    if path.startswith("/etc/"): return "config"
    if path.startswith(("/usr/bin/", "/usr/lib/", "/usr/libexec/", "/usr/share/", "/bin/", "/usr/sbin/", "/sbin/")) or path.startswith("/lib/"): return "tools_and_data"
    return "other"


def scan(run, home, dl, out_dir=None, hash_reads=True):
    canon = open(f"{run}/canon.txt").read().strip() if os.path.exists(f"{run}/canon.txt") else run
    roots = [("manifest:swift-6.4.1", f"{dl}/swift-6.4.1/"), ("manifest:llvm-23.1.3", f"{dl}/llvm-23.1.3/"), ("manifest:xtool-1.22.2", f"{dl}/xtool-1.22.2/"), ("manifest:go-1.26.5", f"{dl}/go-1.26.5/"),
             ("manifest:swift-sdk-bundle", f"{home}/.swiftpm/swift-sdks/darwin.artifactbundle/"), ("manifest:patched-swift-build", f"{os.path.dirname(dl)}/toolchains/swift-build-patched/"),
             ("run-built", run + "/"), ("run-built", (open(f"{run}/canon.txt").read().strip() + "/") if os.path.exists(f"{run}/canon.txt") else run + "/"), ("manifest:osxcross", f"{dl}/osxcross-27d21e4/")]
    pins = pinned_set(run)
    execs = collections.Counter(); cls = {}; failed_apple = collections.Counter(); inet = []; loop = []; socks = []; unix = collections.Counter(); cell = "(harness)"
    percell = collections.defaultdict(lambda: {"inet_attempts": 0, "host_other": collections.Counter()})
    inside = [run + "/", canon + "/", dl + "/", os.path.dirname(dl) + "/", home + "/"]
    reads = collections.Counter(); pid_exec = {}; tool_libs = collections.defaultdict(set)  # tool_libs: manifest class -> host libraries opened by its binaries (2.INIX-212)
    pend = {}
    for line in open(f"{run}/strace.log", errors="replace"):
        mo = UNF.match(line)
        if mo: pend[mo.group(1)] = mo.group(2); continue
        mo = RES.match(line)
        if mo:
            p = pend.pop(mo.group(1), "")
            if p.startswith("/") and int(mo.group(2)) >= 0: line = f'{mo.group(1)} openat(AT_FDCWD, "{p}", O_RDONLY) = {mo.group(2)}'
            else: continue
        mo = OPEN.match(line)
        if mo:
            if host_read(mo.group(1), inside):
                reads[os.path.normpath(mo.group(1))] += 1
                c = pid_exec.get(line.split()[0])
                if c and c.startswith("manifest:") and host_read_bucket(mo.group(1)) == "libraries": tool_libs[c].add(os.path.normpath(mo.group(1)))
            continue
        mf = FAILED.match(line)
        if mf and os.path.basename(mf.group(1)) in APPLE_NAMES | REMOTE: failed_apple[mf.group(1)] += 1
        m = EX.match(line.rstrip("\n"))
        if m:
            p = m.group(2); execs[p] += 1; cls[p] = classify(p, roots, pins); pid_exec[m.group(1)] = cls[p]
            mm = re.search(r'"INIX_CELL=([^"]+)"', m.group(3))
            if mm: cell = mm.group(1)
            elif cls[p] in ("host-other", "host-remote-capable"): percell[cell]["host_other"][os.path.basename(p)] += 1
            continue
        if "AF_INET" in line:
            if "socket(" in line: socks.append(line.strip()[:200])
            elif re.search(r'inet_addr\("127\.|inet_pton\(AF_INET6, "::1"', line): loop.append(line.strip()[:200])
            else: inet.append(f"[{cell}] " + line.strip()[:200]); percell[cell]["inet_attempts"] += 1
        m = re.search(r'connect\(\d+, \{sa_family=AF_UNIX, sun_path="([^"]*)"', line)
        if m: unix[m.group(1)] += 1
    by = collections.defaultdict(dict)
    for p, n in sorted(execs.items()): by[cls[p]][p.replace(home, "$HOME").replace(dl, "$DOWNLOADS").replace(run, "$RUN").replace(canon, "$RUN")] = n
    flagged = {k: v for k, v in by.items() if k in ("host-other", "host-remote-capable")}
    # remote-capable names are reported whatever their class: a built-from-source wrapper (OSXCross xcrun) is still worth a line.
    remote_named = {p.replace(home, "$HOME").replace(dl, "$DOWNLOADS").replace(run, "$RUN").replace(canon, "$RUN"): {"class": cls[p], "count": n} for p, n in execs.items() if os.path.basename(p) in REMOTE}
    pinned_sha = {}
    for p in sorted(execs):
        if cls[p] == "host-pinned" and hash_reads and os.path.isfile(p): pinned_sha[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    hr = collections.defaultdict(dict)
    for p, n in sorted(reads.items()):
        h = ""
        if hash_reads and host_read_bucket(p) in ("headers", "libraries") and os.path.isfile(p):
            try: h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            except OSError: pass
        hr[host_read_bucket(p)][p] = {"opens": n, "sha256": h} if h else {"opens": n}
    return {"host_pinned_exec_sha256": pinned_sha, "host_reads": {k: v for k, v in hr.items()}, "host_reads_distinct": {k: len(v) for k, v in hr.items()}, "host_libraries_by_manifest_tool": {k: sorted(v) for k, v in sorted(tool_libs.items())}, "run": os.path.basename(run), "exec_total": sum(execs.values()), "exec_distinct": len(execs), "exec_by_class": {k: dict(v) for k, v in by.items()},
            "failed_exec_attempts_apple_or_remote_tools": dict(failed_apple), "flagged_host_executables": flagged, "remote_capable_names_exec": remote_named, "network_inet_attempts": inet, "inet_sockets_created_no_traffic": len(socks), "loopback_inet_connections": len(loop), "network_inet_attempt_count": len(inet),
            "per_cell": {c: {"inet_attempts": v["inet_attempts"], "host_other_basenames": dict(v["host_other"])} for c, v in percell.items()},
            "unix_socket_connects": {k.replace(home, "$HOME"): v for k, v in unix.items()}}


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        open(f"{t}/strace.log", "w").write(
            '1 execve("/dl/swift-6.4.1/usr/bin/swiftc", ["swiftc"], 0x0 /* 1 var */) = 0\n2 execve("/usr/bin/ssh", ["ssh"], 0x0 /* 1 var */) = 0\n'
            '3 execve("/usr/bin/ld", ["ld"], 0x0 /* 1 var */) = 0\n4 execve("/usr/bin/bash", ["bash"], 0x0 /* 1 var */) = -1 ENOENT\n'
            '5 socket(AF_INET, SOCK_DGRAM, IPPROTO_IP) = 5\n5 connect(5, {sa_family=AF_INET, sin_port=htons(53), sin_addr=inet_addr("10.0.0.1")}, 16) = -1 ENETUNREACH\n'
            '6 connect(3, {sa_family=AF_UNIX, sun_path="/dev/log"}, 110) = 0\n'
            '1 openat(AT_FDCWD, "/usr/lib/libstdc++.so.6", O_RDONLY) = 3\n9 openat(AT_FDCWD, "/usr/include/split.h", O_RDONLY <unfinished ...>\n9 <... openat resumed>)           = 3\n9 openat(3, "rel.h", O_RDONLY <unfinished ...>\n9 <... openat resumed>)           = -1 ENOENT (No such file or directory)\n9 <... openat resumed>)           = 4\n'
            '8 openat(AT_FDCWD, "/usr/include/stdio.h", O_RDONLY) = 3\n8 openat(AT_FDCWD, "/usr/lib/crt1.o", O_RDONLY|O_CLOEXEC) = 4\n8 openat(AT_FDCWD, "/etc/passwd", O_RDONLY) = 5\n'
            '8 openat(AT_FDCWD, "/dl/swift-6.4.1/x.h", O_RDONLY) = 6\n8 openat(AT_FDCWD, "/proc/self/maps", O_RDONLY) = 7\n8 openat(AT_FDCWD, "/usr/include/none.h", O_RDONLY) = -1 ENOENT\n'
            '7 execve("/usr/bin/xcrun", ["xcrun"], 0x0 /* 1 var */) = -1 ENOENT (No such file or directory)\n')
        r = scan(t, "/home/x", "/dl", hash_reads=False)
    assert r["exec_by_class"]["manifest:swift-6.4.1"] == {"$DOWNLOADS/swift-6.4.1/usr/bin/swiftc": 1}, r
    assert set(r["flagged_host_executables"]) == {"host-remote-capable", "host-other"} and "/usr/bin/ssh" in r["flagged_host_executables"]["host-remote-capable"]
    assert r["failed_exec_attempts_apple_or_remote_tools"] == {"/usr/bin/xcrun": 1}, r
    assert r["network_inet_attempt_count"] == 1 and r["inet_sockets_created_no_traffic"] == 1 and r["unix_socket_connects"] == {"/dev/log": 1}
    assert r["host_reads_distinct"] == {"libraries": 2, "headers": 2, "config": 1}, r["host_reads_distinct"]
    assert r["host_libraries_by_manifest_tool"] == {"manifest:swift-6.4.1": ["/usr/lib/libstdc++.so.6"]}, r["host_libraries_by_manifest_tool"]
    print("scan_strace self-test ok")


if __name__ == "__main__":
    if "--self-test" in sys.argv: self_test(); sys.exit(0)
    ap = argparse.ArgumentParser(); ap.add_argument("run"); ap.add_argument("--home", default=os.path.expanduser("~"))
    ap.add_argument("--downloads", default=os.environ.get("INIX_DOWNLOADS", os.path.expanduser("~/.inix/downloads"))); ap.add_argument("--out")
    a = ap.parse_args(); r = scan(os.path.abspath(a.run), a.home, a.downloads)
    if a.out: json.dump(r, open(a.out, "w"), indent=1)
    print(json.dumps({k: (v if not isinstance(v, dict) else {c: len(x) if isinstance(x, dict) else x for c, x in v.items()}) for k, v in r.items() if k != "network_inet_attempts"}, indent=1))
    print("inet attempts:", r["network_inet_attempt_count"])
