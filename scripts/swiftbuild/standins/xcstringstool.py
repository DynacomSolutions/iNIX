#!/usr/bin/env python3 -I
"""Linux `xcstringstool` stand-in for Swift Build (3.INIX-078), backed by scripts/l10n/l10n.py (4.INIX-020, byte-compared in 4.INIX-086).

Invocations Swift Build 6.4.1 makes (XCStrings.xcspec, XCStringsCompiler.swift):
  xcstringstool compile [--dry-run] [-l LANG]... [--force-build-all-strings] --output-directory DIR FILE.xcstrings
      --dry-run prints the files a real run would write, one absolute path per line, and writes nothing (Swift Build declares them as task outputs).
  xcstringstool generate-symbols --language swift --output-directory DIR FILE.xcstrings
      writes DIR/GeneratedStringSymbols_<table>.swift, equal to Xcode 26.0's file for the keys symbols.string_symbols supports (it fails on the rest).
The output is UTF-8 text (.strings) and XML plist (.stringsdict): Swift Build then runs builtin-copyStrings over it (CopyStringsFile, --outputencoding binary),
which cannot read a binary plist and writes the bundle's final binary form itself. STRINGS_FILE_OUTPUT_ENCODING overrides the encoding for standalone use.
Errors are `FILE: error: MESSAGE`, the form Swift Build's StringCatalogCompilerOutputParser reads.
"""
import json, os, re, sys
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../../l10n")]
import l10n
from common import die, parse_args
import symbols  # 3.INIX-122: Xcode 26.0 symbol file rules

VALUED = {"--output-directory", "-l", "--language"}
FLAGS = {"--dry-run", "--force-build-all-strings"}


def load(path):
    try: return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as e: die(path, f"cannot read string catalogue: {e}")


def compile_plan(path, outdir, langs):
    """{output path: (kind, payload)} for the languages requested (all when none)."""
    try: res = l10n.compile_xcstrings(load(path))
    except l10n.L10nError as e: die(path, str(e))
    table, plan = os.path.splitext(os.path.basename(path))[0], {}
    for lang, parts in res.items():
        if langs and lang not in langs: continue
        for kind, ext in (("strings", "strings"), ("stringsdict", "stringsdict")):
            if parts[kind]: plan[os.path.join(os.path.abspath(outdir), f"{lang}.lproj", f"{table}.{ext}")] = (kind, lang, parts[kind])
    return plan


def main(argv):
    if not argv or argv[0] not in ("compile", "generate-symbols"): die("xcstringstool", "usage: xcstringstool compile|generate-symbols ... (INIX-078 stand-in)")
    o, files = parse_args(argv[1:], VALUED, FLAGS, "xcstringstool")
    if len(files) != 1: die("xcstringstool", "exactly one .xcstrings input is required")
    src, outdir = files[0], (o.get("--output-directory") or [None])[-1]
    if not outdir: die(src, "--output-directory is required")
    if argv[0] == "generate-symbols":
        if (o.get("--language") or ["swift"])[-1] != "swift": die(src, "only --language swift is supported (INIX-078 stand-in)")
        cat = load(src); os.makedirs(outdir, exist_ok=True)
        table = os.path.splitext(os.path.basename(src))[0]
        try: text = symbols.string_symbols(table, cat)
        except symbols.Unsupported as e: die(src, f"unsupported string symbol generation: {e} (INIX-122)")
        open(os.path.join(outdir, f"GeneratedStringSymbols_{table}.swift"), "w", encoding="utf-8", newline="").write(text)
        return 0
    plan = compile_plan(src, outdir, set(o.get("-l", [])))
    if "--dry-run" in o:
        print("\n".join(sorted(plan))); return 0
    enc = os.environ.get("STRINGS_FILE_OUTPUT_ENCODING", "UTF-8")
    if enc not in ("binary", "xml16", "UTF-8", "UTF-16"): die(src, f"unsupported STRINGS_FILE_OUTPUT_ENCODING '{enc}'")
    for path, (kind, lang, payload) in plan.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            if kind == "stringsdict":
                errs, _ = l10n.validate_stringsdict(payload, lang, strict_other=False)
                if errs: die(src, f"{lang}: generated stringsdict invalid: {errs}")
            data = l10n.dump_strings(payload, enc) if kind == "strings" else l10n.dump_plist(payload, enc)
        except l10n.L10nError as e: die(src, str(e))
        open(path, "wb").write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
