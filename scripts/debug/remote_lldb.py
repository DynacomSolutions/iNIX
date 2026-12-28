#!/usr/bin/env python3
"""Bridge an Apple device debugserver to a host LLDB session.

The device side is intentionally delegated to the installed
``pymobiledevice3`` package.  This module owns the safety boundary around it.
Only loopback listeners are accepted, identifiers are checked before a process
starts, and every child/socket is closed when LLDB exits.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Sequence


# Accepts:
# - legacy 40-hex UDIDs (e.g. 0123456789abcdef0123456789abcdef01234567)
# - modern Apple Silicon 8-16 hex UDIDs (e.g. 00008101-000A1B2C3D4E001E)
# - standard UUIDs (8-4-4-4-12)
UDID_RE = re.compile(
    r"^(?:[0-9a-fA-F]{40}"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{16}"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
)
BUNDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)+$")
RSD_HOST_RE = re.compile(r"^[A-Za-z0-9._:%-]+$")
HOST = "127.0.0.1"
PLATFORMS = {
    "ios": "remote-ios",
    "tvos": "remote-tvos",
    "watchos": "remote-watchos",
    "visionos": "remote-xros",
}


def validate_udid(value: str) -> str:
    if not UDID_RE.fullmatch(value):
        raise ValueError("UDID must be 40 hex chars, 8-16 Apple Silicon hex, or a UUID")
    return value


def validate_bundle_id(value: str) -> str:
    if not BUNDLE_RE.fullmatch(value):
        raise ValueError("bundle ID must contain dot-separated identifier components")
    return value


def validate_port(value: int, *, allow_zero: bool = False) -> int:
    if value == 0 and allow_zero:
        return value
    if not 1 <= value <= 65535:
        raise ValueError("port must be between 1 and 65535")
    return value


def parse_rsd_address(value: str) -> tuple[str, int]:
    """Parse an RSD ``host:port`` or ``[ipv6]:port`` string."""

    if value.startswith("["):
        end = value.find("]")
        if end == -1 or end + 1 >= len(value) or value[end + 1] != ":":
            raise ValueError("--rsd-address must be host:port or [ipv6]:port")
        host = value[1:end]
        port_text = value[end + 2 :]
    else:
        host, sep, port_text = value.rpartition(":")
        if not sep:
            raise ValueError("--rsd-address must be host:port or [ipv6]:port")
    if not host or not RSD_HOST_RE.fullmatch(host):
        raise ValueError("RSD host contains invalid characters")
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ValueError("RSD port must be an integer") from exc
    validate_port(port)
    return host, port


@dataclass(frozen=True)
class DebugConfig:
    udid: str
    bundle_id: str
    platform: str = "ios"
    port: int = 0
    rsd_address: str = ""
    network: bool = False
    remote_host: str = ""
    remote_port: int = 0
    pymobiledevice3: str = ""
    lldb: str = "lldb"
    executable: str = ""
    pid: int = 0
    process_name: str = ""
    remote_path: str = ""
    startup_timeout: float = 10.0


def build_pymobiledevice_command(config: DebugConfig, port: int) -> list[str]:
    """Return the isolated pmd3 command used for USB, Wi-Fi or RSD transport."""

    validate_port(port)
    if config.pymobiledevice3:
        command = shlex.split(config.pymobiledevice3)
        if not command:
            raise ValueError("--pymobiledevice3 command is empty")
    else:
        command = [sys.executable, "-I", "-m", "pymobiledevice3"]
    command += ["developer", "debugserver", "start-server", "--local-port", str(port)]
    if config.rsd_address:
        rsd_host, rsd_port = parse_rsd_address(config.rsd_address)
        command += ["--rsd", rsd_host, str(rsd_port)]
    else:
        validate_udid(config.udid)
        command += ["--udid", config.udid]
    return command


def lldb_commands(
    platform: str,
    port: int,
    *,
    bundle_id: str = "",
    pid: int = 0,
    process_name: str = "",
    executable: str = "",
    remote_path: str = "",
) -> list[str]:
    platform_name = PLATFORMS.get(platform.lower())
    if not platform_name:
        raise ValueError("platform must be ios, tvos, watchos, or visionos")
    validate_port(port)
    if remote_path and ("\x00" in remote_path or "\n" in remote_path or "\r" in remote_path):
        raise ValueError("--remote-path contains invalid control characters")
    commands = [f"platform select {platform_name}"]
    if executable:
        commands.append(f"target create {shlex.quote(executable)}")
        if remote_path:
            commands.append(
                f"script lldb.target.module[0].SetPlatformFileSpec(lldb.SBFileSpec({remote_path!r}, False))"
            )
    commands.append("script lldb.debugger.SetAsync(True)")
    commands.append(f"process connect connect://{HOST}:{port}")
    commands.append("script lldb.debugger.SetAsync(False)")
    if pid:
        if pid < 1:
            raise ValueError("--pid must be a positive integer")
        commands.append(f"process attach --pid {pid}")
    elif process_name:
        commands.append(f"process attach --name {shlex.quote(process_name)} --waitfor --include-existing")
    return commands


def _restore_sigint() -> None:
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def _terminate_tunnel(tunnel: subprocess.Popen) -> None:
    if tunnel.poll() is not None:
        return
    try:
        os.killpg(tunnel.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        try:
            tunnel.terminate()
        except OSError:
            return
    try:
        tunnel.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(tunnel.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                tunnel.kill()
            except OSError:
                return
        tunnel.wait()


class LoopbackForwarder:
    """Forward one gdb-remote connection between loopback and a device tunnel."""

    def __init__(self, remote_host: str, remote_port: int, local_port: int = 0):
        if remote_host not in {HOST, "localhost", "::1"}:
            raise ValueError("remote host must be loopback")
        validate_port(remote_port)
        validate_port(local_port, allow_zero=True)
        self.remote_host = remote_host
        self.remote_port = remote_port
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind((HOST, local_port))
        self._listener.listen(1)
        self.local_port = self._listener.getsockname()[1]
        self.last_client_timeout: float | None = -1.0
        self.last_remote_timeout: float | None = -1.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, name="inix-debug-forward", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _copy(self, source: socket.socket, target: socket.socket) -> None:
        try:
            while not self._stop.is_set():
                data = source.recv(64 * 1024)
                if not data:
                    break
                target.sendall(data)
        except OSError:
            pass
        finally:
            try:
                target.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _serve(self) -> None:
        try:
            client, _ = self._listener.accept()
            client.settimeout(None)
            self.last_client_timeout = client.gettimeout()
            with client:
                remote = socket.create_connection((self.remote_host, self.remote_port), timeout=10)
                remote.settimeout(None)
                self.last_remote_timeout = remote.gettimeout()
                with remote:
                    a = threading.Thread(target=self._copy, args=(client, remote), daemon=True)
                    b = threading.Thread(target=self._copy, args=(remote, client), daemon=True)
                    a.start()
                    b.start()
                    a.join()
                    b.join()
        except OSError:
            return

    def close(self) -> None:
        self._stop.set()
        try:
            self._listener.close()
        except OSError:
            pass
        if self._thread.is_alive():
            self._thread.join(timeout=1)


def _wait_for_tunnel(proc: subprocess.Popen, port: int, timeout: float = 10.0, interval: float = 0.05) -> None:
    """Poll until the tunnel listens on loopback or exits early."""

    if timeout <= 0:
        raise ValueError("startup timeout must be positive")
    deadline = time.monotonic() + timeout
    while True:
        rc = proc.poll()
        if rc is not None:
            raise RuntimeError(f"pymobiledevice3 exited with {rc}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            with socket.create_connection((HOST, port), timeout=min(0.2, remaining)):
                return
        except OSError:
            sleep_for = min(interval, max(0.0, deadline - time.monotonic()))
            if sleep_for > 0:
                time.sleep(sleep_for)
    rc = proc.poll()
    if rc is not None:
        raise RuntimeError(f"pymobiledevice3 exited with {rc}")
    raise RuntimeError(f"pymobiledevice3 did not listen on {HOST}:{port} within {timeout:g}s")


def run_debug(config: DebugConfig, *, stdin=None, stdout=None, stderr=None) -> int:
    validate_udid(config.udid)
    validate_bundle_id(config.bundle_id)
    validate_port(config.port, allow_zero=True)
    if config.pid < 0:
        raise ValueError("--pid must be a positive integer")
    if config.remote_port and not config.remote_host:
        raise ValueError("--remote-port requires --remote-host")
    if config.remote_host:
        validate_port(config.remote_port)
        forwarder = LoopbackForwarder(config.remote_host, config.remote_port, config.port)
        forwarder.start()
        port = forwarder.local_port
        tunnel = None
    else:
        forwarder = None
        port = config.port or _free_port()
        tunnel = subprocess.Popen(
            build_pymobiledevice_command(config, port),
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
        )
    prev_handlers: dict[int, object] = {}

    def _on_term(signum: int, _frame: object) -> None:
        if tunnel is not None:
            _terminate_tunnel(tunnel)
        raise SystemExit(128 + signum)

    for sig in (signal.SIGHUP, signal.SIGTERM):
        if hasattr(signal, sig.name):
            prev_handlers[sig] = signal.signal(sig, _on_term)
    try:
        if tunnel is not None:
            _wait_for_tunnel(tunnel, port, timeout=config.startup_timeout)
        commands = lldb_commands(
            config.platform,
            port,
            bundle_id=config.bundle_id,
            pid=config.pid,
            process_name=config.process_name,
            executable=config.executable,
            remote_path=config.remote_path,
        )
        args = [config.lldb]
        for command in commands:
            args += ["-o", command]
        prev_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            lldb = subprocess.run(
                args,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                check=False,
                preexec_fn=_restore_sigint,
            )
        finally:
            signal.signal(signal.SIGINT, prev_sigint)
        if tunnel is not None:
            tunnel_rc = tunnel.poll()
            if tunnel_rc is not None and tunnel_rc != 0 and lldb.returncode == 0:
                raise RuntimeError(f"pymobiledevice3 exited with {tunnel_rc}")
        return lldb.returncode
    finally:
        for sig, handler in prev_handlers.items():
            signal.signal(sig, handler)
        if tunnel is not None:
            _terminate_tunnel(tunnel)
        if forwarder:
            forwarder.close()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _packet(payload: bytes) -> bytes:
    checksum = sum(payload) % 256
    return b"$" + payload + (b"#%02x" % checksum)


def self_test() -> None:
    import tempfile

    # UDID validation: 40-hex legacy, modern Apple Silicon 8-16 hex, standard UUID
    valid_udids = (
        "0123456789abcdef0123456789abcdef01234567",
        "00008101-000A1B2C3D4E001E",
        "12345678-1234-1234-1234-123456789abc",
    )
    for valid in valid_udids:
        assert validate_udid(valid) == valid, valid
    for invalid_udid in ("", "0123456789abcdef", "00008101-000A1B2C3D4E001", "not-a-udid", "../bad"):
        try:
            validate_udid(invalid_udid)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for UDID {invalid_udid!r}")

    assert validate_bundle_id("dev.inix.Sample-App")
    for invalid in ("", "hello world", "../bad"):
        try:
            validate_bundle_id(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(invalid)

    # Reject --remote-port without --remote-host
    try:
        run_debug(DebugConfig("00008101-000A1B2C3D4E001E", "dev.inix.App", remote_port=12345))
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for --remote-port without --remote-host")

    # pymobiledevice3 real command construction: RSD vs USB
    rsd_config = DebugConfig("00008101-000A1B2C3D4E001E", "dev.inix.App", rsd_address="127.0.0.1:58782")
    rsd_cmd = build_pymobiledevice_command(rsd_config, 12345)
    assert rsd_cmd == [
        sys.executable, "-I", "-m", "pymobiledevice3",
        "developer", "debugserver", "start-server",
        "--local-port", "12345",
        "--rsd", "127.0.0.1", "58782",
    ], rsd_cmd
    usb_config = DebugConfig("00008101-000A1B2C3D4E001E", "dev.inix.App")
    usb_cmd = build_pymobiledevice_command(usb_config, 12345)
    assert usb_cmd == [
        sys.executable, "-I", "-m", "pymobiledevice3",
        "developer", "debugserver", "start-server",
        "--local-port", "12345",
        "--udid", "00008101-000A1B2C3D4E001E",
    ], usb_cmd
    assert parse_rsd_address("[::1]:58782") == ("::1", 58782)

    # LLDB commands: SetAsync(True) -> process connect -> SetAsync(False),
    # visionOS -> remote-xros, --waitfor --include-existing on --process-name,
    # never misuse bundle_id as process attach --name.
    assert lldb_commands("ios", 12345) == [
        "platform select remote-ios",
        "script lldb.debugger.SetAsync(True)",
        "process connect connect://127.0.0.1:12345",
        "script lldb.debugger.SetAsync(False)",
    ]
    assert lldb_commands("ios", 12345, bundle_id="dev.inix.App") == [
        "platform select remote-ios",
        "script lldb.debugger.SetAsync(True)",
        "process connect connect://127.0.0.1:12345",
        "script lldb.debugger.SetAsync(False)",
    ]
    assert lldb_commands("visionos", 12345, pid=42) == [
        "platform select remote-xros",
        "script lldb.debugger.SetAsync(True)",
        "process connect connect://127.0.0.1:12345",
        "script lldb.debugger.SetAsync(False)",
        "process attach --pid 42",
    ]
    assert lldb_commands("ios", 12345, process_name="MyApp") == [
        "platform select remote-ios",
        "script lldb.debugger.SetAsync(True)",
        "process connect connect://127.0.0.1:12345",
        "script lldb.debugger.SetAsync(False)",
        "process attach --name MyApp --waitfor --include-existing",
    ]
    assert lldb_commands("tvos", 12345, executable="/path/to/My App.app", remote_path="/var/containers/Bundle/My App.app") == [
        "platform select remote-tvos",
        "target create '/path/to/My App.app'",
        "script lldb.target.module[0].SetPlatformFileSpec(lldb.SBFileSpec('/var/containers/Bundle/My App.app', False))",
        "script lldb.debugger.SetAsync(True)",
        "process connect connect://127.0.0.1:12345",
        "script lldb.debugger.SetAsync(False)",
    ]

    # Forwarder handshake and timeout cleared after connect
    ready = threading.Event()
    received: list[bytes] = []
    remote = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    remote.bind((HOST, 0))
    remote.listen(1)
    remote_port = remote.getsockname()[1]

    def fake_debugserver() -> None:
        conn, _ = remote.accept()
        with conn:
            ready.set()
            received.append(conn.recv(128))
            conn.sendall(_packet(b"OK"))

    thread = threading.Thread(target=fake_debugserver, daemon=True)
    thread.start()
    bridge = LoopbackForwarder(HOST, remote_port)
    bridge.start()
    with socket.create_connection((HOST, bridge.local_port), timeout=2) as client:
        client.sendall(_packet(b"qSupported"))
        assert client.recv(32) == _packet(b"OK")
    ready.wait(2)
    thread.join(2)
    bridge.close()
    remote.close()
    assert received == [_packet(b"qSupported")]
    assert bridge.last_remote_timeout is None, bridge.last_remote_timeout
    assert bridge.last_client_timeout is None, bridge.last_client_timeout

    # Stub tunnel exiting non-zero fails fast
    with tempfile.TemporaryDirectory(prefix="inix-lldb-selftest-") as tmp:
        stub_tunnel = os.path.join(tmp, "stub_tunnel.py")
        with open(stub_tunnel, "w", encoding="utf-8") as fh:
            fh.write("import sys\nsys.exit(7)\n")
        fail_config = DebugConfig(
            "00008101-000A1B2C3D4E001E",
            "dev.inix.App",
            pymobiledevice3=f"{shlex.quote(sys.executable)} -I {shlex.quote(stub_tunnel)}",
            lldb=sys.executable,
            startup_timeout=2.0,
        )
        try:
            run_debug(fail_config)
        except RuntimeError as exc:
            assert "7" in str(exc), exc
        else:
            raise AssertionError("expected RuntimeError when stub tunnel exits non-zero")

        # Stub tunnel listens, then exits non-zero while LLDB exits 0
        listen_then_fail = os.path.join(tmp, "listen_fail_tunnel.py")
        with open(listen_then_fail, "w", encoding="utf-8") as fh:
            fh.write(
                "import socket, sys\n"
                "args = sys.argv[1:]\n"
                "port = int(args[args.index('--local-port') + 1])\n"
                "s = socket.socket()\n"
                "s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
                "s.bind(('127.0.0.1', port))\n"
                "s.listen(1)\n"
                "c, _ = s.accept()\n"
                "c.close()\n"
                "s.close()\n"
                "sys.exit(9)\n"
            )
        stub_lldb = os.path.join(tmp, "stub_lldb.py")
        with open(stub_lldb, "w", encoding="utf-8") as fh:
            fh.write("import time\ntime.sleep(0.2)\n")
        # Invoke stub_lldb via a small wrapper executable script
        stub_lldb_sh = os.path.join(tmp, "stub_lldb.sh")
        with open(stub_lldb_sh, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(stub_lldb)}\n")
        os.chmod(stub_lldb_sh, 0o755)
        crashed_config = DebugConfig(
            "00008101-000A1B2C3D4E001E",
            "dev.inix.App",
            pymobiledevice3=f"{shlex.quote(sys.executable)} -I {shlex.quote(listen_then_fail)}",
            lldb=stub_lldb_sh,
            startup_timeout=2.0,
        )
        try:
            run_debug(crashed_config)
        except RuntimeError as exc:
            assert "9" in str(exc), exc
        else:
            raise AssertionError("expected RuntimeError when tunnel crashes during LLDB session")

        # SIGINT sent to process group pauses stub LLDB without killing wrapper or tunnel
        sigint_tunnel = os.path.join(tmp, "sigint_tunnel.py")
        with open(sigint_tunnel, "w", encoding="utf-8") as fh:
            fh.write(
                "import signal, socket, sys, time\n"
                "args = sys.argv[1:]\n"
                "port = int(args[args.index('--local-port') + 1])\n"
                "s = socket.socket()\n"
                "s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
                "s.bind(('127.0.0.1', port))\n"
                "s.listen(2)\n"
                "def on_term(_s, _f): sys.exit(0)\n"
                "signal.signal(signal.SIGTERM, on_term)\n"
                "while True:\n"
                "    try:\n"
                "        c, _ = s.accept()\n"
                "        c.close()\n"
                "    except OSError:\n"
                "        break\n"
            )
        sigint_lldb = os.path.join(tmp, "sigint_lldb.py")
        sigint_marker = os.path.join(tmp, "got_sigint")
        with open(sigint_lldb, "w", encoding="utf-8") as fh:
            fh.write(
                "import signal, sys, time\n"
                f"marker = {sigint_marker!r}\n"
                f"ready_file = {os.path.join(tmp, 'lldb_ready')!r}\n"
                "def handler(_s, _f):\n"
                "    with open(marker, 'w', encoding='utf-8') as f: f.write('ok')\n"
                "    sys.exit(0)\n"
                "signal.signal(signal.SIGINT, handler)\n"
                "with open(ready_file, 'w', encoding='utf-8') as f: f.write('ready')\n"
                "time.sleep(5)\n"
                "sys.exit(1)\n"
            )
        sigint_lldb_sh = os.path.join(tmp, "sigint_lldb.sh")
        with open(sigint_lldb_sh, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(sigint_lldb)}\n")
        os.chmod(sigint_lldb_sh, 0o755)
        driver = os.path.join(tmp, "driver.py")
        with open(driver, "w", encoding="utf-8") as fh:
            fh.write(
                "import sys\n"
                f"sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r})\n"
                "import remote_lldb\n"
                "raise SystemExit(remote_lldb.main(sys.argv[1:]))\n"
            )
        proc = subprocess.Popen(
            [
                sys.executable, "-I", driver,
                "--udid", "00008101-000A1B2C3D4E001E",
                "--bundle-id", "dev.inix.App",
                "--pymobiledevice3", f"{shlex.quote(sys.executable)} -I {shlex.quote(sigint_tunnel)}",
                "--lldb", sigint_lldb_sh,
                "--startup-timeout", "2.0",
            ],
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        ready_path = os.path.join(tmp, "lldb_ready")
        deadline = time.monotonic() + 3.0
        while not os.path.exists(ready_path) and time.monotonic() < deadline:
            assert proc.poll() is None, f"driver exited early: {proc.returncode}"
            time.sleep(0.02)
        assert os.path.exists(ready_path), "stub LLDB did not become ready"
        os.killpg(proc.pid, signal.SIGINT)
        _, stderr_out = proc.communicate(timeout=5)
        assert proc.returncode == 0, f"expected clean exit 0 on SIGINT, got {proc.returncode}, stderr={stderr_out!r}"
        assert "Traceback" not in (stderr_out or ""), stderr_out
        assert os.path.exists(sigint_marker), "stub LLDB did not receive SIGINT"

    print("remote LLDB self-test passed")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect LLDB to an iOS/tvOS/watchOS/visionOS debugserver")
    parser.add_argument("--udid", required=False, help="device UDID (40-hex, 8-16 Apple Silicon hex, or UUID)")
    parser.add_argument("--bundle-id", required=False, help="application bundle identifier")
    parser.add_argument("--platform", default="ios", choices=tuple(PLATFORMS))
    parser.add_argument("--port", type=int, default=0, help="loopback port (required unless --remote-port is supplied)")
    parser.add_argument("--rsd-address", default="", help="RSD host:port (or [ipv6]:port) for iOS 17 and later")
    parser.add_argument("--network", action="store_true", help="legacy flag retained for CLI compatibility")
    parser.add_argument("--remote-host", default="", help="loopback debugserver host for an explicit test or tunnel endpoint")
    parser.add_argument("--remote-port", type=int, default=0, help="remote debugserver port for the explicit forwarder")
    parser.add_argument("--pymobiledevice3", default=os.environ.get("INIX_PYMOBILEDEVICE3", ""), help="pymobiledevice3 command override")
    parser.add_argument("--lldb", default=os.environ.get("INIX_LLDB", "lldb"))
    parser.add_argument("--executable", default="", help="optional local executable for target create before process connect")
    parser.add_argument("--remote-path", default="", help="optional remote device executable path for SetPlatformFileSpec")
    parser.add_argument("--pid", type=int, default=0, help="optional running process ID for process attach --pid")
    parser.add_argument("--process-name", default="", help="optional running process name for process attach --name")
    parser.add_argument("--startup-timeout", type=float, default=10.0, help="seconds to wait for debugserver tunnel readiness")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if not args.udid or not args.bundle_id:
        parser.error("--udid and --bundle-id are required")
    try:
        config = DebugConfig(
            args.udid,
            args.bundle_id,
            args.platform,
            args.port,
            args.rsd_address,
            args.network,
            args.remote_host,
            args.remote_port,
            args.pymobiledevice3,
            args.lldb,
            args.executable,
            args.pid,
            args.process_name,
            args.remote_path,
            args.startup_timeout,
        )
        return run_debug(config, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    except KeyboardInterrupt:
        return 130
    except ValueError as exc:
        print(f"inix debug: {exc}", file=sys.stderr)
        return 2
    except (RuntimeError, OSError) as exc:
        print(f"inix debug: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
