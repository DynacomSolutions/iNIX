#!/bin/bash
# hashmacro/build.sh WORK [hash] : build the DictMacros host plugin from the prebuilt swift-syntax objects of 3.INIX-085, compile use.swift for macOS
# with it twice-over callers; prints sha256 of use.o and the two expansions (Dictionary and Set order). With `hash` as second argument SWIFT_DETERMINISTIC_HASHING=1 in the caller (2.INIX-395: the plugin does not see it).
# 2.INIX-412: with `wrap` the plugin is wrap.sh, which sets the variable itself and execs DictMacros: the expansions are then identical in every compile.
set -eu
D=${D:-${INIX_DATA:-$HOME/.inix}}; TC=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin; REL=$D/toolchains/apple-macros-plugin/release
H=$(cd "$(dirname "$0")" && pwd); W=$1; mkdir -p "$W"
if [ ! -x "$W/DictMacros" ]; then
  mkdir -p "$W/cshims"; printf 'module _SwiftSyntaxCShims {\n  umbrella "%s"\n  export *\n}\n' "$D/toolchains/apple-macros-plugin/cshims-include" > "$W/cshims/module.modulemap"
  $TC/swiftc -parse-as-library -module-name DictMacros -I "$REL" -I "$W/cshims" -use-ld=lld -o "$W/DictMacros" "$H/Plugin.swift" $(cd "$REL" && ls *.o | grep -v "^\(AppIntentsMacros\|FoundationMacros\|SwiftDataMacros\|TipKitMacros\)\.o$" | sed "s#^#$REL/#")
fi
SDKB=${SDKB:-$D/inix-395/s/shared/sdks/darwin.artifactbundle}
PLUG=$W/DictMacros; [ "${2:-}" = wrap ] && { PLUG=$W/wrap.sh; sed "s#@WRAPPED@#$W/DictMacros#" "$H/wrap.sh" > "$PLUG"; chmod +x "$PLUG"; }
[ "${2:-}" = hash ] && export SWIFT_DETERMINISTIC_HASHING=1 || unset SWIFT_DETERMINISTIC_HASHING
$TC/swiftc -target arm64-apple-macos14 -sdk "$SDKB/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk" -resource-dir "$SDKB/resources/swift" -module-name Use -parse-as-library \
  -load-plugin-executable "$PLUG#DictMacros" -module-cache-path "$W/mc" -c "$H/use.swift" -o "$W/use.o"
sha256sum "$W/use.o" | cut -c1-16; strings -a "$W/use.o" | grep -o '^\(l_.str.[0-9.]*\)\?[a-z,]*alpha[a-z,;= ]*' | sed 's/^l_.str.[0-9.]*//' | tr '\n' ' '; echo
