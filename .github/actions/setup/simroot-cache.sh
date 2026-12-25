#!/bin/sh
# 10.INIX-825: the iOS simulator runtime of the dxrun component (SIMROOT, scripts/ci/simroot-inputs.sh) without its non-English localisations, as
# 4 zstd layers that are fetched and unpacked in parallel. The full runtime is 2 layers (8.1 GB) unpacked one after the other into 577k files, 74 % of
# them non-English .lproj content; its cold pull took 78-88 s on a quiet node and 199 s under load, the slowest part of cold setup.
# Usage: simroot-cache.sh tag       the trimmed artefact's tag suffix (simroot key and a hash of simroot_trim.py)
#        simroot-cache.sh pack      (iNIX CI, push account) push ci/inix-simroot-trim:0.0.0-TAG from the full runtime, unless it is there, then have the
#                                   CI node's replica sync it
#        simroot-cache.sh pull      prints the folder that holds RuntimeRoot/ and Developer/ (what simroot-inputs.sh pull prints)
# Environment: ROOT (a folder with bin/oras, the replica shim), REG, INIX_SIMROOT_ROOT as setup.sh sets them; INIX_SIM_LOCALES (en, the default:
#   the trimmed runtime; all: the full runtime, for consumers that test other locales; docs/consumer-ci.md); INIX_SIMROOT_TRIM_CACHE (default
#   inix-simroot-trim in INIX_NODE_CACHE, else in the folder of the job).
#   pack reads the root this job built (INIX_SIMROOT_ROOT/root, 13.INIX-905) when it has the simroot key and is complete; else it pulls (simroot-inputs.sh pull).
#   pull: scripts/ci/root-unpack.sh simroot-trim: one unpack per node and tag (flock), each layer to a file with blob-fetch.sh, all 4 at once, with
#   root-unpack's progress lines and resume; files made read-only; the 2 newest other trees of the node kept. When the trimmed artefact is missing
#   (an iNIX ref whose CI has not packed it) the full runtime is pulled instead (root-unpack.sh simroot).
# 14.INIX-809: pack also reads a root in the .simruntime layout (scripts/ci/simroot-layout.sh): same layers, member names RuntimeRoot/...
#   (simroot_pack_lists.py and tar --transform). simroot_trim.py is not changed, so the tag is the same.
# simroot-inputs.sh is not changed by this: its text is in its key, and a change rebuilds the runtime from the Cirrus image.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF")
. "$(dirname "$(dirname "$(dirname "$HERE")")")/scripts/ci/common.sh"
SR=$(dirname "$(dirname "$(dirname "$HERE")")")/scripts/ci/simroot-inputs.sh
SK=$(sh "$SR" key)
H=$(printf '%s\nzstd -3 tar layers\n' "$(cat "$HERE/simroot_trim.py")" | sha256sum | cut -c1-8); TN=inix-simroot-trim; TT=0.0.0-$SK-$H
LT=application/vnd.inix.simroot-trim.layer.v1.tar+zstd

case "${1:-}" in
tag) echo "$SK-$H" ;;
pack)
  if oras manifest fetch --plain-http "$REG/ci/$TN:$TT" >/dev/null 2>&1; then echo "inix setup: ci/$TN:$TT already there"
  else
    # 13.INIX-905: when this job has just built the runtime (the simroot job's build step, a cache miss), trim that local root; the pull (544 s of unpack on
    # the cold run 45198423201) is for a cache hit, a build another job pushed first, or a root of another key. The local root gets what the pull gives: files
    # without write permission (the pull's chmod a-w), so the layers carry the same members, modes and bytes as from the pull. INIX_SIMROOT_PACK_FROM=pull forces the pull.
    LR=${INIX_SIMROOT_ROOT:-$ROOT}/root
    # A non-root tar (the pull) applies the umask and drops setuid, setgid and sticky bits. The local root gets the same below; for a umask other than 022 the pull runs.
    LOCALOK=
    if [ "${INIX_SIMROOT_PACK_FROM:-local}" = local ]; then
      if [ "$(id -u)" = 0 ]; then LOCALOK=1; else [ "$(umask)" = 0022 ] && LOCALOK=1; fi
    fi
    if [ -n "$LOCALOK" ] && [ -f "$LR/.inix-simroot" ] && grep -q "^key $SK\$" "$LR/.inix-simroot" \
       && [ -f "$LR/RuntimeRoot/System/Library/CoreServices/SystemVersion.plist" ] && [ -d "$LR/Developer/Library/Frameworks/XCTest.framework" ]; then
      echo "inix setup: trimming the local root $LR (built by this job, key $SK), no pull"
      [ "$(id -u)" = 0 ] || find "$LR" ! -type l -exec chmod ug-s,o-t,go-w {} +
      find "$LR" -type f -perm /222 -exec chmod a-w {} +
      D=$LR
    else
      echo "inix setup: no usable local root of key $SK in $LR (cache hit, built by another job, or INIX_SIMROOT_PACK_FROM=pull): pulling it"
      D=$(sh "$SR" pull)
    fi
    W=${CI_SCRATCH:-${TMPDIR:-/tmp}}/simroot-trim-pack; rm -rf "$W"; mkdir -p "$W/meta"
    # 14.INIX-809: a root in the .simruntime layout (RuntimeRoot is a symlink) is listed by simroot_pack_lists.py under its real folder; tar then names
    # the members RuntimeRoot/... again (--transform), so the layers are the same as from a plain root
    if [ -L "$D/RuntimeRoot" ]; then
      P=$(readlink "$D/RuntimeRoot"); python3 -I "$HERE/simroot_pack_lists.py" "$D" "$W" "$P"; TR="--transform=s,^$P,RuntimeRoot,"
    else python3 -I "$HERE/simroot_trim.py" "$D" "$W"; TR=; fi
    # sorted lists: the layers are the same bytes from the local root and from the pull (os.walk gives the order of the folder, which differs between two trees)
    for l in "$W"/layer-*.list; do LC_ALL=C sort -z "$l" > "$l.sorted" && mv "$l.sorted" "$l"; done
    printf 'tag %s\nlocales en (non-English .lproj dropped where an English one stays; simroot_trim.py)\n' "$SK-$H" > "$W/meta/.inix-simroot-trim"
    touch -d @0 "$W/meta/.inix-simroot-trim"   # a fixed mtime: the marker was the one member that differed between two packs of the same root
    pids=; i=0
    for l in "$W"/layer-*.list; do
      n=${l##*/layer-}; n=${n%.list}
      if [ "$n" = 3 ]; then
        (tar -C "$W/meta" -cf - .inix-simroot-trim -C "$D" $TR --null --no-recursion -T "$l" | zstd -q -T0 -3 > "$W/layer-$n.tar.zst") &
      else
        (tar -C "$D" $TR --null --no-recursion -T "$l" -cf - | zstd -q -T0 -3 > "$W/layer-$n.tar.zst") &
      fi
      pids="$pids $!"
    done
    for p in $pids; do wait "$p"; done
    ls -l "$W"/*.tar.zst
    (cd "$W" && oras push --plain-http "$REG/ci/$TN:$TT" layer-0.tar.zst:$LT layer-1.tar.zst:$LT layer-2.tar.zst:$LT layer-3.tar.zst:$LT)
    rm -rf "$W"
    # the local root is writable again (a later build in the same ROOT writes its marker file)
    [ "$D" != "$LR" ] || find "$LR" -type f -exec chmod u+w {} +
  fi
  # the pull-through replica syncs an image on its first manifest request; make that request now, not in a consumer's first job
  RP=${INIX_CI_REGISTRY_READ:-}
  if [ -n "$RP" ] && [ -x "$ROOT/bin/oras.real" ]; then
    printf %s "$REGISTRY_PASSWORD" | "$ROOT/bin/oras.real" login $(plain_flag "$RP") -u "$REGISTRY_USER" --password-stdin "$RP" >&2
    if m=$(timeout 480 "$ROOT/bin/oras.real" manifest fetch $(plain_flag "$RP") "$RP/ci/$TN:$TT"); then
      ok=1
      for l in $(echo "$m" | python3 -I -c 'import json, sys; print(" ".join(x["digest"] for x in json.load(sys.stdin)["layers"]))'); do
        timeout 300 "$ROOT/bin/oras.real" blob fetch $(plain_flag "$RP") --descriptor "$RP/ci/$TN@$l" >/dev/null || ok=
      done
      [ -n "$ok" ] && echo "inix setup: replica $RP holds ci/$TN:$TT" || echo "inix setup: replica $RP lacks a layer of ci/$TN:$TT (consumers fall back to the primary)" >&2
    else echo "inix setup: replica $RP has not synced ci/$TN:$TT yet (consumers fall back to the primary)" >&2; fi
  fi ;;
pull)
  # 10.INIX-825 on 10.INIX-848: scripts/ci/root-unpack.sh simroot-trim (progress, stall resume, a cancelled job's layers kept, the 4 layers in
  # parallel); exit 3 there means no trimmed artefact for this ref: the full runtime (root-unpack.sh simroot)
  RU=$(dirname "$SR")/root-unpack.sh
  case ${INIX_SIM_LOCALES:-en} in
    all) exec sh "$RU" simroot ;;
    en) ;;
    *) echo "inix setup: sim-locales '${INIX_SIM_LOCALES}' (known: en, the default; all)" >&2; exit 2 ;;
  esac
  rc=0; sh "$RU" simroot-trim || rc=$?
  [ "$rc" = 3 ] || exit "$rc"
  echo "inix setup: no ci/$TN:$TT in $REG (this iNIX ref's CI has not packed it); pulling the full simulator runtime" >&2
  exec sh "$RU" simroot ;;
*) sed -n 2,17p "$0"; exit 2 ;;
esac
