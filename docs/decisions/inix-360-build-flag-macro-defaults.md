# INIX-360: default for build-flag macros in SDK headers (reconcile)

Draft for owner approval. Date: 2026-10-23. Row: 5.INIX-360 in `TASKS.md`.

## Question

When an SDK header tests a macro that only a build command line sets (`USE_ARKIT_PUBLIC_HEADERS`), should `scripts/inventory/sdk_reconcile.py` treat it as unknown, as 1, or as 0?

## Evidence

- `ARKit.framework/Headers/ARSession.h` (Xcode 27.0 iPhoneOS SDK) opens with `#if (defined(USE_ARKIT_PUBLIC_HEADERS) && USE_ARKIT_PUBLIC_HEADERS) || !__has_include(<ARKitCore/ARSession.h>)` and ends with `#else #import <ARKitCore/ARSession.h>`.
- `ARKitCore.framework` sits in `System/Library/SubFrameworks/`, so the `__has_include` is true. The flag alone decides the branch.
- Both branches declare the same `ARSession`, `API_AVAILABLE(ios(11.0))`. A diff of the two header bodies differs only in two `#import` paths.
- `scripts/inventory/sdk_reconcile.py` (docstring and `BUILTIN`) keeps such a name unknown, so one cell is flagged: `ios` in `arkit` of `docs/research/inix-201-sdk-availability.json` ("only under a condition the parser cannot evaluate"). The inventory row (`inix-003-api-inventory.csv`, `arkit`) already says 11.0.
- The reconcile reads only `Frameworks/*.framework/Headers`, not `SubFrameworks`.

## Options

1. **Keep unknown (status quo).** No code change. One cell keeps a standing caveat, and any future flag-gated header repeats it.
2. **Per-macro default table, undefined means 0.** Matches the C rule that an undefined name in `#if` is 0 and `defined()` is false, and matches a build with no `-D`. The ARKit block turns inactive, so the declaration must be read from the `#else` target, `SubFrameworks/ARKitCore.framework/Headers/ARSession.h`.
3. **Default to 1 (public-header copy).** Needs no spec change, but invents a build flag that stock Xcode never sets, so the cell would describe a configuration nobody builds.

## Recommendation

Option 2. This needs no owner judgement: it follows from the C standard and from the header's own `#else` branch, and the result (iOS 11.0) is identical under every choice, so no cell value moves. Only the caveat goes.

## What implementing it changes

- `scripts/inventory/sdk_reconcile.py`: add a documented table `BUILD_FLAG_DEFAULTS = {"USE_ARKIT_PUBLIC_HEADERS": 0}` with a one-line reason per entry, merged into the macro environment in `pp_active` next to `BUILTIN`; update the docstring shortcut note. A name not in the table stays unknown.
- `docs/research/inix-201-sdk-symbols.json`: the `arkit` entry gains `"headers": ["System/Library/SubFrameworks/ARKitCore.framework/Headers/ARSession.h"]` (the existing `headers` key; paths missing from an SDK are skipped, so other platforms are unaffected).
- `--self-test`: assert the ARSession block is inactive with the default, an unlisted macro stays unknown, and the ARKitCore header is found.
- Regenerate `inix-201-sdk-availability.json` with `generate --sdks` against the Xcode 27.0 SDKs. Expected diff: the `ios` `why` loses "only under a condition the parser cannot evaluate"; no CSV cell changes.
- Not changed: workflows, runners, any other framework.

## Not checked

The `generate` run was not performed for this draft. The expected diff comes from reading the headers in `.data/.../downloads/xcode-27-cirrus/sdks`.
