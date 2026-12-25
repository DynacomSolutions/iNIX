#!/bin/sh
# 3.INIX-537: ld64.lld front for the Swift SDK copy make_swift_sdk.py writes. ld64.lld cannot write a relocatable object (-r). xtool's
# trampoline (XTOOL/ld64.lld, next to this file) archives the inputs instead, but only when they come in a -filelist; Swift Build prelinks
# the object files of a package target with -r and the objects on the command line. Both forms become `llvm-lib -static` (the archive the
# final link reads like the object Xcode's ld writes); every other link goes to xtool's trampoline unchanged.
set -eu
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd -P)
# 4.INIX-608: in any other link, a `.o` input that is one of those archives is passed as `-force_load` (a -filelist entry or a command line
# argument). Xcode's prelinked object is linked whole; an archive only gives the members something references, so a package's dynamic
# library product (NetNewsWire's libActivityLog.dylib: its link list is the one prelinked ActivityLog.o) came out with no sections at all.
is_ar() { case "$1" in *.o) [ -f "$1" ] && [ "$(head -c 7 "$1" 2>/dev/null)" = '!<arch>' ];; *) false;; esac; }
case " $* " in
  *" -r "*) ;;
  *) n=$# prev= fl= fo=$(mktemp)
     while [ "$n" -gt 0 ]; do
       a=$1; shift; n=$((n - 1))
       if [ "$prev" = -filelist ]; then
         f=${a%%,*}; d=${a#"$f"}; d=${d#,}; new=$(mktemp); fl="$fl $new"
         while IFS= read -r l || [ -n "$l" ]; do
           q=$l; [ -z "$d" ] || case "$l" in /*) ;; *) q=$d/$l;; esac
           if is_ar "$q"; then printf '%s\n' "$q" >> "$fo"; else printf '%s\n' "$l" >> "$new"; fi
         done < "$f"
         a=$new${d:+,$d}
       elif [ "$prev" != -o ] && [ "$prev" != -force_load ] && is_ar "$a"; then set -- "$@" -force_load; fi
       set -- "$@" "$a"; prev=$a
     done
     while IFS= read -r q; do set -- "$@" -force_load "$q"; done < "$fo"; rm -f "$fo"
     [ -z "$fl" ] && exec "$here/xtool/ld64.lld" "$@"
     rc=0; "$here/xtool/ld64.lld" "$@" || rc=$?; rm -f $fl; exit "$rc";;
esac
out= dep= list= prev=
for a do
  case "$prev" in
    -o) out=$a;; -dependency_info) dep=$a;; -filelist) list=$a;;
  esac
  prev=$a
done
[ -n "$out" ] || { echo "ld64-relocatable: -r without -o" >&2; exit 2; }
tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
[ -z "$list" ] || cat "${list%%,*}" >> "$tmp"
prev=
for a do  # object files named on the command line (not the value of -o or -object_path_lto)
  case "$prev" in -o|-object_path_lto|-dependency_info|-filelist|-sectcreate) prev=$a; continue;; esac
  case "$a" in *.o) [ -f "$a" ] && printf '%s\n' "$a" >> "$tmp";; esac
  prev=$a
done
exec "$here/xtool/llvm-lib" -static -filelist "$tmp" ${dep:+-dependency_info "$dep"} -o "$out"
