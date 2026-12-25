# 12.INIX-698: `stapler validate` with its online ticket look-up under dxrun

12.INIX-697 left three rows of gatekeeper.yml refused (`inix-697-gatekeeper-ticket-dmg-trustd.md`): `stapler validate` on the two
notarised Catalyst apps and on the notarised dmg. After reading the stapled ticket, stapler asks Apple's public CloudKit ticket service
for the ticket of the code directory hash:

    https://api.apple-cloudkit.com/database/1/com.apple.gk.ticket-delivery/production/public/records/lookup

It only prints "The validate action worked!" when that answer comes back. Under dxrun there was no network path, so Network.framework
reported `unsatisfied (No network route)`, the resolver `Resolved 0 endpoints ... using unknown`, and stapler exited 68.

This row gives dxrun a network path. The look-up now goes from stapler's own CFNetwork to Apple's live endpoint, as on a Mac.

Everything is black-box. No Apple binary was disassembled, decompiled or patched. The work rests on:

- system calls, Mach and XPC messages, exit codes and the programs' own output;
- XNU's published sources (xnu-12377: `bsd/net/necp.h`, `bsd/net/necp_client.c`, `bsd/kern/uipc_socket.c`, `bsd/sys/event_private.h`,
  `bsd/netinet/tcp.h`) for the kernel interfaces;
- mDNSResponder's published sources (mDNSResponder-2600.140.3: `mDNSMacOSX/dnssd_xpc.c`, `dnssd_server.c`, `dnssd.c`) for the
  getaddrinfo service's messages.

No Apple account or credential was used. The CloudKit look-up is the public, read-only, unauthenticated one that stapler makes on every
Mac. Nothing is replayed or made up: no answer is produced locally, and the HTTPS server's certificate chain is evaluated by Apple's
trustd as on a Mac.

## Result

`python3 -I scripts/gatekeeper/live698.py run ROOT OUT` runs the 19 steps of live697.py, with the same Mac answers and rules. The
committed transcript gives **18 EQ, 0 gaps, 1 refused, 0 DIFF over 19 steps**. In 697 it was 15 EQ and 4 refused. Two full runs on
<ci-node> gave the same counts. The committed one is the second, made with the final dxrun build.

| step | Mac (recorded) | Linux, dxrun with DXRUN_NET=1 | 697 | now |
|---|---|---|---|---|
| `stapler validate`, notarised app (min 26 and default) | `Processing: IOSLab.app`, `The validate action worked!`, exit 0 (526) | same | REFUSED ×2 | EQ ×2 |
| `stapler validate`, notarised dmg | `Processing: CatalystLab-notarised.dmg`, worked (270, 297) | same | REFUSED | EQ |
| `hdiutil attach` | mounts | `Device not configured` | REFUSED | REFUSED |
| the other 15 steps | | | EQ | EQ |

The evidence is in `docs/research/artifacts/inix-698/`:

- `transcript.txt`: the client blocks;
- `lshost.log`: the whole run (services, check-ins, look-ups, spawns, exit statuses);
- `dns.txt`: every name resolved during the run, with each record the host's resolver returned.

`dns.txt` shows who used the network:

- stapler asked for `api.apple-cloudkit.com` for each of its three runs (with `_443._https`, so also its HTTPS record);
- syspolicyd asked for the same name while it assessed the notarised app, which is Gatekeeper's own online ticket check;
- in the first run trustd also asked for `ocsp2.apple.com`, the revocation check for the server's certificate chain. In the second
  run its answer was still in trustd's cache.

Every answer is a CNAME to `api.apple-cloudkit.fe2.apple-dns.net` with Apple's 17.248.224.0/24 addresses, as the host's own `dig`
gives.

### The Mac today, and the same answer

On 2026-11-05 `scripts/gatekeeper/stapler698.sh` ran on both Mac runners (xctest-oracle.yml, script input), on the same three inputs:

- run 42091545468: macOS 26.5, Xcode 26.0;
- run 42091552036: macOS 26.5, Xcode 27.0.

Both said "The validate action worked!" for all three (`mac-xcode26-42091545468.txt`, `mac-xcode27-42091552036.txt`). Their `-v`
output prints CloudKit's JSON answer.

The same day, `stapler validate -v` ran on Linux under dxrun on the same three inputs (`linux-stapler-v.txt`). It showed the same
records, change tags and signed ticket bytes as both Macs:

| input | recordName | recordChangeTag |
|---|---|---|
| notarised app | `2/2/ec8bd11b…ea5a` | `mvtd22lx` |
| notarised app, min 26 | `2/2/743d207f…4d00` | `mvtdavw9` |
| notarised dmg | `2/2/2c045cf8…7615` | `mvt7c4j5` |

The HTTP headers in that output name the CloudKit instance that answered each request (`x-responding-instance`,
`prod_p63_ckdatabasews_…`). Each request has its own `x-apple-request-uuid`.

Two offline cells check this on every push:

- `gatekeeper-698-compare` compares the committed transcript with the Mac's answers.
- `gatekeeper-698-selftest` checks the rules. A stapler row back at 697's offline refusal, or any other failure, is a DIFF. The cutter must
  keep dnssdhost's lines out of the client blocks. It also checks that the Linux `-v` answers equal both Macs' records, change tags and
  tickets.

## What was missing, and what was added

The first runs used a small probe, an NSURLSession GET of `https://api.apple-cloudkit.com/` (not committed). Each layer was added when a
trace showed the next refusal.

### 1. A path: NECP (`dxrun/net.c`)

Network.framework opens an NECP descriptor (`necp_open`) and registers a client with the request's parameters
(`necp_client_action` ADD). It only resolves or connects when the client's result says the path is satisfied. dxrun answered every
NECP call with ENOSYS, so the path was `unsatisfied (No network route)`.

With `DXRUN_NET=1`, net.c answers as XNU's `necp_client.c` does, without XNU's policy engine. Every client gets the same result, a
satisfied path through one interface:

- the result TLVs: `FLAGS` (SATISFIED, HAS_IPV4, IS_GLOBAL_INTERNET), `CLIENT_ID`, `POLICY_RESULT` none, `INTERFACE_INDEX` 4,
  `EFFECTIVE_MTU` 1500 and `INTERFACE` {generation 1, index 4};
- `COPY_INTERFACE` for index 4: `en0`, wired, IPv4 routable, multicast, has DNS, MTU 1500;
- `ADD_FLOW` and `REMOVE_FLOW`: a flow registration id per connection attempt (no Skywalk nexus is offered, so Network.framework uses a
  BSD socket);
- `COPY_RESULT`, `COPY_UPDATED_RESULT` and `COPY_LIST` behave as in XNU, including the wildcard id. The descriptor is an eventfd, readable
  while a client has an unread result.

The host has no IPv6 route, so only IPv4 is announced. Network.framework still tries the IPv6 addresses: the host answers ENETUNREACH, and
it goes on to IPv4, as a Mac on an IPv4-only network does.

After this the probe's error read `satisfied (Path is satisfied), interface: en0, ipv4`, with 0 endpoints resolved.

### 2. A resolver: `dnssdhost` (`scripts/darwinuser/fixtures/dnssdhost.c`)

Network.framework resolves through mDNSResponder's XPC service, `com.apple.dnssd.service`. lshost had nothing checked in under that name.
mDNSResponder itself needs configd, routing sockets and interface monitors that dxrun does not have.

dnssdhost is a stand-in for the service's getaddrinfo command only, with the message format of Apple's published `dnssd_xpc.c` and
`dnssd_server.c`:

- it receives `{command: getaddrinfo, id, params {hostname, flags, interface_index, protocols, service_scheme}}` and replies
  `{error: 0}`;
- for each record type asked (A, AAAA, and HTTPS when `service_scheme` is `_443._https`), it sends one DNS query over UDP to the host's
  resolver, the first `nameserver` in `/etc/resolv.conf` (127.0.0.53 on <ci-node>);
- it then sends `{id, results: [{error, flags, rname, rtype, rclass, rdata}]}`: each answer record of the type asked, with its owner name
  and rdata as received. When the answer has no such record, it sends `kDNSServiceErr_NoSuchRecord`.

It logs each query and record to stderr (`dns.txt`). It answers nothing from its own knowledge. It runs as the seventh lshost service.

### 3. Sockets (`dxrun/net.c`)

Before this row, dxrun's `connect`, `sendto`, `recvfrom`, `getsockopt`, `setsockopt` and their kin returned ENOSYS. With `DXRUN_NET=1`
they go to the host's sockets, and each call converts what differs between the two kernels:

- **sockaddr:** Darwin has a length byte and then a one-byte family, and AF_INET6 is 30 there. Unix socket paths are mapped through the
  root.
- **message headers:** struct msghdr is 48 bytes on Darwin and 56 on Linux. In struct cmsghdr, SCM_RIGHTS is translated and other
  control messages are dropped.
- **MSG_ flags:** translated in both directions. Every send also carries MSG_NOSIGNAL. A socket with SO_NOSIGPIPE has its `write`
  and `writev` sent the same way.
- **socket options:** SOL_SOCKET is 0xffff on Darwin, and the option numbers for SOL_SOCKET, TCP, IP and IPv6 are mapped. Darwin-only
  options are accepted and ignored: SO_NECP_CLIENTUUID, SO_NECP_ATTRIBUTES, SO_NOWAKEFROMSLEEP, SO_TRAFFIC_CLASS and others.
- **`connectx`:** sa_endpoints are bound and connected, and no data is sent with the connect.
- **socket state:** SO_ERROR comes back as a Darwin errno. SO_NREAD and SO_NWRITE are answered. TCP_CONNECTION_INFO is filled from
  the host's TCP state.

Socket domains other than AF_INET, AF_INET6 and AF_UNIX (AF_SYSTEM, PF_ROUTE) get EAFNOSUPPORT.

### 4. Connection events: EVFILT_SOCK (`dxrun/kevent.c`)

Network.framework waits for a TCP connect with an EVFILT_SOCK knote (fflags 0x180f: CONNRESET, READCLOSED, WRITECLOSED, TIMEOUT,
CONNECTED, DISCONNECTED), not with EVFILT_WRITE. dxrun never fired it, so every connect hung until the attempt timed out.

The filter now follows XNU's `filt_sockev_common`:

- the state comes from the host socket (TCP state, POLLRDHUP and POLLERR);
- CONNECTED, DISCONNECTED, READCLOSED and WRITECLOSED are level-triggered and delivered once each;
- a socket error is delivered with EV_EOF and the errno in `data`; otherwise `data` holds SOCKEV_CONNECTED or SOCKEV_DISCONNECTED;
- the error is kept until SO_ERROR reads it, because reading SO_ERROR on Linux clears it.

The first attempt recorded the delivered events while it only tested whether the knote was ready (the workloop's runnable check). The
events then never reached a servicer. The record is now made on delivery.

After this the probe got HTTP status 400 from Apple's server, for a bare GET of `/`, with trustd running. Without trustd it gets -1202
(certificate invalid). That is the expected failure when nothing can evaluate the chain, and it shows the TLS session reached the
real server.

## Off unless asked

All of this is behind `DXRUN_NET=1`, which no other harness sets. Without it, `necp_open` and the socket calls answer ENOSYS as before,
and EVFILT_SOCK never fires as before. dnssdhost runs only in live698.py.

As a check, `live697.py run` was repeated with the final dxrun build and no `DXRUN_NET`. It gave 697's committed counts (15 EQ,
4 refused, 0 DIFF), with stapler again exiting 68 at the offline look-up.

## gatekeeper.yml stays RETAINED, with a shorter reason

`stapler validate` no longer needs a Mac. `scripts/ci/no_mac_runners.py` drops "stapler validate (online CloudKit ticket look-up)". The
reason now reads "first launch, Rosetta translation, dmg attach".

| still on the Mac | why |
|---|---|
| `hdiutil attach`, launch from the mounted dmg | no kernel disk image driver or mount (693) |
| `open`, translocation, the first-launch prompt, `log show` | no window server, CoreServicesUIAgent, kernel mount or logd (693) |
| `arch -x86_64` translated, `open --arch x86_64` | no Rosetta (693) |

## Changes

- `scripts/darwinuser/dxrun/net.c` (new): sockets on the host's network and the NECP client calls, behind `DXRUN_NET=1`.
- `scripts/darwinuser/dxrun/bsd.c`, `dx.h`, `main.c`: the hook, `DXRUN_NET`, close and SO_NOSIGPIPE writes.
- `scripts/darwinuser/dxrun/kevent.c`: EVFILT_SOCK.
- `scripts/darwinuser/fixtures/dnssdhost.c` (new): the getaddrinfo stand-in.
- `scripts/gatekeeper/live698.py` (new): the run, the comparison and the self-test.
- `scripts/gatekeeper/stapler698.sh` (new): the Mac's `stapler validate` and `-v` today on the same three inputs, via xctest-oracle.yml.
- `scripts/runner/manifest.json`: two offline cells.
- `scripts/ci/no_mac_runners.py`: the RETAINED reason.

## Reproduce

About 25 minutes on <ci-node>, inside run.sh's IOWeight=10 scope. The run needs the network: DNS through the host's resolver, and HTTPS to
api.apple-cloudkit.com and ocsp2.apple.com.

    sh scripts/darwinuser/build.sh /var/tmp/inix-698/bin/dxrun
    clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o lshost scripts/darwinuser/fixtures/lshost.c
    clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o dnssdhost scripts/darwinuser/fixtures/dnssdhost.c
    # ROOT: the 697 root (with DiskImageMounter.app)
    DXRUN=/var/tmp/inix-698/bin/dxrun MACHBROKER=… LSHOST=…/lshost DNSSDHOST=…/dnssdhost python3 -I scripts/gatekeeper/live698.py run ROOT docs/research/artifacts/inix-698
