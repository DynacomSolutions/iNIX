# Preview snapshots and remote debugging

## SwiftUI previews

`inix preview` scans Swift source files or directories for both `#Preview` and
legacy `PreviewProvider` declarations. It writes `PreviewHarness.swift` under
the selected work directory and renders a PNG without opening the Xcode canvas.

```sh
inix preview --platform ios --scheme Demo --output out/demo.png Sources/
inix preview --watch --output out/demo.png Sources/
```

The manifest and fallback PNG are deterministic. On a host with an Apple
renderer, set `INIX_PREVIEW_RENDERER` or pass `--renderer`. The command template
receives `{output}`, `{work}`, `{platform}`, `{device}`, `{project}` and
`{scheme}` substitutions. This lets an existing Xcode, simulator, or `dxrun`
screenshot harness provide final pixels while keeping discovery and target
selection on the same path in CI and local runs.

## Remote LLDB

`inix debug` validates the device UDID and bundle identifier before it starts
`python3 -I -m pymobiledevice3 developer dvt debugserver`. The local endpoint is
always bound to `127.0.0.1`, then LLDB receives these commands automatically.

```text
platform select remote-ios
process connect connect://127.0.0.1:<port>
```

USB is the default transport. Add `--network` for Wi-Fi and `--rsd-address` for
the Remote Service Discovery endpoint used by iOS 17 and later.

```sh
inix debug --udid 0123456789abcdef --bundle-id dev.example.Demo
inix debug --network --rsd-address 192.0.2.10:58782 \
  --udid 0123456789abcdef --bundle-id dev.example.Demo
```

The tunnel and loopback forwarder are terminated when LLDB exits. The offline
self-test uses a mocked debugserver socket and a GDB-remote packet handshake.
