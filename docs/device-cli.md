# `inix device` CLI

`inix device` manages physical iOS devices from Linux (`usbmuxd` or TCP/Wi-Fi/Tailscale) and macOS.

## Isolated Python environment (zero PEP 668 errors)

`inix device` delegates to `scripts/device/cli.py`. If `pymobiledevice3` is not already importable in the active interpreter, the helper automatically creates and reuses a private virtual environment at:

```text
${XDG_CACHE_HOME:-~/.cache}/inix/device-venv
```

It installs the pinned dependencies from `scripts/device/requirements.txt` inside that virtual environment. System Python and Homebrew Python are never modified, so PEP 668 (`externally-managed-environment`) errors do not occur.

## Commands

### `inix device list [--json]`

Lists USB and Wi-Fi/mDNS discovered iOS devices with UDID, connection type, name, iOS version, and Developer Mode state when available.

### `inix device pair [--udid UDID] [--output PATH] [--enable-wifi] [--force] [--json]`

Pairs a USB-connected iPhone or iPad and optionally enables Wi-Fi lockdown connections (`com.apple.mobile.wireless_lockdown` `EnableWifiConnections = true`). When `--output` is supplied, it writes a minimal `device.mobiledevicepairing` plist containing only the required fields (`HostID`, `SystemBUID`, `DeviceCertificate`, `HostCertificate`, `HostPrivateKey`) with mode `0600`. Existing files are never overwritten unless `--force` is passed, and symbolic links are refused.

### `inix device enable-wifi [--udid UDID] [--json]`

Enables `EnableWifiConnections` on an already-paired USB-connected device.

### `inix device reveal-developer-mode [--udid UDID] [--host IP --pairing PATH] [--port PORT] [--enable] [--json]`

Reveals the hidden **Settings -> Privacy & Security -> Developer Mode** toggle via AMFI over USB or over Wi-Fi/Tailscale TCP (port `62078` by default). Passing `--enable` also requests activation (which may trigger a device reboot and confirmation prompt).

### `inix device install --ipa PATH [--udid UDID] [--host IP --pairing PATH] [--port PORT] [--json]`

Installs a signed `.ipa` over USB or directly over Wi-Fi/Tailscale TCP using `--host` and `--pairing`.

### `inix device status [--udid UDID] [--host IP --pairing PATH] [--port PORT] [--json]`

Shows device metadata, connection mode, Developer Mode status, and Wi-Fi lockdown state over USB or over Wi-Fi/Tailscale TCP.

## Wi-Fi and Tailscale vs USB

Apple's iOS security model separates initial trust from ongoing lockdown access:

| Operation | USB | Wi-Fi / Tailscale TCP (`62078`) |
| --- | --- | --- |
| Initial "Trust This Computer" pairing (`pair`) | Required | Not permitted by iOS |
| `enable-wifi` | Supported | Requires existing pairing over USB first |
| `status` | Supported | Supported with `--host` + `--pairing` |
| `install` | Supported | Supported with `--host` + `--pairing` |
| `reveal-developer-mode` | Supported | Supported with `--host` + `--pairing` on a paired device |

Typical wireless workflow:

1. Connect the iPhone once via USB and run:
   ```sh
   inix device pair --udid <UDID> --output ~/.inix/device.mobiledevicepairing --enable-wifi
   ```
2. Disconnect USB and manage the device over Wi-Fi or Tailscale:
   ```sh
   inix device status --host <IP> --pairing ~/.inix/device.mobiledevicepairing
   inix device reveal-developer-mode --host <IP> --pairing ~/.inix/device.mobiledevicepairing
   inix device install --ipa App.ipa --host <IP> --pairing ~/.inix/device.mobiledevicepairing
   ```

## Linux `usbmuxd` setup

For USB commands on Linux, `inix device` checks `/var/run/usbmuxd`. If the socket is missing, it exits with an actionable install/start hint:

- Debian/Ubuntu: `sudo apt install usbmuxd libimobiledevice-utils && sudo systemctl start usbmuxd`
- Fedora: `sudo dnf install usbmuxd libimobiledevice-utils && sudo systemctl start usbmuxd`
- Arch: `sudo pacman -S usbmuxd libimobiledevice && sudo systemctl start usbmuxd`

## Security

- UDIDs, hostnames/IPs, TCP ports, and input file paths are validated before use.
- Pairing export refuses symbolic links at both target and parent directory, enforces `0600` permissions, and refuses overwrites without `--force`.
- Pairing private keys, certificates, and raw exception payloads are never printed or logged.
