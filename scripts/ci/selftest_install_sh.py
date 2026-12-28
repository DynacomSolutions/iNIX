#!/usr/bin/env python3
"""Self-test for scripts/install.sh using a local HTTP server (no network required).

Covers:
  1. Happy path (latest download, SHA256SUMS verification, install, `inix version`).
  2. Bad-checksum rejection (installer fails and leaves destination clean).
  3. INIX_VERSION pinning (both `1.2.3` and `v1.2.3` request /download/v1.2.3/...).
  4. Unsupported architecture and unsupported OS error handling.
"""

import hashlib
import http.server
import io
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
INSTALL_SH = os.path.join(REPO, "scripts", "install.sh")

fails = []


def check(name, ok, why=""):
    if not ok:
        fails.append(name)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else ": " + why))


def host_platform():
    sys_name = platform.system()
    mach = platform.machine()
    os_name = "linux" if sys_name == "Linux" else "darwin" if sys_name == "Darwin" else sys_name.lower()
    arch_name = "amd64" if mach in ("x86_64", "amd64") else "arm64" if mach in ("aarch64", "arm64") else mach
    return os_name, arch_name


def make_tarball(version_str):
    script = f"#!/bin/sh\necho 'inix {version_str} (commit deadbeef, built 2026-01-01T00:00:00Z)'\n".encode("utf-8")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo(name="inix")
        info.size = len(script)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(script))
    return buf.getvalue()


def start_server(routes):
    requests_seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requests_seen.append(self.path)
            payload = routes.get(self.path)
            if payload is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port, requests_seen


def run_installer(env_extra, path_prefix=None):
    env = dict(os.environ)
    for k in ("INIX_VERSION", "INIX_INSTALL_DIR", "INIX_RELEASE_BASE_URL"):
        env.pop(k, None)
    env.update(env_extra)
    if path_prefix:
        env["PATH"] = path_prefix + ":" + env.get("PATH", "")
    r = subprocess.run(["sh", INSTALL_SH], env=env, capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout, r.stderr


def make_fake_uname(directory, os_out, arch_out):
    os.makedirs(directory, exist_ok=True)
    p = os.path.join(directory, "uname")
    with open(p, "w", encoding="utf-8") as f:
        f.write(
            "#!/bin/sh\n"
            'case "$1" in\n'
            f'  -s) echo "{os_out}" ;;\n'
            f'  -m) echo "{arch_out}" ;;\n'
            '  *)  echo "unknown" ;;\n'
            "esac\n"
        )
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main():
    os_name, arch_name = host_platform()
    asset = f"inix-{os_name}-{arch_name}.tar.gz"

    latest_tar = make_tarball("v0.9.0")
    latest_sha = hashlib.sha256(latest_tar).hexdigest()

    pinned_tar = make_tarball("v1.2.3")
    pinned_sha = hashlib.sha256(pinned_tar).hexdigest()

    routes = {
        f"/releases/latest/download/{asset}": latest_tar,
        "/releases/latest/download/SHA256SUMS": f"{latest_sha}  {asset}\n".encode("utf-8"),
        f"/releases/download/v1.2.3/{asset}": pinned_tar,
        "/releases/download/v1.2.3/SHA256SUMS": f"{pinned_sha}  {asset}\n".encode("utf-8"),
        f"/bad/latest/download/{asset}": latest_tar,
        "/bad/latest/download/SHA256SUMS": f"{'0' * 64}  {asset}\n".encode("utf-8"),
    }

    for target in ("linux-arm64", "linux-amd64", "darwin-arm64"):
        name = f"inix-{target}.tar.gz"
        if name != asset:
            routes[f"/releases/latest/download/{name}"] = latest_tar
            routes["/releases/latest/download/SHA256SUMS"] += f"{latest_sha}  {name}\n".encode()

    srv, port, seen = start_server(routes)
    tmp = tempfile.mkdtemp(prefix="selftest-install-sh.")
    try:
        base_ok = f"http://127.0.0.1:{port}/releases"
        base_bad = f"http://127.0.0.1:{port}/bad"

        # 1. Happy path (latest)
        dest1 = os.path.join(tmp, "bin1")
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_ok,
            "INIX_INSTALL_DIR": dest1,
        })
        installed1 = os.path.join(dest1, "inix")
        check(
            "happy path (latest)",
            rc == 0 and os.path.isfile(installed1) and os.access(installed1, os.X_OK) and "inix v0.9.0" in out,
            f"rc={rc} out={out!r} err={err!r}",
        )

        # 2. Bad checksum rejection
        dest2 = os.path.join(tmp, "bin2")
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_bad,
            "INIX_INSTALL_DIR": dest2,
        })
        check(
            "bad checksum rejected",
            rc != 0 and "checksum mismatch" in err and not os.path.exists(os.path.join(dest2, "inix")),
            f"rc={rc} out={out!r} err={err!r}",
        )

        # 3a. INIX_VERSION pinning without leading v
        dest3 = os.path.join(tmp, "bin3")
        seen.clear()
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_ok,
            "INIX_VERSION": "1.2.3",
            "INIX_INSTALL_DIR": dest3,
        })
        check(
            "INIX_VERSION=1.2.3 pinning",
            rc == 0 and "inix v1.2.3" in out and f"/releases/download/v1.2.3/{asset}" in seen,
            f"rc={rc} out={out!r} err={err!r} seen={seen!r}",
        )

        # 3b. INIX_VERSION pinning with leading v
        dest3b = os.path.join(tmp, "bin3b")
        seen.clear()
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_ok,
            "INIX_VERSION": "v1.2.3",
            "INIX_INSTALL_DIR": dest3b,
        })
        check(
            "INIX_VERSION=v1.2.3 pinning",
            rc == 0 and "inix v1.2.3" in out and f"/releases/download/v1.2.3/{asset}" in seen,
            f"rc={rc} out={out!r} err={err!r} seen={seen!r}",
        )

        # mo-v3vqcw: a plain HTTP mirror is refused unless it is on this host, and a signal stops the installer and removes its folder
        rc, out, err = run_installer({"INIX_RELEASE_BASE_URL": "http://mirror.example/releases", "INIX_INSTALL_DIR": os.path.join(tmp, "binh")})
        check("plain HTTP mirror refused", rc != 0 and "must start with https://" in err, f"rc={rc} err={err!r}")
        for url in ("http://localhost:1@mirror.example/releases", "http://127.0.0.1:@mirror.example/releases", "http://localhost:/releases"):
            rc, out, err = run_installer({"INIX_RELEASE_BASE_URL": url, "INIX_INSTALL_DIR": os.path.join(tmp, "binu")})
            check(f"no valid port: {url}", rc != 0 and "has no valid port" in err, f"rc={rc} err={err!r}")

        # wget follows a redirect to any scheme, so the installer reads its headers (a system with no curl, and a stand-in for wget)
        only = os.path.join(tmp, "only-wget")
        os.makedirs(only)
        for tool in ("sh", "uname", "mktemp", "rm", "tar", "gzip", "sha256sum", "shasum", "awk", "grep", "sed", "tr", "head", "cat", "mkdir", "cp", "chmod", "mv", "dirname", "basename"):
            if shutil.which(tool):
                os.symlink(shutil.which(tool), os.path.join(only, tool))
        files = os.path.join(tmp, "files")
        os.makedirs(files)
        for name in (asset, "SHA256SUMS"):
            with open(os.path.join(files, name), "wb") as f:
                f.write(routes[f"/releases/latest/download/{name}"])
        with open(os.path.join(only, "wget"), "w", encoding="utf-8") as f:
            f.write('#!/bin/sh\n[ "$1 $2" = "-S -O" ] || exit 2\nprintf \'  HTTP/1.1 302 Found\\n  Location: %s\\nLocation: %s [following]\\n  HTTP/1.1 200 OK\\n\' "$HOP" "$HOP" >&2\ncp "$FILES/${4##*/}" "$3"\n')
        os.chmod(os.path.join(only, "wget"), 0o755)
        for hop, good in (("https://cdn.example/x", True), ("/x", True), ("http://cdn.example/x", False), ("HTTP://cdn.example/x", False), ("ftp://cdn.example/x", False)):
            dest = os.path.join(tmp, "binw" + re.sub(r"\W", "", hop))
            rc, out, err = run_installer({"PATH": only, "HOP": hop, "FILES": files, "INIX_RELEASE_BASE_URL": "https://mirror.example/releases", "INIX_INSTALL_DIR": dest})
            ok = rc == 0 and "inix v0.9.0" in out if good else rc != 0 and "leaves HTTPS" in err and not os.path.exists(os.path.join(dest, "inix"))
            check(f"wget redirect to {hop}", ok, f"rc={rc} out={out!r} err={err!r}")

        # a wget that does not show every hop is refused: wget2 prints nothing here, or leaves out the Location of a redirect
        for why, log, good in (("no headers", "", False), ("a redirect with no Location", "  HTTP/1.1 302 Found\\n  HTTP/1.1 200 OK\\n", False), ("no final answer", "  HTTP/1.1 302 Found\\n  Location: https://c.example/\\n", False),
                               ("no redirect", "  HTTP/1.1 200 OK\\n", True)):
            with open(os.path.join(only, "wget"), "w", encoding="utf-8") as f:
                f.write(f'#!/bin/sh\nprintf \'{log}\' >&2\ncp "$FILES/${{4##*/}}" "$3"\n')
            dest = os.path.join(tmp, "binv" + re.sub(r"\W", "", why))
            rc, out, err = run_installer({"PATH": only, "FILES": files, "INIX_RELEASE_BASE_URL": "https://mirror.example/releases", "INIX_INSTALL_DIR": dest})
            ok = rc == 0 if good else rc != 0 and "does not show its redirects" in err and not os.path.exists(os.path.join(dest, "inix"))
            check(f"wget shows {why}", ok, f"rc={rc} out={out!r} err={err!r}")

        slow = os.path.join(tmp, "slow")
        os.makedirs(slow)
        with open(os.path.join(slow, "curl"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nkill -TERM $PPID\nexit 0\n")
        os.chmod(os.path.join(slow, "curl"), 0o755)
        work = os.path.join(tmp, "work")
        os.makedirs(work)
        rc, out, err = run_installer({"INIX_RELEASE_BASE_URL": base_ok, "INIX_INSTALL_DIR": os.path.join(tmp, "bint"), "TMPDIR": work}, path_prefix=slow)
        check("a signal stops the installer", rc == 143 and "Installed" not in err and os.listdir(work) == [], f"rc={rc} err={err!r} left={os.listdir(work)}")

        # 4a. Unsupported architecture error
        fake_arch = os.path.join(tmp, "fake-arch")
        make_fake_uname(fake_arch, "Linux", "riscv64")
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_ok,
            "INIX_INSTALL_DIR": os.path.join(tmp, "bin4a"),
        }, path_prefix=fake_arch)
        check(
            "unsupported arch rejected",
            rc != 0 and "unsupported architecture: riscv64" in err,
            f"rc={rc} out={out!r} err={err!r}",
        )

        for system, machine, target in (("Linux", "aarch64", "linux-arm64"), ("Linux", "arm64", "linux-arm64"),
                                        ("Linux", "x86_64", "linux-amd64"), ("Darwin", "arm64", "darwin-arm64")):
            fake = os.path.join(tmp, f"fake-{system}-{machine}")
            make_fake_uname(fake, system, machine)
            seen.clear()
            rc, out, err = run_installer({
                "INIX_RELEASE_BASE_URL": base_ok,
                "INIX_INSTALL_DIR": os.path.join(tmp, f"bin-{system}-{machine}"),
            }, path_prefix=fake)
            check(f"select {system}/{machine}", rc == 0 and
                  f"/releases/latest/download/inix-{target}.tar.gz" in seen,
                  f"rc={rc} err={err!r} seen={seen!r}")

        # 4b. Unsupported OS/arch combination (darwin/amd64)
        fake_combo = os.path.join(tmp, "fake-combo")
        make_fake_uname(fake_combo, "Darwin", "x86_64")
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_ok,
            "INIX_INSTALL_DIR": os.path.join(tmp, "bin4b"),
        }, path_prefix=fake_combo)
        check(
            "unsupported platform combo rejected",
            rc != 0 and "unsupported platform: darwin/amd64" in err,
            f"rc={rc} out={out!r} err={err!r}",
        )

        # 4c. Unsupported OS error
        fake_os = os.path.join(tmp, "fake-os")
        make_fake_uname(fake_os, "FreeBSD", "x86_64")
        rc, out, err = run_installer({
            "INIX_RELEASE_BASE_URL": base_ok,
            "INIX_INSTALL_DIR": os.path.join(tmp, "bin4c"),
        }, path_prefix=fake_os)
        check(
            "unsupported OS rejected",
            rc != 0 and "unsupported operating system: FreeBSD" in err,
            f"rc={rc} out={out!r} err={err!r}",
        )
    finally:
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    if fails:
        print(f"FAILED: {len(fails)} case(s): {', '.join(fails)}", file=sys.stderr)
        sys.exit(1)
    print("All install.sh self-tests passed.")


if __name__ == "__main__":
    main()
