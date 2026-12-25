#!/bin/bash
# pretranslate.sh OUT JOBS: run air2spv.py on every corpus library, a few at a time. Translation is CPU only; nothing here touches the GPU.
# Same environment as the runtime gives it on a device with shaderFloat64 (INIX_AIR_DIV=wide), plus the loop watchdog. Each library has a time limit.
OUT=$1; J=$2
W=<worktree-root>/inix-613/iNIX
mkdir -p "$OUT"
cd /var/tmp/inix-613/corpus
export INIX_AIR_DIV=wide OUT W
[ -z "$PLAIN" ] && export INIX_AIR_LOOP_LIMIT=1048576 INIX_AIR_CONTAIN=65535
ls -S *.metallib | xargs -d '\n' -P "$J" -I{} bash -c 'd="$OUT/{}"; mkdir -p "$d"; s=$(date +%s); timeout 3600 python3 -I "$W/scripts/metal-linux/air2spv.py" "/var/tmp/inix-613/corpus/{}" "$d" > "$d.log" 2>&1; echo "$? $(( $(date +%s)-s ))s {}"'
