#!/bin/sh
# Standalone installer for the iNIX CLI:
#   curl -fsSL --proto '=https' https://github.com/DynacomSolutions/iNIX/releases/latest/download/install.sh | sh
#
# Environment variables:
#   INIX_VERSION          Pin a specific release version (e.g. 0.1.0 or v0.1.0). Default: latest.
#   INIX_INSTALL_DIR      Destination directory for the inix binary. Default: $HOME/.local/bin.
#   INIX_RELEASE_BASE_URL Override release base URL (default: https://github.com/DynacomSolutions/iNIX/releases).
set -eu

fail() {
  printf 'inix install: %s\n' "$*" >&2
  exit 1
}

detect_os() {
  raw_os=$(uname -s 2>/dev/null || echo unknown)
  case "$raw_os" in
    Linux)  printf 'linux\n' ;;
    Darwin) printf 'darwin\n' ;;
    *)      fail "unsupported operating system: $raw_os (supported: linux/amd64, linux/arm64, darwin/arm64)" ;;
  esac
}

detect_arch() {
  raw_arch=$(uname -m 2>/dev/null || echo unknown)
  case "$raw_arch" in
    x86_64|amd64)   printf 'amd64\n' ;;
    aarch64|arm64)  printf 'arm64\n' ;;
    *)              fail "unsupported architecture: $raw_arch (supported: linux/amd64, linux/arm64, darwin/arm64)" ;;
  esac
}

download() {
  url=$1
  dest=$2
  if command -v curl >/dev/null 2>&1; then
    # A redirect must not leave HTTPS. Plain HTTP is only for a mirror on this host.
    case "$url" in
      https://*) curl -fsSL --proto '=https' --tlsv1.2 "$url" -o "$dest" ;;
      *) curl -fsS --proto '=http' "$url" -o "$dest" ;;
    esac || fail "failed to download $url"
  elif command -v wget >/dev/null 2>&1; then
    # wget has no option that keeps a redirect on HTTPS, so read the headers and refuse the file. SHA256SUMS comes the same way and proves nothing then.
    # The headers must show every hop: a 2xx answer at the end, and a Location for each redirect. wget2 does not print them, so it is refused.
    LC_ALL=C wget -S -O "$dest" "$url" 2> "${WORK_DIR}/headers" || fail "failed to download $url"
    case "$url" in https://*)
      hops=$(awk '
        tolower($1) ~ /^http\// { if (open) unseen = 1; code = $2; open = (code ~ /^3/) }
        tolower($1) == "location:" { open = 0; u = tolower($2); if (u ~ /^[a-z][a-z0-9+.-]*:/ && u !~ /^https:/) other = 1 }
        END { print other ? "other" : (unseen || open || code !~ /^2/) ? "unseen" : "https" }' "${WORK_DIR}/headers") || hops=
      case "$hops" in
        https) ;;
        other) rm -f "$dest"; fail "refused a redirect that leaves HTTPS: $url" ;;
        *) rm -f "$dest"; fail "this wget does not show its redirects, so the download cannot be trusted. Install curl and run the installer again" ;;
      esac ;;
    esac
  else
    fail "either curl or wget is required to download iNIX"
  fi
}

sha256_file() {
  file=$1
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  else
    fail "either sha256sum or shasum is required to verify checksums"
  fi
}

OS=$(detect_os)
ARCH=$(detect_arch)

case "${OS}/${ARCH}" in
  linux/amd64|linux/arm64|darwin/arm64) ;;
  *) fail "unsupported platform: ${OS}/${ARCH} (supported: linux/amd64, linux/arm64, darwin/arm64)" ;;
esac

BASE_URL="${INIX_RELEASE_BASE_URL:-https://github.com/DynacomSolutions/iNIX/releases}"
BASE_URL="${BASE_URL%/}"
case "$BASE_URL" in
  https://*) ;;
  http://127.0.0.1:*|http://localhost:*)  # the rest must be a port: http://localhost:1@example.com is another host
    port=${BASE_URL#http://*:}; port=${port%%/*}
    case "$port" in ''|*[!0-9]*) fail "INIX_RELEASE_BASE_URL has no valid port (got ${BASE_URL})" ;; esac ;;
  *) fail "INIX_RELEASE_BASE_URL must start with https:// (got ${BASE_URL})" ;;
esac

if [ -n "${INIX_VERSION:-}" ]; then
  CLEAN_VERSION="${INIX_VERSION#v}"
  DOWNLOAD_BASE="${BASE_URL}/download/v${CLEAN_VERSION}"
else
  DOWNLOAD_BASE="${BASE_URL}/latest/download"
fi

INSTALL_DIR="${INIX_INSTALL_DIR:-${HOME:?HOME must be set}/.local/bin}"
ASSET="inix-${OS}-${ARCH}.tar.gz"
TARBALL_URL="${DOWNLOAD_BASE}/${ASSET}"
SUMS_URL="${DOWNLOAD_BASE}/SHA256SUMS"

WORK_DIR=$(mktemp -d 2>/dev/null || mktemp -d -t inix-install)
STAGE=""
trap 'rm -rf "$WORK_DIR"; [ -z "$STAGE" ] || rm -f "$STAGE"' EXIT
# A trap that only cleans up lets the script go on after Ctrl-C.
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'Downloading %s...\n' "$TARBALL_URL" >&2
download "$TARBALL_URL" "${WORK_DIR}/${ASSET}"
download "$SUMS_URL" "${WORK_DIR}/SHA256SUMS"

EXPECTED_SHA=$(awk -v f="$ASSET" '
  {
    name = $2
    sub(/^\*/, "", name)
    sub(/^\.\//, "", name)
    if (name == f) {
      print $1
      exit
    }
  }
' "${WORK_DIR}/SHA256SUMS")

[ -n "$EXPECTED_SHA" ] || fail "checksum entry for ${ASSET} not found in SHA256SUMS"

ACTUAL_SHA=$(sha256_file "${WORK_DIR}/${ASSET}")
[ "$ACTUAL_SHA" = "$EXPECTED_SHA" ] || fail "checksum mismatch for ${ASSET}: expected ${EXPECTED_SHA}, got ${ACTUAL_SHA}"

mkdir -p "${WORK_DIR}/extract"
tar -xzf "${WORK_DIR}/${ASSET}" -C "${WORK_DIR}/extract" || fail "failed to extract ${ASSET}"
[ -f "${WORK_DIR}/extract/inix" ] || fail "extracted archive ${ASSET} does not contain top-level 'inix' binary"

mkdir -p "$INSTALL_DIR"
TARGET="${INSTALL_DIR}/inix"
STAGE="${INSTALL_DIR}/.inix.tmp.$$"
cp "${WORK_DIR}/extract/inix" "$STAGE"
chmod 0755 "$STAGE"
mv -f "$STAGE" "$TARGET"
STAGE=""

printf 'Installed iNIX to %s\n' "$TARGET" >&2
"$TARGET" version || fail "installed binary failed verification ('inix version')"

case ":${PATH:-}:" in
  *":${INSTALL_DIR}:"*) ;;
  *) printf 'Note: add %s to your PATH to run "inix" directly.\n' "$INSTALL_DIR" >&2 ;;
esac
