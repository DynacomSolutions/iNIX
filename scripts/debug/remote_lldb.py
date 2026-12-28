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
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Sequence


UDID_RE = re.compile(r"^(?:[0-9a-fA-F]{8,64}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")
BUNDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)+$")
HOST = "127.0.0.1"


def validate_udid(value: str) -> str:
    if not UDID_RE.fullmatch(value):
        raise ValueError("UDID must be hexadecimal or a UUID")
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


def build_pymobiledevice_command(config: DebugConfig, port: int) -> list[str]:
    """Return the isolated pmd3 command used for USB, Wi-Fi or RSD transport."""

    if config.pymobiledevice3:
        command = shlex.split(config.pymobiledevice3)
        if not command:
            raise ValueError("--pymobiledevice3 command is empty")
    else:
        command = [sys.executable, "-I", "-m", "pymobiledevice3"]
    command += ["developer", "dvt", "debugserver", "--udid", config.udid, "--bundle-id", config.bundle_id, "--port", str(port)]
    if config.rsd_address:
        command += ["--rsd-address", config.rsd_address]
    if config.network:
        command.append("--network")
    return command


def lldb_commands(platform: str, port: int) -> list[str]:
    platform_name = {"ios": "remote-ios", "tvos": "remote-tvos", "watchos": "remote-watchos", "visionos": "remote-visionos"}.get(platform.lower())
    if not platform_name:
        raise ValueError("platform must be ios, tvos, watchos, or visionos")
    return [f"platform select {platform_name}", f"process connect connect://{HOST}:{port}"]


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
            with client:
                remote = socket.create_connection((self.remote_host, self.remote_port), timeout=10)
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


def run_debug(config: DebugConfig, *, stdin=None, stdout=None, stderr=None) -> int:
    validate_udid(config.udid)
    validate_bundle_id(config.bundle_id)
    validate_port(config.port, allow_zero=True)
    if config.remote_host:
        validate_port(config.remote_port)
        forwarder = LoopbackForwarder(config.remote_host, config.remote_port, config.port)
        forwarder.start()
        port = forwarder.local_port
        tunnel = None
    else:
        forwarder = None
        port = config.port or _free_port()
        tunnel = subprocess.Popen(build_pymobiledevice_command(config, port), stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
    try:
        # Give pmd3 a bounded window to establish its DVT service before LLDB
        # tries the gdb-remote handshake. A failed child is reported directly.
        if tunnel is not None:
            time.sleep(0.25)
        if tunnel is not None and tunnel.poll() is not None:
            raise RuntimeError(f"pymobiledevice3 exited with {tunnel.returncode}")
        commands = lldb_commands(config.platform, port)
        args = [config.lldb]
        for command in commands:
            args += ["-o", command]
        if config.executable:
            args.append(config.executable)
        lldb = subprocess.run(args, stdin=stdin, stdout=stdout, stderr=stderr, check=False)
        return lldb.returncode
    finally:
        if tunnel is not None and tunnel.poll() is None:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
                tunnel.wait()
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
    assert validate_udid("0123456789abcdef0123456789abcdef01234567")
    assert validate_bundle_id("dev.inix.Sample-App")
    for invalid in ("", "hello world", "../bad"):
        try:
            validate_bundle_id(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(invalid)
    config = DebugConfig("0123456789abcdef", "dev.inix.App", rsd_address="127.0.0.1:1234", network=True)
    command = build_pymobiledevice_command(config, 12345)
    assert command[:4] == [sys.executable, "-I", "-m", "pymobiledevice3"]
    assert command[4:7] == ["developer", "dvt", "debugserver"]
    assert "--rsd-address" in command and "--network" in command
    assert lldb_commands("ios", 12345) == ["platform select remote-ios", "process connect connect://127.0.0.1:12345"]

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
    print("remote LLDB self-test passed")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect LLDB to an iOS/tvOS/watchOS/visionOS debugserver")
    parser.add_argument("--udid", required=False, help="device UDID")
    parser.add_argument("--bundle-id", required=False, help="application bundle identifier")
    parser.add_argument("--platform", default="ios", choices=("ios", "tvos", "watchos", "visionos"))
    parser.add_argument("--port", type=int, default=0, help="loopback port (required unless --remote-port is supplied)")
    parser.add_argument("--rsd-address", default="", help="RSD host:port for iOS 17 and later")
    parser.add_argument("--network", action="store_true", help="request Wi-Fi transport from pymobiledevice3")
    parser.add_argument("--remote-host", default="", help="loopback debugserver host for an explicit test or tunnel endpoint")
    parser.add_argument("--remote-port", type=int, default=0, help="remote debugserver port for the explicit forwarder")
    parser.add_argument("--pymobiledevice3", default=os.environ.get("INIX_PYMOBILEDEVICE3", ""), help="pymobiledevice3 command override")
    parser.add_argument("--lldb", default=os.environ.get("INIX_LLDB", "lldb"))
    parser.add_argument("--executable", default="", help="optional local executable passed to LLDB")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if not args.udid or not args.bundle_id:
        parser.error("--udid and --bundle-id are required")
    try:
        config = DebugConfig(args.udid, args.bundle_id, args.platform, args.port, args.rsd_address, args.network, args.remote_host, args.remote_port, args.pymobiledevice3, args.lldb, args.executable)
        return run_debug(config, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
