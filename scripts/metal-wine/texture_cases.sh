#!/bin/bash
# 4.INIX-409: run every case of examples/texture-fixtures/cases.txt through a TextureConverter. The same file runs on Linux (the DEVELOPER_DIR stand-in, Apple's .exe under offline Wine)
# and on the macOS oracle (Apple's native tool), so the two outputs can be compared (texture_measure.py compare).
#   texture_cases.sh TEXTURECONVERTER FIXTURE_DIR OUT_DIR
# Writes OUT_DIR/NAME.ktx2 (when the case writes one), OUT_DIR/NAME.log (the tool's output) and OUT_DIR/results.txt ("NAME rc=N"). Always exits 0: a failing case is a result.
# Every cmp-* case that wrote a texture is also decompressed to OUT_DIR/dec/NAME.ktx2 (RGBA8; ARM for ASTC, NVTT for BC and ETC2, the decompressors that work without a GPU) so that texture_measure.py quality can score it.
set -u
TC=$1; IN=$2; OUT=$3; CASES=${4:-$IN/cases.txt}; mkdir -p "$OUT"; : > "$OUT/results.txt"
while IFS='|' read -r name input args; do
  case $name in ''|\#*) continue;; esac
  # shellcheck disable=SC2086
  "$TC" $args --output="$OUT/$name.ktx2" "$IN/$input" > "$OUT/$name.log" 2>&1; echo "$name rc=$?" >> "$OUT/results.txt"
  case $name in cmp-*) if [ -s "$OUT/$name.ktx2" ]; then
    mkdir -p "$OUT/dec"; dc=NVTT; case $args in *compression_format=ASTC*) dc=ARM;; esac
    "$TC" --mode=decompress --decompressor=$dc --decompression_format=RGBA8 --decompressed="$OUT/dec/$name.ktx2" "$OUT/$name.ktx2" > "$OUT/dec/$name.log" 2>&1; echo "dec/$name rc=$?" >> "$OUT/results.txt"
  fi;; esac
done < "$CASES"
