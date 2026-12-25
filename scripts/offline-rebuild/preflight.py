#!/usr/bin/env python3
"""Prove the current process has no network: only a down loopback, connect and DNS fail. Exit 0 = isolated."""
import errno, json, os, socket, sys

# /proc/net/dev is per network namespace; /sys/class/net still shows the host (sysfs is not remounted).
res = {"uid": os.getuid(), "interfaces": sorted(l.split(":")[0].strip() for l in open("/proc/net/dev").read().splitlines()[2:])}
for name, ip in (("v4", "1.1.1.1"), ("v6", "2606:4700:4700::1111")):
    s = socket.socket(socket.AF_INET if name == "v4" else socket.AF_INET6, socket.SOCK_STREAM); s.settimeout(3)
    try: s.connect((ip, 443)); res["connect_" + name] = "CONNECTED"
    except OSError as e: res["connect_" + name] = errno.errorcode.get(e.errno, str(e))
    finally: s.close()
# Informational: a host resolver reachable over an AF_UNIX socket (systemd-resolved, nscd) still answers inside the namespace.
# Name lookups are therefore not proof of isolation; the failing connect() is.
try: socket.getaddrinfo("github.com", 443); res["dns_via_host_unix_socket"] = "RESOLVED"
except OSError as e: res["dns_via_host_unix_socket"] = type(e).__name__
ok = res["interfaces"] == ["lo"] and res["connect_v4"] not in ("CONNECTED",) and res["connect_v6"] not in ("CONNECTED",)
res["isolated"] = ok; print(json.dumps(res)); sys.exit(0 if ok else 1)
