# 4.INIX-106 and 4.INIX-427: Xcode 27 runner and an old-OS guest on the Mac

Date: 2026-10-25. Verdict: both prepared in .cluster, neither runnable yet. The next step is a Mac maintenance window that import and image builds need, and that the rule "never take the Xcode 26 runner down" forbids doing unannounced. No actool oracle run with Xcode 27 and no old-OS run happened.

.cluster PR: https://github.com/DynacomSolutions/.cluster/pull/1816 (scale set `mac-vm-apple-xcode27`, recipe `monterey-xcode14-tart`, README "Xcode 27 runner and old-OS guest (not live)"). The .cluster board has no Mac-runner row for this; Mac work is its epic 75 (epic 106 there is "Default-branch CI tier"), so the coordinator needs to add one.

## Runner label (4.INIX-106)

`runs-on: [apple-builder, apple-xcode27]` (scale set `mac-vm-apple-xcode27`, max 1 VM, shares the Mac's 2-VM cap). It has no `mac-vm` label on purpose: a job matches a runner when its labels are a subset of the runner's, so `[legacy-mac-runner]` jobs (Xcode 26, about 10 workers) can never land on it. The Xcode 26 sets are unchanged. Not live until the import below.

Rows waiting on Xcode 27 use that label: 2.INIX-386, 4.INIX-379, 5.INIX-340, 7.INIX-419, 10.INIX-258 (iOS 27 runtime), 8.INIX-297 (macOS 27 host: guest is macOS Tahoe, so not a macOS 27 host; that row needs a separate answer).

Then `actool-oracle.yml` with `developer_dir` set to the Xcode 27 path inside the image (find it first: `ls /Applications`).

## Disk, measured

- Mac data volume 460 GiB, 320 GiB used, 114 GiB free with the thin Xcode 26 set cached (`ssh macbook-ops df`). The provider's disk guard saw 176 GiB free after evicting the fat 26.5 images and 122 GiB with the fat image cached (kubelet.log, 2026-10-25).
- `ghcr.io/cirruslabs/macos-tahoe-xcode@sha256:71d9dc1d...` (the pinned recipe): manifest annotation uncompressed disk 140000000000 bytes (130.4 GiB), 57.8 GiB compressed, 263 layers. The guest disk is already 140 GB; nothing to grow. The guard reserves the full size plus the 15 GiB floor, about 145.4 GiB.
- That fits only with every other cached image evicted (176 GiB). Next to the thin Xcode 26 set (about 84 GiB) it needs about 240 GiB; the Mac has 176 at most. So fat Xcode 26 and 27 cannot both stay cached. Proposed fix: import once, build a thin Xcode 27 data disk (about 50 to 60 GiB, like `xcode-disk-26.sh`), evict the fat image. Not built.
- `import-tart` and `build-image` refuse while a macOS Pod runs, evict cached images (re-pull at the 40 MB/s LAN cap) and need the Xcode 26 runner idle. The Cirrus image uses a password login; the provider needs an SSH key, so a `build-image` pass follows the import.

## Old OS (4.INIX-427)

- Why the 4.INIX-413 refusal does not apply to a guest: CoreSimulator says the iOS 14.5 runtime "is not supported on hosts after macOS 13.3.99". In a VM the host is the guest OS, so a macOS 12 or 13.3 guest on the macOS 26.5 host can accept it.
- Cirrus images checked on ghcr (anonymous): `macos-monterey-xcode:14` (macOS 12, Xcode 14, 70 GB disk, 34.0 GiB compressed, `sha256:f3aa26cc...`), `macos-ventura-vanilla:13.3` and `13.3.1` (no Xcode, so no `simctl`; 12.9 GiB, 50 GB disk), `macos-ventura-xcode:14.3.1` (41.5 GiB, 100 GB; its macOS build was not verified to be at most 13.3.99). Recipe added: `monterey-xcode14-tart`.
- Not tested: that Virtualization.framework on macOS 26.5 boots a macOS 12 guest through the fork, and that the 14.5 runtime installs and runs the 4.INIX-413 binary there. A macOS 12 or 13.3 guest also has Swift concurrency in the OS; the Swift 5.5 back-deployment case needs iOS 14.x inside the simulator, which is the runtime above.
- Follow-up rows: (a) maintenance window plus import, key-baking build and first Xcode 27 job; (b) thin Xcode 27 data disk; (c) boot the Monterey guest and run the 4.INIX-413 binary on iOS 14.5; (d) 8.INIX-297 needs a macOS 27 host, which this Mac does not offer.
