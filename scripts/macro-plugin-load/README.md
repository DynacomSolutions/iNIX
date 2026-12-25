# macro-plugin-load: use the Linux Apple-macros plugin without per-build flags (3.INIX-098)

Research note: `docs/research/inix-098-macro-plugin-load.md`.

- `make_macro_bundle.py --bundle B --plugin AppleMacrosPlugin --out DIR`: writes a copy of a Darwin Swift SDK bundle
  (symlinks plus a few real files; `B` is never written) with `lib<Module>.so` markers for `SwiftDataMacros`,
  `TipKitMacros`, `AppIntentsMacros` and `FoundationMacros` in every platform plugin directory, the plugin binary, and a
  `swift-plugin-server` that is `macro_dispatch.py`. Self-test: `python3 -I make_macro_bundle.py --self-test`.
- `macro_dispatch.py`: routes by module, or by `<module>.<type>` (3.INIX-556: `PreviewsMacros.KitViewMacro`), between the plugin and the bundle's `OpenAppleMacrosServer`. An optional `env` object in `macro-dispatch.json` is passed to the backends (the frontend starts the server with an empty environment); `make_macro_bundle.py --previews-xcode 26` uses it for the Xcode 26 `#Preview` text.
- `build-cell.sh`, `ingest_cell.py`, `negative.sh`, `run-all.sh`, `make_evidence.py`: the proof cells and the evidence record.

Use: `swift build --swift-sdks-path <parent of DIR> --swift-sdk arm64-apple-ios` with no `-Xswiftc` plugin flag.
To also serve the Swift Build backend with clang headers, run `scripts/swiftbuild/make_swift_sdk.py` first and pass its output as `--bundle`.
