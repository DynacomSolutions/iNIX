#!/bin/sh
# mo-v3vqcw: build the CLI assets of a release from the commit that is checked out: the archives that scripts/install.sh downloads, the installer and SHA256SUMS.
#   sh scripts/release/build-cli.sh VERSION OUT      VERSION is semantic, without a leading v
# The same commit and Go version give the same bytes: the build date is the date of the commit, and the archives carry no user, time or gzip name.
set -eu
[ $# -eq 2 ] || { sed -n 2,4p "$0" >&2; exit 2; }
version=$1; out=$2
sh "$(dirname "$0")/semver.sh" "$version"
cd "$(dirname "$0")/../.."
[ ! -e "$out" ] || { echo "build-cli: $out exists already" >&2; exit 2; }
mkdir -p "$out"; out=$(cd "$out" && pwd)
commit=$(git rev-parse HEAD); epoch=$(git log -1 --format=%ct)
date=$(TZ=UTC0 git log -1 --date=format-local:%Y-%m-%dT%H:%M:%SZ --format=%cd)
export CGO_ENABLED=0 GOFLAGS=-mod=readonly
go mod verify
for target in linux/amd64 linux/arm64 darwin/arm64; do
  os=${target%/*}; arch=${target#*/}; stage=$out/.stage-$os-$arch; mkdir "$stage"
  GOOS=$os GOARCH=$arch go build -trimpath -ldflags "-s -w -X inix/inix/cmd.Version=v$version -X inix/inix/cmd.Commit=$commit -X inix/inix/cmd.BuildDate=$date" -o "$stage/inix" .
  cp LICENSE THIRD_PARTY_NOTICES.md "$stage/"; chmod 755 "$stage/inix"; chmod 644 "$stage/LICENSE" "$stage/THIRD_PARTY_NOTICES.md"
  tar -C "$stage" --sort=name --mtime="@$epoch" --owner=0 --group=0 --numeric-owner --format=ustar -cf "$out/a.tar" LICENSE THIRD_PARTY_NOTICES.md inix
  gzip -n -9 -c "$out/a.tar" > "$out/inix-$os-$arch.tar.gz"
  rm -r "$stage" "$out/a.tar"
done
cp scripts/install.sh "$out/install.sh"; chmod 755 "$out/install.sh"
(cd "$out" && sha256sum inix-linux-amd64.tar.gz inix-linux-arm64.tar.gz inix-darwin-arm64.tar.gz install.sh > SHA256SUMS && cat SHA256SUMS)
