#!/bin/bash
# 10.INIX-705: the Mac half of the lldb comparison. Xcode's lldb runs the same batch commands on the committed test program
# (docs/research/artifacts/inix-705: dbg705, its dSYM and source, built by scripts/darwinuser/lldb705.py build) that
# scripts/darwinuser/lldb705.py runs under dxrun. Called from scripts/signing/vm_arm64e_pac.sh with the checkout ($1) and a
# scratch directory ($2). The program is re-signed ad hoc with get-task-allow so that debugserver may take its task port.
# debugserver's own log (LLDB_DEBUGSERVER_LOG_FILE) comes back too: the Mach calls and exceptions it made, as reference.
R=$1; W=$2; D=$R/docs/research/artifacts/inix-705
echo "##### INIX-705 lldb"
[ -f "$D/dbg705" ] || { echo "no $D/dbg705"; exit 0; }
L=$W/l705; mkdir -p "$L"; cp -R "$D/dbg705" "$D/dbg705.dSYM" "$D/dbg705.c" "$L/"
cat > "$L/ent.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>com.apple.security.get-task-allow</key><true/></dict></plist>
PL
echo "--- codesign"; codesign -s - -f --entitlements "$L/ent.plist" "$L/dbg705" 2>&1; echo "rc=$?"
echo "--- DevToolsSecurity -status"; DevToolsSecurity -status 2>&1
echo "lldb $(xcrun --find lldb)"; xcrun lldb --version
cd "$L" || exit 0
for i in 1 2; do
  echo "=== lldb705 run $i"
  LLDB_DEBUGSERVER_LOG_FILE=$L/ds$i.log LLDB_DEBUGSERVER_LOG_FLAGS=0x363e perl -e 'alarm 240; exec @ARGV' xcrun lldb -b \
    -o "b main" -o "process launch" -o "register read pc" -o "next" -o "frame variable value" -o "next" -o "frame variable value argc" \
    -o "si" -o "register read pc" -o "process continue" dbg705 > "$L/out$i" 2> "$L/err$i"
  echo "rc=$?"
  sed 's/^/  out /' "$L/out$i"
  sed 's/^/  err /' "$L/err$i" | head -40
done
echo "=== lldb705 pwd $PWD"
echo "=====INIX-705-DSLOG $(wc -l < "$L/ds1.log" 2>/dev/null)====="
head -4000 "$L/ds1.log" 2>/dev/null
echo "=====INIX-705-DSLOG-END====="
