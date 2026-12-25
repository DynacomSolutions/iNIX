# INIX-006: Linux-only extraction of current SDK inputs

Task: 2.INIX-006 in `TASKS.md`. Access date: **2026-10-17**. Everything ran on x86-64 Linux; no Apple hardware, hosted Mac or Mac-prepared archive was involved. Evidence record: `docs/research/evidence/inix-006-evidence.json` (schema `evidence-v1`). No SDK content is committed; the scripts write only under a work directory you choose.

## 1. Status per SDK

| SDK | Target (INIX-002) | Status | Source | Result |
|---|---|---|---|---|
| macOS | 27 (Xcode 27.1) | **Extracted** | Command Line Tools package from Apple's public software update catalogue, no login | `MacOSX27.0.sdk`, `SDKSettings.json` Version 27.0, `CanonicalName macosx27.0`, targets `iosmac` and `macosx` |
| iOS | 27.1 | **Needs owner download** | Xcode 27.1 `.xip` (Apple Developer login) | not held |
| tvOS, watchOS, visionOS | 27 | **Needs owner download** | same `.xip` | not held |
| All platforms, beta | 27.2 | **Needs owner download (optional)** | Xcode 27.2 beta `.xip` | not held |

Update 2026-10-17: section 7 obtains the iOS, tvOS, watchOS, visionOS and macOS 27.0 SDKs from a public third-party image of Xcode 27.0; the table above describes the Apple-primary route only.

Caveat for macOS: the package was published 2026-09-09, before Xcode 27.1 (2026-10-15). It is the newest macOS SDK in the public catalogue, but it is not proven byte-identical to the `MacOSX27.sdk` inside Xcode 27.1. Compare after the `.xip` is extracted (`inspect` prints per-SDK tree hashes).

## 2. Is there an unauthenticated Apple source for the other SDKs?

Checked 2026-10-17, plain requests only, no cookies or credentials:

| Source | Result |
|---|---|
| `https://download.developer.apple.com/Developer_Tools/Xcode_27.1/Xcode_27.1.xip` (and an `_Apple_silicon` name) | 302 to `https://developer.apple.com/unauthorized/` |
| Software update catalogue (`swscan.apple.com`, catalogue `index-26-15-...`, index date 2026-10-16) | 648 products; the only SDK-bearing packages are `CLTools_macOSNMOS_SDK.pkg` (macOS). No Xcode, iOS, tvOS, watchOS or visionOS SDK package. |
| Simulator runtime index `https://devimages-cdn.apple.com/downloads/xcode/simulators/index2.dvtdownloadableindex` (public, 200) | Lists iOS 27.1 and 27.0/27.2 beta simulator runtimes (and tvOS, watchOS, visionOS), delivered as `mobileAsset` cryptex disk images, `architectures: [arm64]`. These are runtime filesystems, not SDKs: no headers or `.tbd` stubs are expected (not verified by download; the `mobileAsset` catalogue at `mesu.apple.com` answers 403). |

Conclusion: no unauthenticated Apple-primary source was found for the iOS, tvOS, watchOS or visionOS 27 SDKs. They ship inside Xcode. This work does not try to get around the login. The row is `blocked_on_owner`.

Side findings for INIX-002 and later rows: the public index lists a stable **iOS 27.1 Simulator Runtime, build 24A94425** (`authentication: none`). That closes the "stable iOS 27.1 runtime unverified" gap at index level only (listed, not downloaded). All 27.x runtimes in the index are arm64 only. Index sha256 at retrieval: `aa2e0518b95223f8de060d00c29cdefcca54389d9250f369521f60428b5ae322`.

## 3. Scripts (`scripts/sdk/`)

Requires Python 3 and `bsdtar` (libarchive with xar and xz). xz chunks are decoded in Python, so there is no `xar` or `pbzx` dependency. Run large jobs under a memory limit, for example:

```
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 900 python3 -I scripts/sdk/sdkextract.py ...
```

| Command | Purpose |
|---|---|
| `sdkextract.py cltools --work DIR [--expect-sha256 H]` | Download the catalogue, pick the newest `CLTools_macOSNMOS_SDK.pkg` by `PostDate`, check its size against the catalogue, hash it, then `bsdtar -xOf pkg Payload` piped through the pbzx decoder into `bsdtar -x`. Writes `DIR/provenance.json`. |
| `sdkextract.py xip --xip FILE --work DIR [--expect-sha256 H] [--source-url U] [--retrieved-utc T]` | Same pipeline on the `Content` member of an Xcode `.xip` (a xar). Extracts only `Platforms/*/Developer/SDKs/*`, `version.plist` and platform `Info.plist`; the rest of Xcode is never written. Fails if no SDK results. |
| `sdkextract.py selftest --work DIR --source XCODE_APP` | Builds a small synthetic Xcode-format `.xip` (xar holding `Content` as pbzx over an odc cpio, plus `Metadata`) from SDKSettings files of an extracted Xcode, extracts it, then checks that a corrupted `Content` is rejected. Proves the pipeline, not real Xcode 27 content. |
| `sdkextract.py inspect --root DIR` | Per SDK: version, canonical name, supported targets, `SDKSettings.json` hash, tree hash (sha256 over sorted relative path and file hash; symlinks by target). |
| `make_evidence.py ...` | Builds the `evidence-v1` record from the provenance files and validates it when `jsonschema` is installed. |

The provenance file records source URL, catalogue URL, catalogue sha256 and index date, publication date (`PostDate`), retrieval time, archive size and sha256, every command (argv, exit code, log sha256) and the SDK versions.

## 4. Result: macOS 27.0 SDK

| Field | Value |
|---|---|
| Source URL | `https://swcdn.apple.com/content/downloads/58/48/082-83364-A_KCEBOO2NJS/0d2rj4y5ucjlkgcvqt6f6a4pergug5tu2b/CLTools_macOSNMOS_SDK.pkg` |
| Catalogue product | `082-83364`, `PostDate` 2026-09-09 18:59:09 UTC |
| Archive | 70,553,676 bytes, sha256 `d55351824fd17742fd6e1e7a252fa1028698f32147ee48be9a6b75442bf30575` (identical to the hash recorded by the earlier Linux toolchain probes) |
| Catalogue | sha256 `00c5f79413ffad8fce3ae2df275ebd7b63cb8312817d1a14689d2039c3bf1ce2`, index date 2026-10-16 20:23:47 UTC |
| Extraction | `bsdtar -xOf CLTools_macOSNMOS_SDK.pkg Payload`, pbzx decoder, `bsdtar -x`; 37,715 files in `MacOSX27.0.sdk` |
| `SDKSettings.json` | Version `27.0`, CanonicalName `macosx27.0`, DefaultDeploymentTarget `27.0`, sha256 `7b93ad7e534cc4b31c6a4e39d19b5e0288acf2168c2649479a796d1cb51939fb` |
| Tree sha256 | `3008c618d0deef60f91fa5426304418bacaedebef7a694c3d93536699d1cdd3f` |

Older package versions in the catalogue (2021 to 2026-06) are earlier macOS SDKs and are ignored.

## 5. Owner ask

Download with an Apple Developer login (browser, `developer.apple.com/download/all`):

1. **Xcode 27.1** (build 27A9275), `Xcode_27.1.xip`, to `<data-dir>/downloads/xcode-27.1/Xcode_27.1.xip`.
2. Optional: **Xcode 27.2 beta 3** (27B5038j) to `<data-dir>/downloads/xcode-27.2-beta/`, keeping Apple's file name.

Then, per file:

```
python3 -I scripts/sdk/sdkextract.py xip --xip <file> --work <downloads>/sdk-extract-006/xcode-27.1 --source-url <page or URL used> --retrieved-utc <YYYY-MM-DDTHH:MM:SSZ>
```

Budget about 40 GB free in the downloads area. Afterwards re-run `make_evidence.py --xip <work dir>`.

## 6. Limits

- The xip extractor has only been run on a synthetic fixture. A real Xcode 27 `.xip` may differ (for example in `Content` layout); the extractor fails closed (no SDKs, non-zero exit) rather than producing partial output.
- Answers to the INIX-002 gaps (`arm64e.x1` per platform, `arm64_32`, x86_64 simulator slices in 27 SDKs) need the owner download.
- Licensing is out of scope for this investigation.

## 7. Second route: Xcode 27.0 from the public Cirrus Labs tart image (done 2026-10-17)

No Apple login and no Mac. Source: `ghcr.io/cirruslabs/macos-tahoe-xcode:27`, anonymous pull. Manifest sha256 `71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601` (91,570 bytes), 263 layers (261 `disk.v2`, one config, one nvram), 62,088,299,593 compressed bytes, `uncompressed-disk-size` 140000000000, uploaded 2026-09-22T07:10:35Z. Only 144 distinct blobs back the 261 disk layers (identical layers repeat).

Provenance caveat: this is a **third-party repackaging of Apple's Xcode** (Cirrus Labs), not an Apple-primary download. Trust rests on the image digest, not on an Apple signature (the app's code signature was not checked). Version caveat: the image holds `/Applications/Xcode_27.app` = **Xcode 27.0, build 27A266a** (`CFBundleShortVersionString` 27.0, `CFBundleVersion` 25183.107.5, `ProductBuildVersion` 27A266a), not the current stable 27.1 (27A9275). So every SDK below is version 27.0, and iOS 27.1 is not covered. The Xcode `MacOSX.sdk` tree hash (`0fe6f5a3...`, 37,709 files) differs from the Command Line Tools one in section 4 (37,715 files).

Pipeline (`scripts/sdk/`):

1. `oras blob fetch` per distinct layer digest; sha256 of each blob equals its digest.
2. `tart_reassemble.py MANIFEST LAYERS OUT.img [START]`: each `disk.v2` layer is an Apple Compression `bv41` LZ4 stream (blocks may reference the previous 64 KiB; decoded through liblzfse/liblz4 `LZ4_decompress_safe_usingDict`), up to 512 MiB uncompressed, laid out in manifest order. The script verifies the blob digest, the `uncompressed-size` and the `uncompressed-content-digest` of every layer, and writes a sparse file (all-zero 4 MiB runs skipped). `START` resumes from a layer index. `--selftest` checks the block decoder and the sparse writer. Result: 140,000,000,000 byte image, 69 GB allocated.
3. GPT (read by 7-Zip 26.04): a 500 MiB iBoot system container and a 139,475,673,088 byte APFS container. 7-Zip 26.04 could not open that container ("Cannot open the file as [APFS] archive"), so `libfsapfs-python` 20260921 (`pyfsapfs`) was used. It lists six volumes (Macintosh HD, Preboot, Recovery, Update, Data, VM); Xcode is on `Data`.
4. `apfs_extract.py`: libfsapfs fails on LZFSE/LZVN-compressed files, so the script decodes `com.apple.decmpfs` and the resource fork itself (types 3, 7, 8, 11, 12, using `pyliblzfse` 0.4.1). It extracted only `Contents/Developer/Platforms/*.platform/Developer/SDKs` and each platform `Info.plist` (99,080 files, 2.9 GB). `--selftest` covers the decmpfs decoders.
5. `sdkextract.py inspect` produced the table below.

| SDK path (under `Platforms/`) | Version | CanonicalName | Files | `SDKSettings.json` sha256 | Tree sha256 |
|---|---|---|---|---|---|
| `AppleTVOS.platform/Developer/SDKs/AppleTVOS.sdk` | 27.0 | appletvos27.0 | 7725 | `dd3fc337c231e8078bb17a7ca56d3ff4547936e08671ddac31e1787f106cd38b` | `68399069d3de846c2fae37387419dbf7eca037854dc796b9c1516829a626c3b1` |
| `AppleTVSimulator.platform/Developer/SDKs/AppleTVSimulator.sdk` | 27.0 | appletvsimulator27.0 | 7480 | `c5c6ad1dc81fdf3e84a8947aee1346918c26ad47d8461efe6c3bc1641f0efff1` | `9e368705116336255b32e6d15734745d1f8ad00e1372e5c45f1896401dd555a5` |
| `DriverKit.platform/Developer/SDKs/DriverKit.sdk` | 27.0 | driverkit27.0 | 2202 | `b690f4f9406d044a459299f5f23f5e0d9c4ea9e232393909bae20aac3faa310e` | `7957ff8de46d3ae3ba9c993e8cb5cd2b2acb3dd0a53f7b9c9437eaa7c13297af` |
| `MacOSX.platform/Developer/SDKs/MacOSX.sdk` | 27.0 | macosx27.0 | 37709 | `7b93ad7e534cc4b31c6a4e39d19b5e0288acf2168c2649479a796d1cb51939fb` | `0fe6f5a33da31eda4b332c329f211d66a62c7667e19b1ce90e0588d207b6ab55` |
| `WatchOS.platform/Developer/SDKs/WatchOS.sdk` | 27.0 | watchos27.0 | 7191 | `5af382a87985f8cd0a536b9a865f173aba5d131d8fb7b3dcfeff842cc9c539c7` | `5bf8784dc6fc4c6646d65bfa904de61e5737bd9f1b793286aae3b37ff08af8ff` |
| `WatchSimulator.platform/Developer/SDKs/WatchSimulator.sdk` | 27.0 | watchsimulator27.0 | 6685 | `4913744b506f17b89a747f09ecc3495ca86db614a5d523c0498d5d4ae49cccc1` | `c79a16587fafe2c944db68c636eede0508cf88fa881abb52a45ff339d3137b91` |
| `XROS.platform/Developer/SDKs/XROS.sdk` | 27.0 | xros27.0 | 8327 | `d229bd0c4b2d201cd2e2e987bd1056512bfedacd4a2eea55c5819dc87868fed7` | `59be7f45f2063f68aead9c1c5de025dfd0280bd70cdbe94951c4bc44e7a988a1` |
| `XRSimulator.platform/Developer/SDKs/XRSimulator.sdk` | 27.0 | xrsimulator27.0 | 8504 | `e6bf56f7455934ca262efc0947daea8a7cf78015e0eff6bdd503bbcd6f8bd84b` | `ceeecc348401b684882b5f42ae1d1b0760fa85e471865d28023f145544d30344` |
| `iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk` | 27.0 | iphoneos27.0 | 8969 | `2227b37c40c85b24d2b9ade62cdf8f6a889f1ff36e79019a2d5136264768f112` | `73e9eb2119b553fedfac7863ba53167b98399707ab3025e454af4ec7f9598e74` |
| `iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk` | 27.0 | iphonesimulator27.0 | 9097 | `b8c86f02919d336244af1509b95b3bdaf9fd1151ee97ba188f5f77b301ed4a1e` | `96e4735d4f60f0b5c56cafb9c34b93e43cbe39c2121ab5b98b072ed2df9ebe0b` |

Each platform directory also holds a versioned copy (for example `iPhoneOS27.0.sdk`) that is a symlink to the same SDK. Hashes of the Xcode `Info.plist` and `version.plist`: `537783b4c639af6ee31208fe2ec12a40bacbb0fc8f5dd2820f54e03063c4dbe8` and `99aa0f4ffa738d03c9d86b273745d4a3945c7cdc7462221033fb807463d895e9`.

Cleanup: the layers, the reassembled disk and the APFS container were deleted after hashing. Kept in the work directory: the manifest, the layer digest list, run logs, `inspect.json` and the extracted SDKs.

Result for INIX-006: iOS, tvOS, watchOS, visionOS and macOS 27.0 SDKs are extracted. Remaining gap: 27.1 (the owner `.xip` route in section 5 is optional now) and a byte comparison against Apple's own 27.1 archive.

## 8. Extending the extraction beyond SDKs: platform developer frameworks (INIX-128, 2026-10-18)

The section 7 run kept only `Platforms/*/Developer/SDKs`, so XCTest, XCUIAutomation and Testing (which are not in any SDK) were missing. Row 5.INIX-128 repeated the route and kept a second subtree. Same image, same manifest (sha256 `71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601`, identical to the stored copy).

1. `oras blob fetch` of the 144 distinct disk-layer digests (58.8 GB), under a cgroup (`MemoryHigh=8G`, `MemoryMax=12G`) with `ionice -c3 nice -n19`. `oras` verifies each digest on fetch.
2. `tart_reassemble.py` again checked every layer's blob digest, uncompressed size and uncompressed content digest (261 of 261 `ok`) and wrote the 140 GB sparse image (71.7 GB allocated).
3. `apfs_extract.py` now reads the GPT itself and opens the `Container` partition through a window object, so the earlier partition-carving step is gone. The Xcode in the image is `/Applications/Xcode_27.app` (27A266a), not `Xcode.app`. Subtree and globs, relative to `Contents/Developer`: `Platforms/*.platform/Developer/Library/Frameworks`, `Platforms/*.platform/Developer/usr/lib` and `Platforms/*.platform/Developer/Library/PrivateFrameworks/{XCTestCore,XCUnit,XCTAutomationSupport,XCTestSupport}.framework`. Result: 2252 files, 426,852,012 bytes, in `downloads/xcode-27-cirrus/platform-dev/`. The list of per-file hashes (`platform-dev.sha256sum`, sha256 `e861d4b45b9826df5ff1e9f628c243f236d5a8987367c10b7c688fab0eb83377`) is the input hash in the INIX-128 evidence record.
4. Not extracted on purpose: the other private frameworks of the simulator platform (Interface Builder and asset catalogue tooling), `usr/bin`, and Xcode's own `Library/Frameworks` (`Python3.framework`, `XcodeKit.framework`), which hold no test framework.
5. Deleted afterwards (only files this run created): the layers and the reassembled disk image, 135 GB freed according to `df`. Kept: the manifest, the digest list, the logs, `inspect.json`, the SDKs and `platform-dev`.

Versions found (identical on iOS, iOS simulator, tvOS, macOS; arm64 and arm64e, plus x86_64 on macOS): XCTest, XCUIAutomation, XCTestCore, XCUnit, XCTAutomationSupport and XCTestSupport are `CFBundleShortVersionString` 16.0, build 25228; Testing is 1.0, build 2084. Per-framework hashes are in `docs/research/inix-128-xctest.md`.
