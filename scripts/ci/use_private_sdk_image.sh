#!/bin/sh
# Pull a pre-baked private iNIX SDK CI image (macos-ci or ios-ci) and extract /opt/inix.
# Intended for GitHub-hosted ubuntu-latest workflows (and Runwarden runners) with a read token.
#
# Environment variables:
#   INIX_SDK_IMAGE         Required image reference (e.g. ghcr.io/dynacomsolutions/inix-macos-ci:<pin>)
#   INIX_GHCR_READ_TOKEN   Registry read token (alias: INIX_REGISTRY_TOKEN)
#   INIX_REGISTRY_USER     Optional username for docker login (default: github-actions)
#   INIX_SDK_DEST          Optional extraction path (default: /opt/inix, or $RUNNER_TEMP/inix-sdk if not writable)
#   GITHUB_ENV             Optional GitHub Actions env file to export INIX_* paths
#   GITHUB_OUTPUT          Optional GitHub Actions output file to write INIX_SDK_IMAGE_USED=true|false
#
# Exit codes:
#   0  Private SDK image pulled and extracted (INIX_SDK_IMAGE_USED=true)
#   10 Token absent (e.g. untrusted fork PR); caller should fall back or skip (INIX_SDK_IMAGE_USED=false)
#   1  Configuration or runtime error (e.g. missing image ref, login/pull/copy failure)
#
# Usage:
#   sh scripts/ci/use_private_sdk_image.sh
#   sh scripts/ci/use_private_sdk_image.sh --self-test
set -eu

emit_output() {
  key="$1"
  val="$2"
  if [ -n "${GITHUB_OUTPUT:-}" ]; then
    printf '%s=%s\n' "$key" "$val" >> "$GITHUB_OUTPUT"
  fi
}

emit_env() {
  key="$1"
  val="$2"
  if [ -n "${GITHUB_ENV:-}" ]; then
    printf '%s=%s\n' "$key" "$val" >> "$GITHUB_ENV"
  fi
}

registry_of() {
  ref="$1"
  case "$ref" in
    */*)
      first="${ref%%/*}"
      case "$first" in
        *.*|*:*) printf '%s\n' "$first" ;;
        *) printf 'ghcr.io\n' ;;
      esac
      ;;
    *) printf 'ghcr.io\n' ;;
  esac
}

choose_dest() {
  if [ -n "${INIX_SDK_DEST:-}" ]; then
    printf '%s\n' "$INIX_SDK_DEST"
    return 0
  fi
  if mkdir -p /opt/inix 2>/dev/null && [ -w /opt/inix ]; then
    printf '/opt/inix\n'
    return 0
  fi
  if [ -n "${RUNNER_TEMP:-}" ]; then
    printf '%s/inix-sdk\n' "$RUNNER_TEMP"
    return 0
  fi
  printf '%s/inix-sdk\n' "${PWD}"
}

resolve_first_sdk() {
  base="$1"
  link_name="$2"
  glob_pat="$3"
  if [ -d "${base}/sdks/${link_name}" ]; then
    printf '%s/sdks/%s\n' "$base" "$link_name"
    return 0
  fi
  found="$(find "${base}/sdks" -maxdepth 6 -type d -name "$glob_pat" 2>/dev/null | sort | tail -n 1 || true)"
  if [ -n "$found" ]; then
    printf '%s\n' "$found"
    return 0
  fi
  return 1
}

self_test() {
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT

  fake_bin="$tmp_dir/bin"
  dest="$tmp_dir/opt-inix"
  env_file="$tmp_dir/github_env"
  out_file="$tmp_dir/github_output"
  log_file="$tmp_dir/docker.log"
  mkdir -p "$fake_bin"
  : > "$env_file"
  : > "$out_file"
  : > "$log_file"

  cat > "$fake_bin/docker" <<'EOF'
#!/bin/sh
set -eu
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  login)
    # Consume password from stdin without printing it.
    cat >/dev/null
    ;;
  pull)
    ;;
  create)
    printf 'fake-cid-123\n'
    ;;
  cp)
    # docker cp <cid>:/opt/inix/. <dest>
    dst="$3"
    mkdir -p "$dst/llvm/bin" "$dst/bin" "$dst/hfs-tools" \
             "$dst/sdks/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk"
    printf '#!/bin/sh\n' > "$dst/llvm/bin/clang"
    chmod 0755 "$dst/llvm/bin/clang"
    printf '#!/bin/sh\n' > "$dst/bin/rcodesign"
    chmod 0755 "$dst/bin/rcodesign"
    ln -sfn MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk "$dst/sdks/MacOSX.sdk"
    ;;
  rm)
    ;;
  *)
    echo "unexpected docker subcommand: $1" >&2
    exit 1
    ;;
esac
EOF
  chmod 0755 "$fake_bin/docker"

  # Case 1: missing token -> exit 10 and INIX_SDK_IMAGE_USED=false.
  set +e
  PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="ghcr.io/dynacomsolutions/inix-macos-ci:test" \
    INIX_GHCR_READ_TOKEN="" \
    INIX_REGISTRY_TOKEN="" \
    GITHUB_ENV="$env_file" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0"
  rc=$?
  set -e
  if [ "$rc" -ne 10 ]; then
    echo "self-test fail: expected exit 10 without token, got $rc" >&2
    exit 1
  fi
  grep -q '^INIX_SDK_IMAGE_USED=false$' "$out_file"

  # Case 2: token present -> exit 0, secret never logged, env exported.
  : > "$env_file"
  : > "$out_file"
  : > "$log_file"
  secret_tok="super-secret-test-token-do-not-print"
  PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="ghcr.io/dynacomsolutions/inix-macos-ci:test" \
    INIX_GHCR_READ_TOKEN="$secret_tok" \
    INIX_SDK_DEST="$dest" \
    GITHUB_ENV="$env_file" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" > "$tmp_dir/stdout.log" 2> "$tmp_dir/stderr.log"
  if grep -q "$secret_tok" "$tmp_dir/stdout.log" "$tmp_dir/stderr.log" "$log_file" "$env_file" "$out_file"; then
    echo "self-test fail: secret token leaked" >&2
    exit 1
  fi
  grep -q '^INIX_SDK_IMAGE_USED=true$' "$out_file"
  grep -q "^INIX_LLVM_BIN=${dest}/llvm/bin$" "$env_file"
  grep -q "^INIX_MACOS_SDK=${dest}/sdks/MacOSX.sdk$" "$env_file"
  grep -q "^INIX_RCODESIGN=${dest}/bin/rcodesign$" "$env_file"
  grep -q "^INIX_HFS_TOOLS=${dest}/hfs-tools$" "$env_file"
  grep -q '^login ghcr.io -u github-actions --password-stdin$' "$log_file"
  grep -q '^pull ghcr.io/dynacomsolutions/inix-macos-ci:test$' "$log_file"
  grep -q '^rm -f fake-cid-123$' "$log_file"

  # Case 3: token present but INIX_SDK_IMAGE missing -> exit 1.
  set +e
  PATH="$fake_bin:$PATH" \
    INIX_SDK_IMAGE="" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 1 ]; then
    echo "self-test fail: expected exit 1 without INIX_SDK_IMAGE, got $rc" >&2
    exit 1
  fi

  echo "use_private_sdk_image self-test ok"
}

if [ "${1:-}" = "--self-test" ]; then
  self_test
  exit 0
fi

token="${INIX_GHCR_READ_TOKEN:-${INIX_REGISTRY_TOKEN:-}}"
if [ -z "$token" ]; then
  echo "No INIX_GHCR_READ_TOKEN or INIX_REGISTRY_TOKEN set; skipping private SDK image pull."
  emit_output "INIX_SDK_IMAGE_USED" "false"
  exit 10
fi

image="${INIX_SDK_IMAGE:-}"
if [ -z "$image" ]; then
  echo "error: INIX_SDK_IMAGE is required when a registry read token is set" >&2
  emit_output "INIX_SDK_IMAGE_USED" "false"
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "error: docker CLI is required to pull private SDK image" >&2
  emit_output "INIX_SDK_IMAGE_USED" "false"
  exit 1
fi

registry="$(registry_of "$image")"
reg_user="${INIX_REGISTRY_USER:-github-actions}"
dest="$(choose_dest)"

printf '%s' "$token" | docker login "$registry" -u "$reg_user" --password-stdin >/dev/null
docker pull "$image" >/dev/null

cid="$(docker create "$image")"
cleanup() {
  docker rm -f "$cid" >/dev/null 2>&1 || true
}
trap cleanup EXIT

mkdir -p "$dest"
docker cp "${cid}:/opt/inix/." "$dest"

emit_output "INIX_SDK_IMAGE_USED" "true"
emit_env "INIX_LLVM_BIN" "${dest}/llvm/bin"

if [ -x "${dest}/bin/rcodesign" ]; then
  emit_env "INIX_RCODESIGN" "${dest}/bin/rcodesign"
fi
if [ -d "${dest}/hfs-tools" ]; then
  emit_env "INIX_HFS_TOOLS" "${dest}/hfs-tools"
fi

if mac_sdk="$(resolve_first_sdk "$dest" "MacOSX.sdk" "MacOSX*.sdk")"; then
  emit_env "INIX_MACOS_SDK" "$mac_sdk"
fi
if ios_sdk="$(resolve_first_sdk "$dest" "iPhoneOS.sdk" "iPhoneOS*.sdk")"; then
  emit_env "INIX_IOS_SDK" "$ios_sdk"
fi
if sim_sdk="$(resolve_first_sdk "$dest" "iPhoneSimulator.sdk" "iPhoneSimulator*.sdk")"; then
  emit_env "INIX_IOS_SIMULATOR_SDK" "$sim_sdk"
fi

echo "Private SDK image ready: ${image} -> ${dest}"
