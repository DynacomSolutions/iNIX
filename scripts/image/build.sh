#!/bin/sh
# mo-v3vqcw: build the public image (Dockerfile.inix) with BuildKit, run its smoke test, and push it. No container runtime is used.
#   sh scripts/image/build.sh [--push] IMAGE:TAG [IMAGE:TAG ...]
# Without --push it builds and runs the stage `smoke` only. With --push it builds the stage `release`, which needs the report of `smoke`, in one
# build: a failed smoke test pushes nothing. The last line on stdout is then `digest sha256:...`. The build log goes to stderr.
# Environment:
#   CI_BUILDKIT_ADDR  the BuildKit address: tcp://HOST:PORT, HOST:PORT, unix://PATH or docker-container://NAME (a Buildx builder: buildx_buildkit_NAME0)
#   CI_BUILDKIT_TLS_DIR  a folder with ca.crt, tls.crt and tls.key, for a BuildKit at a tcp address that asks for a client certificate
#   INIX_VERSION, INIX_COMMIT, INIX_BUILD_DATE  build arguments of the same names. SWIFT_JOBS: compile jobs of each Swift stage (Dockerfile.inix)
#   DOCKER_CONFIG     the folder of config.json, which buildctl reads for the registry login. This script never reads a password.
#   CI_REGISTRY_CACHE a registry that speaks HTTP: tags of the form $CI_REGISTRY_CACHE/... are pushed over HTTP
#   INIX_IMAGE_PLATFORM  linux/amd64 or linux/arm64 (defaults to the host)
#   BUILDCTL          a buildctl program. Otherwise the one on PATH, else the pinned release is fetched into a temporary folder
set -eu
REPO=$(cd "$(dirname "$0")/../.." && pwd)
VERSION=v0.35.2
case $(uname -m) in
  x86_64|amd64) arch=amd64; SHA=4c4f173e211d644cc02b04f6af5701d570888edcc28509e2b2835fa1cff49b67 ;;
  aarch64|arm64) arch=arm64; SHA=57def7822b3159b49843bcce41adde80f5622d0f28352acd5779a082b6ab9eb1 ;;
  *) echo "build.sh: unsupported host $(uname -m)" >&2; exit 2 ;;
esac
usage() { [ -z "${1:-}" ] || echo "build.sh: $1" >&2; echo "usage: sh scripts/image/build.sh [--push] IMAGE:TAG [IMAGE:TAG ...]" >&2; exit 2; }

platform=${INIX_IMAGE_PLATFORM:-linux/$arch}
case $platform in linux/amd64|linux/arm64) ;; *) usage "unsupported image platform $platform" ;; esac
push=; names=; http=; tls=
for a; do
  case $a in
  --push) push=1 ;;
  -*) usage "unknown option $a" ;;
  *[!A-Za-z0-9._:/-]* | "") usage "'$a' is not an IMAGE:TAG" ;;
  *)
    case ${a##*/} in ?*:?*) ;; *) usage "'$a' has no tag" ;; esac
    if [ -n "${CI_REGISTRY_CACHE:-}" ] && [ "${a#"$CI_REGISTRY_CACHE"/}" != "$a" ]; then http=1; else tls=1; fi
    names=${names:+$names,}$a ;;
  esac
done
[ -n "$names" ] || usage "no IMAGE:TAG"
[ -z "$http" ] || [ -z "$tls" ] || usage "one build cannot push to \$CI_REGISTRY_CACHE and to another registry"
addr=${CI_BUILDKIT_ADDR:-}; [ -n "$addr" ] || usage "CI_BUILDKIT_ADDR is not set"
case $addr in *://*) ;; *) addr=tcp://$addr ;; esac
certs=
case $addr in tcp://*)
  certs=${CI_BUILDKIT_TLS_DIR:-}
  [ -z "$certs" ] || for f in ca.crt tls.crt tls.key; do [ -s "$certs/$f" ] && [ -r "$certs/$f" ] || { echo "build.sh: CI_BUILDKIT_TLS_DIR has no readable $f" >&2; exit 1; }; done ;;
esac

work=$(mktemp -d "${CI_SCRATCH:-${RUNNER_TEMP:-${TMPDIR:-/tmp}}}/inix-image.XXXXXX"); trap 'rm -rf "$work"' EXIT; trap 'exit 130' INT TERM
b=${BUILDCTL:-$(command -v buildctl || :)}
if [ -z "$b" ]; then
  curl -fsSL --proto '=https' --retry 5 -o "$work/buildkit.tgz" "https://github.com/moby/buildkit/releases/download/$VERSION/buildkit-$VERSION.linux-$arch.tar.gz"
  echo "$SHA  $work/buildkit.tgz" | sha256sum -c - >&2
  tar -xzf "$work/buildkit.tgz" -C "$work" bin/buildctl; b=$work/bin/buildctl
fi

if [ -n "$push" ]; then target=release; else target=smoke; fi
set -- --addr "$addr" build --progress plain --frontend dockerfile.v0 --local "context=$REPO" --local "dockerfile=$REPO" \
  --opt filename=Dockerfile.inix --opt "platform=$platform" --opt "target=$target"
for v in INIX_VERSION INIX_COMMIT INIX_BUILD_DATE SWIFT_JOBS; do
  eval "x=\${$v:-}"; [ -z "$x" ] || set -- "$@" --opt "build-arg:$v=$x"
done
# the quotes belong to the CSV form of --output: `name` holds commas
[ -z "$push" ] || set -- "$@" --output "type=image,\"name=$names\",push=true${http:+,registry.insecure=true}" --metadata-file "$work/meta.json"
[ -z "$certs" ] || set -- --tlscacert "$certs/ca.crt" --tlscert "$certs/tls.crt" --tlskey "$certs/tls.key" "$@"
"$b" "$@" >&2
if [ -z "$push" ]; then echo "build.sh: the smoke test passed; nothing was pushed (no --push)" >&2; exit 0; fi
d=$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["containerimage.digest"])' "$work/meta.json")
case $d in sha256:*) echo "digest $d" ;; *) echo "build.sh: BuildKit gave no digest" >&2; exit 1 ;; esac
