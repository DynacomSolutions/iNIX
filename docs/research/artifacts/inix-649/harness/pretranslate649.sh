#!/bin/bash
# pretranslate649.sh REPO CORPUS OUT JOBS MODE: run air2spv.py on every corpus library, a few at a time. CPU only; nothing here touches the GPU.
# Environment as the runtime gives it on a device with shaderFloat64 (INIX_AIR_DIV=wide), plus the mode:
#   plain   no safety mode (the shipping path today)
#   bounds  INIX_AIR_BOUNDS=1 (the shipping path with INIX_MTL_BOUNDS=1)
#   run     INIX_AIR_BOUNDS=2 and the loop watchdog: what the corpus GPU run uses (clamped accesses and watchdog stops are reported)
REPO=$1 CORPUS=$2 OUT=$3 J=$4 MODE=$5
mkdir -p "$OUT"
export INIX_AIR_DIV=wide OUT REPO CORPUS
unset INIX_AIR_CONTAIN INIX_AIR_LOOP_LIMIT INIX_AIR_BOUNDS
case "$MODE" in plain) ;; bounds) export INIX_AIR_BOUNDS=1 ;; run) export INIX_AIR_BOUNDS=2 INIX_AIR_LOOP_LIMIT=1048576 ;; *) echo "mode?"; exit 2 ;; esac
cd "$CORPUS" && ls -S *.metallib | xargs -d '\n' -P "$J" -I{} bash -c 'd="$OUT/{}"; mkdir -p "$d"; s=$(date +%s); timeout 3600 python3 -I "$REPO/scripts/metal-linux/air2spv.py" "$CORPUS/{}" "$d" > "$d.log" 2>&1; echo "$? $(( $(date +%s)-s ))s {}"'
