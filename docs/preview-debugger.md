# Preview snapshots and remote debugging

## SwiftUI previews

`inix preview` scans Swift source files or directories for both `#Preview` and
legacy `PreviewProvider` declarations. It writes `PreviewHarness.swift` under
the selected work directory and renders a PNG without opening the Xcode canvas.

```sh
inix preview --platform ios --scheme Demo --output out/demo.png Sources/
inix preview --watch --output out/demo.png Sources/
```

The manifest is deterministic. Without an external renderer, the built-in
fallback outputs a **placeholder PNG** (`"mode": "placeholder"`) rather than
rendered SwiftUI pixels. On a host with an Apple renderer, set
`INIX_PREVIEW_RENDERER` or pass `--renderer`. The command template receives
`{output}`, `{work}`, `{platform}`, `{device}`, `{project}` and `{scheme}`
substitutions with absolute paths. The helper passes a fresh temporary path as
`{output}`, verifies the renderer creates a non-empty file there, and atomically
replaces the final output path so stale images never pass as a new render.

## Remote LLDB

`inix debug` validates the device UDID (40-hex legacy, 8-16 Apple Silicon hex,
or UUID) and bundle identifier before it starts
`python3 -I -m pymobiledevice3 developer debugserver start-server --local-port <port>`
(passing `--rsd <host> <port>` when `--rsd-address` is supplied, or `--udid <udid>`
for USB). The local endpoint is always bound to `127.0.0.1`, then LLDB receives
these commands automatically (using `remote-xros` for visionOS).

```text
platform select remote-ios
script lldb.debugger.SetAsync(True)
process connect connect://127.0.0.1:<port>
script lldb.debugger.SetAsync(False)
```

Use `--pid <pid>` (`process attach --pid <pid>`), `--process-name <name>`
(`process attach --name <name> --waitfor --include-existing`), or
`--executable <path>` (emits `target create` before `process connect`, with
optional `--remote-path` calling `SetPlatformFileSpec`). `--bundle-id` is
validated for identification and is not passed to `process attach --name`.

USB is the default transport. Add `--rsd-address` for the Remote Service
Discovery endpoint used by iOS 17 and later.

```sh
inix debug --udid 00008101-000A1B2C3D4E001E --bundle-id dev.example.Demo
inix debug --rsd-address 192.0.2.10:58782 \
  --udid 00008101-000A1B2C3D4E001E --bundle-id dev.example.Demo --pid 42
```

The tunnel and loopback forwarder are terminated when LLDB exits. The offline
self-test checks UDID/RSD validation, real `pymobiledevice3` argv construction,
LLDB commands, a mocked debugserver socket handshake with cleared timeouts, and
stub tunnel failure handling.
