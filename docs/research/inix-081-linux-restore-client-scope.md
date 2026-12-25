# INIX-081: scope check for a Linux VM restore client and aux-storage layout

Task: 9.INIX-081 in `TASKS.md`. Date of every check: **2026-10-25**. Host: x86-64 Linux, no Mac, no Apple login. Inputs: `inix-048-linux-guest-bootstrap.md`, 9.INIX-080 (section 7 of that file), `inix-050-compat-decision.md`, public sources. Evidence: `docs/research/artifacts/inix-081-avpbooter.json`, reader `scripts/guest-bootstrap/avpbooter_probe.py`.

## 1. Decision

**Do not research a Linux restore client or the aux-storage layout. Close the Linux-only macOS guest path as not worth pursuing (9.INIX-049 stays blocked).**

The row's own rule (close if AVPBooter or the installer cannot be sourced without a Mac) is **not** what decides it: AVPBooter can be sourced from Linux (section 2). The decision rests on what comes after sourcing:

1. **Nothing here can run.** The guest is an arm64 `VirtualMac2,1` platform. The only open machine model for it is QEMU `vmapple`, whose documentation requires an Apple Silicon host with HVF. The QEMU 11.0.3 build on this host lists no `vmapple` machine and only the `tcg` accelerator. Even a custom build would be an unproven TCG emulation of Apple's SoC glue (AIC, vmapple virtio variants, pointer authentication), with no public evidence it boots the current macOS. Sourcing parts does not change that.
2. **Licence.** Apple's macOS licence allows macOS virtualisation only on Apple-branded hardware. A Linux x86 farm running AVPBooter and macOS is outside that, whatever is technically possible. This is a legal question for the owner, not an engineering one, and it would need a yes before any work.
3. **9.INIX-050 already covered the need.** Verdict there: no compatibility route is required for the native build path, and the Mac oracle (`mac-vm-apple`) stays for reference runs. A Linux-hosted guest would not add a platform acceptance gate.
4. **The restore client is not the hard part, and not reachable alone.** Public work (vma2pwn, super-tart) shows VMA2 restores run as DFU plus an `idevicerestore`-style client against the VM, so the protocol is not secret. But it needs a running VMA2 with AVPBooter, which is point 1. Aux storage is then written by that restore (048 section 4); with TSS no longer a blocker (INIX-080), the layout is only worth reversing once a boot is possible.

## 2. AVPBooter provenance (measured)

- Source: public Cirrus image `ghcr.io/cirruslabs/macos-tahoe-vanilla:latest`, manifest `sha256:eeec54bfe1f076e27786c5d92b89187a05b1d109b5071eb2dcdf02d596e34640` (96 layers, 24.0 GB compressed disk layers).
- Method: the lazy layer reader of `scripts/sdk/lazy_sdks.py` (each layer is downloaded only when read, checked against its blob and uncompressed digests) plus the sealed-APFS reader `scripts/sim-x86-linux/apfs_sealed.py`. No disk image was reassembled. The reader needed the whole System volume index, which touched layers worth 637 842 226 bytes of blobs on disk (kept in a cache under `/var/tmp/inix-081`, deleted afterwards). IOWeight=10 scope.
- The container has six volumes. The sealed `Macintosh HD` (role 0x1, 458 734 files indexed) holds `/System/Library/Frameworks/Virtualization.framework/Versions/A/Resources/` with `AVPBooter.vmapple2.bin`, `AVPBooter.vresearch1.bin`, `AVPSEPBooter.vresearch1.bin`, `VZG11.fd` and `VZG21.fd`. The files are decmpfs type 8 (LZVN in the resource fork); `apfs_sealed.head` decodes only the first 64 KiB, so the probe decodes every block.
- Results (decoded size equals the decmpfs `usize`):

| File | Bytes | sha256 |
|---|---|---|
| `AVPBooter.vmapple2.bin` | 304 352 | `d311ca6992fcbb208a34ad12e23cf07c8a7dcf36c46b6b6bdfdbeca86f4198a4` |
| `AVPBooter.vresearch1.bin` | 305 928 | `7105d9d10486d928d3b8dc22ea3255c360bbdd2aed717fa06e75e16753fb4b6b` |

- Sanity: the file starts with arm64 code (`00 00 00 90 00 00 00 91 ...`) and contains the string `AVPBooter for vmapple2 Copyright 2007-2026, Apple Inc.` and `mBoot-18000.161.10`, the same iBoot version string seen in the 048 aux specimen.
- Not done: no run, no boot, no comparison against a Mac-made copy. The binary was deleted after hashing and is not committed (Apple firmware, third-party repackaged source; trust rests on the manifest digest as in `inix-006-sdk-extraction.md` section 7).
- Correction to 048: "only obtainable from a macOS install" is wrong. It is obtainable from a public tart image on Linux. The Mac itself is still needed to run it.

## 3. Public sources checked

- QEMU `docs/system/arm/vmapple.rst`: AVPBooter loaded with `-bios` from the framework Resources folder; aux storage is trimmed by 0x4000 bytes and attached as pflash plus `vmapple-virtio-blk-pci variant=aux`; Apple Silicon host with HVF; guests newer than macOS 12 are stated as not supported.
- vma2pwn (github.com/nick-botticelli/vma2pwn): arm64 macOS only, macOS 12.0.1 only, restores via super-tart `--force-dfu` and an `idevicerestore` fork. Shows the restore side is reachable with open tools, on a Mac.
- No Linux reimplementation of `VZMacOSInstaller` and no write-up of the restore ramdisk was found. UTM and tart both call `Virtualization.framework`; neither implements the platform.

## 4. Follow-up rows

None needed. Reopen only if the owner approves the licence position (point 2) and someone shows an upstream or fork QEMU booting a `vmapple2` guest under TCG. Then the first probe would be: run the AVPBooter above under that build and see whether it reaches iBoot.
