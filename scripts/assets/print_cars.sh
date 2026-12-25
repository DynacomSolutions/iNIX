#!/bin/sh
# print_cars.sh DIR NAME...: the Assets.car of DIR/NAME/car and its assetutil JSON between markers, the car base64 encoded (7.INIX-237 workflow step)
d="$1"; shift
for n in "$@"; do
  [ -f "$d/$n/car/Assets.car" ] || { echo "no car for $n"; continue; }
  [ -f "$d/$n/assetutil.json" ] && { printf '=====BEGIN %s/assetutil.json=====\n' "$n"; cat "$d/$n/assetutil.json"; printf '\n=====END %s/assetutil.json=====\n' "$n"; }
  printf '=====BEGIN %s/Assets.car.b64=====\n' "$n"; base64 < "$d/$n/car/Assets.car" | fold -w 120; printf '=====END %s/Assets.car.b64=====\n' "$n"
done
