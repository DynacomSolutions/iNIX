# INIX-387: signing fat64 Mach-O files on Linux

Task: 3.INIX-387. Date 2026-10-22. rcodesign 0.29.0, Apple tools on `mac-vm-apple` (macOS 26.0, Xcode 26.0). Follows `inix-355-rcodesign-fat.md`.

## 1. Decision

Route (a): the `codesign` stand-in (`scripts/swiftbuild/standins/codesign.py`, `sign_fat64()`) splits a fat64 file into its slices, signs each as a thin file with the same options (the temporary file keeps the original name, so the default identifier is the same), then writes the fat64 header again (`0xcafebabf`, same slice order, each slice's own alignment, slices at the next aligned offset after the header, CPU type, subtype and reserved fields kept). A failing slice leaves the original file untouched. Route (b), a patched apple-codesign, was not taken: it needs a Rust build of rcodesign pinned in `toolchains/` and a fat64 reader and writer in a third-party crate; the stand-in is about 15 lines.

The fat64 refusal is gone. The hidden-arm64 refusal stays (Apple codesign rejects that file too). A bundle whose main binary is fat64 still fails with a message naming INIX-387; no caller signs such a bundle.

Self-test: `test_codesign_fat64_and_hidden_arm64` (`swiftbuild-standins-selftest`) signs a fat64 file with a fake rcodesign that appends to each slice: both slices come back in order with their CPU types, alignment 2^2 and the appended bytes, the mode is kept, and a failing rcodesign leaves the file byte for byte as it was. With the real rcodesign 0.29.0, `fat64.dylib` of 3.INIX-229 signs (exit 0), `llvm-lipo -info` lists `x86_64 arm64`, `rcodesign print-signature-info` finds a signature in both slices, and a second sign works. Hidden arm64 files still exit 1.

## 2. Apple oracle: a correction to INIX-355

`codesign-verify-inix-355.yml`, final run 39700908647 (output in `artifacts/inix-387/mac-run-39700908647.txt`; the committed file is `artifacts/inix-387/fat64-signed.dylib`, sha256 `696cc23d...fadaa`).

| Check | Result |
|---|---|
| `lipo -info`, `lipo -archs` on the Linux-signed fat64 file | `x86_64 arm64`: both slices kept |
| `codesign --verify --strict -vvv` on each thin slice (`lipo -thin`) | valid on disk, satisfies its Designated Requirement; `codesign -d`: `Mach-O thin`, `flags=0x2(adhoc)` |
| `lipo -create` (32-bit fat) from the two Linux-signed slices, then `codesign --verify --strict -vvv` | valid, `lipo -archs` `x86_64 arm64` |
| `codesign --verify --strict -vvv` on the Linux-signed fat64 file | **rc 1, `code object is not signed at all`** |
| the same on a fat64 file that Apple made from slices Apple's `codesign` signed (`lipo -create -fat64`) | **rc 1, same message** |
| Apple `codesign --force --sign -` on a fat64 file | rc 0, **file bytes unchanged** (same sha256); the signature goes to extended attributes `com.apple.cs.CodeDirectory`, `.CodeRequirements`, `.CodeSignature`; verify then passes, only while the attributes stay |

So the 3.INIX-355 finding "Apple codesign signs fat64 and keeps both slices" was true only in that sense. Apple's `codesign` does not read a fat64 file as Mach-O at all: it treats it as a plain file and keeps the signature in xattrs, and it reports a fat64 file with embedded slice signatures as unsigned, whoever signed the slices. The requested proof that Apple `codesign --verify --strict -vvv` accepts the Linux-signed fat64 file cannot exist; no signed fat64 file passes it unless the xattrs came along. What is proven: Apple reads both slices (lipo), accepts each Linux-signed slice, and accepts them joined in a 32-bit fat file. Whether dyld or the kernel loads a fat64 file with embedded slice signatures was not tested (a signed fat64 library is an unusual input; the stand-in's output equals Apple's own `lipo -fat64` of signed slices).

Option for the owner: when every slice offset and size fits in 32 bits (always, for libraries), the stand-in could write a 32-bit fat header instead. Apple's verify accepts that. It changes the file format the caller gave, so it was not done.

## 3. Limits

- Alignment: a slice moves only if its aligned offset after the header differs; padding is zeroes. Offsets are not copied from the input, so a file with unusual gaps is laid out compactly.
- At most 64 entries and alignment up to 2^30; anything else fails as a damaged header.
- `--deep` and bundles: nested fat64 code is not looked at (as for the hidden-arm64 check).
