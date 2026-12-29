# Isolated macOS ARM64 VM Runner

Run `iNIX Parity Runner.app` inside an ephemeral, isolated Apple Silicon macOS VM using [Tart](https://tart.run/) (`Virtualization.framework`). Zero Docker, zero VMware, and automatic cleanup on exit.

## Prerequisites (Apple Silicon Mac host)

- macOS on Apple Silicon (`arm64`)
- Tart: `brew install cirruslabs/cli/tart`
- A built `iNIX Parity Runner.app` bundle (from `apps/inix-parity-runner/build.sh` or the `iNIX Parity Runner release` workflow)

## Headless automated run

```bash
./scripts/macos-vm/run-parity-vm.sh \
  --headless \
  --app "./iNIX Parity Runner.app" \
  --report-dir ./inix-parity-reports \
  --lang en-GB
```

The script clones `ghcr.io/cirruslabs/macos-sequoia-base:latest` (override with `--image <local-golden-vm>` for macOS 27 or custom images), mounts the `.app` bundle read-only, runs `iNIXParityRunner --headless`, writes timestamped JSON and standalone HTML reports into `--report-dir`, and deletes the ephemeral clone on exit.

## Interactive GUI double-click run

```bash
./scripts/macos-vm/run-parity-vm.sh \
  --gui \
  --app "./iNIX Parity Runner.app" \
  --target "./MyApp.app"
```

Inside the VM, open `/Volumes/My Shared Files/inix-parity/` and double-click **iNIX Parity Runner.app**.

## Offline self-test (Linux / CI)

```bash
./scripts/macos-vm/run-parity-vm.sh --self-test
```
