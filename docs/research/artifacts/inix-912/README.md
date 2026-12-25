# 10.599 Mac reference for the PingApp screen

The reference records PingApp from `examples/xcodegen-protobuf` on an iPhone 17 Pro (`iPhone18,1`) with iOS 27.0.

[`mac-pingapp-48939601537.png`](mac-pingapp-48939601537.png) is the 1206 × 2622 capture. Its SHA-256 is `e1c1c628e578f17e8c1d7f94b2b114c99fe0f24aa1d9e73c4f8d6b51755d43ab`. [Mac capture job](https://github.com/DynacomSolutions/iNIX/actions/runs/48939601537/job/150521681576)

1. Dispatch `mac-parity-regression.yml` with `mac_runner=xcode27` and `pingapp_reference=true`. Find the **Capture the PingApp reference on iOS 27** step.
2. Remove the log timestamps from the lines between `--- ping.png base64` and `--- end base64`.
3. Decode those lines with `base64 -d`. Check the printed SHA-256 and confirm the 1206×2622 PNG shows PingApp.
4. Commit the PNG here as `mac-pingapp-RUNID.png`, using the run ID.
5. Check `sample consumer (pingshot)` in the consumer setup workflow. Its `pingshot-*` artefact contains the Linux screenshot and the comparison report.

On a mismatch, the job log reports whether PingApp emitted its rendered-frame signal and how many unmasked pixels are opaque black. If the artefact is unavailable, decode the base64 lines between the preview markers after removing the log timestamps. The preview omits the masked rows. The logged SHA-256 identifies the original Linux PNG.

The comparison requires at least 99% of pixels to fall within 8/255 per channel. It excludes the top 180 rows.
The high-contrast pixels in the centre label region must also have at least 98% overlap, measured against the union of both images' foreground pixels.
