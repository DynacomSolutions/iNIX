#!/bin/sh
# Pull a pre-baked private iNIX SDK CI image (macos-ci or ios-ci) and extract /opt/inix.
# Intended for GitHub-hosted ubuntu-latest workflows (and Runwarden runners) with a read token.
#
# Environment variables:
#   INIX_SDK_IMAGE         Required digest-pinned image reference:
#                          ghcr.io/dynacomsolutions/inix-(macos|ios)-ci@sha256:<64 lowercase hex>
#   INIX_GHCR_READ_TOKEN   Registry read token (alias: INIX_REGISTRY_TOKEN;
#                          trusted same-repo workflows may fall back to github.token
#                          when the job grants `packages: read`)
#   INIX_REGISTRY_USER     Optional username for docker login (default: github-actions;
#                          pass ${{ github.actor }} when using github.token)
#   INIX_GHCR_FALLBACK_ON_AUTH_ERROR
#                          Optional (set to 1 to exit 10 with INIX_SDK_IMAGE_USED=false
#                          instead of 1 when docker login or docker pull fails)
#   INIX_SDK_DEST          Optional extraction path (default: /opt/inix, or $RUNNER_TEMP/inix-sdk if not writable)
#   GITHUB_ENV             Optional GitHub Actions env file to export INIX_* paths
#   GITHUB_OUTPUT          Optional GitHub Actions output file to write INIX_SDK_IMAGE_USED=true|false
#
# Exit codes:
#   0  Private SDK image pulled and extracted (INIX_SDK_IMAGE_USED=true)
#   10 Token absent (e.g. untrusted fork PR), or docker login/pull failed while
#      INIX_GHCR_FALLBACK_ON_AUTH_ERROR=1; caller should fall back or skip (INIX_SDK_IMAGE_USED=false)
#   1  Configuration or runtime error (e.g. invalid image ref, login/pull failure without fallback, or copy failure)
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

is_allowed_image() {
  ref="$1"
  nl="$(printf '\n.')"
  nl="${nl%.}"
  cr="$(printf '\r')"
  case "$ref" in
    *"$nl"*|*"$cr"*) return 1 ;;
  esac
  printf '%s\n' "$ref" | grep -Eq '^ghcr\.io/dynacomsolutions/inix-(macos|ios)-ci@sha256:[0-9a-f]{64}$'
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
  fake_home="$tmp_dir/home"
  dest="$tmp_dir/opt-inix"
  env_file="$tmp_dir/github_env"
  out_file="$tmp_dir/github_output"
  log_file="$tmp_dir/docker.log"
  cfg_record="$tmp_dir/docker_cfg.path"
  valid_ref="ghcr.io/dynacomsolutions/inix-macos-ci@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

  mkdir -p "$fake_bin" "$fake_home/.docker"
  printf '{"sentinel":"unchanged"}\n' > "$fake_home/.docker/config.json"
  : > "$env_file"
  : > "$out_file"
  : > "$log_file"
  : > "$cfg_record"

  cat > "$fake_bin/docker" <<'EOF'
#!/bin/sh
set -eu
echo "$*" >> "$FAKE_DOCKER_LOG"
if [ -n "${FAKE_DOCKER_CFG_RECORD:-}" ] && [ -n "${DOCKER_CONFIG:-}" ]; then
  printf '%s\n' "$DOCKER_CONFIG" > "$FAKE_DOCKER_CFG_RECORD"
fi
case "$1" in
  login)
    # Consume password from stdin without printing it.
    cat >/dev/null
    mkdir -p "$DOCKER_CONFIG"
    printf '{"auths":{"ghcr.io":{}}}\n' > "$DOCKER_CONFIG/config.json"
    ;;
  pull)
    if [ "${FAKE_DOCKER_FAIL_PULL:-0}" = "1" ]; then
      echo "Error response from daemon: Head \"https://ghcr.io/v2/...\": denied" >&2
      exit 1
    fi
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
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="$valid_ref" \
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

  # Case 2: valid digest-pinned ref + token -> exit 0, secret never logged, DOCKER_CONFIG isolated & removed.
  : > "$env_file"
  : > "$out_file"
  : > "$log_file"
  : > "$cfg_record"
  secret_tok="super-secret-test-token-do-not-print"
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    FAKE_DOCKER_CFG_RECORD="$cfg_record" \
    INIX_SDK_IMAGE="$valid_ref" \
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
  grep -q "^pull ${valid_ref}$" "$log_file"
  grep -q '^rm -f fake-cid-123$' "$log_file"

  used_cfg="$(cat "$cfg_record")"
  if [ -z "$used_cfg" ] || [ -e "$used_cfg" ]; then
    echo "self-test fail: temporary DOCKER_CONFIG was not created and removed: '$used_cfg'" >&2
    exit 1
  fi
  if [ "$used_cfg" = "$fake_home/.docker" ]; then
    echo "self-test fail: DOCKER_CONFIG was not isolated from HOME/.docker" >&2
    exit 1
  fi
  grep -q '{"sentinel":"unchanged"}' "$fake_home/.docker/config.json"

  # Case 3: token present but INIX_SDK_IMAGE missing -> exit 1 without docker login.
  : > "$log_file"
  set +e
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 1 ] || [ -s "$log_file" ]; then
    echo "self-test fail: expected exit 1 with no docker calls when INIX_SDK_IMAGE missing, got rc=$rc" >&2
    exit 1
  fi

  # Case 4: attacker registry -> exit 1 before docker login.
  : > "$log_file"
  set +e
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="registry.attacker.example/x/y:latest" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 1 ] || [ -s "$log_file" ]; then
    echo "self-test fail: attacker registry was not rejected before docker login (rc=$rc)" >&2
    exit 1
  fi

  # Case 5: mutable tag on allowed repo -> exit 1 before docker login.
  : > "$log_file"
  set +e
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="ghcr.io/dynacomsolutions/inix-macos-ci:xcode27.1-llvm23.1.3-0123456789ab" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 1 ] || [ -s "$log_file" ]; then
    echo "self-test fail: mutable tag was not rejected before docker login (rc=$rc)" >&2
    exit 1
  fi

  # Case 6: multi-line value containing one valid line -> exit 1 before docker login.
  : > "$log_file"
  multiline_ref="$(printf '%s\nregistry.attacker.example/x/y:latest' "$valid_ref")"
  set +e
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="$multiline_ref" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 1 ] || [ -s "$log_file" ]; then
    echo "self-test fail: multi-line INIX_SDK_IMAGE was not rejected before docker login (rc=$rc)" >&2
    exit 1
  fi

  # Case 7: custom INIX_REGISTRY_USER is passed to docker login.
  : > "$env_file"
  : > "$out_file"
  : > "$log_file"
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    INIX_SDK_IMAGE="$valid_ref" \
    INIX_GHCR_READ_TOKEN="tok" \
    INIX_REGISTRY_USER="ci-actor" \
    INIX_SDK_DEST="$dest" \
    GITHUB_ENV="$env_file" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  grep -q '^login ghcr.io -u ci-actor --password-stdin$' "$log_file"

  # Case 8: docker pull failure without fallback -> exit 1 and INIX_SDK_IMAGE_USED=false.
  : > "$out_file"
  set +e
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    FAKE_DOCKER_FAIL_PULL=1 \
    INIX_SDK_IMAGE="$valid_ref" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 1 ]; then
    echo "self-test fail: expected exit 1 on pull failure without fallback, got $rc" >&2
    exit 1
  fi
  grep -q '^INIX_SDK_IMAGE_USED=false$' "$out_file"

  # Case 9: docker pull failure with INIX_GHCR_FALLBACK_ON_AUTH_ERROR=1 -> exit 10 and INIX_SDK_IMAGE_USED=false.
  : > "$out_file"
  set +e
  HOME="$fake_home" \
    PATH="$fake_bin:$PATH" \
    FAKE_DOCKER_LOG="$log_file" \
    FAKE_DOCKER_FAIL_PULL=1 \
    INIX_GHCR_FALLBACK_ON_AUTH_ERROR=1 \
    INIX_SDK_IMAGE="$valid_ref" \
    INIX_GHCR_READ_TOKEN="tok" \
    GITHUB_OUTPUT="$out_file" \
    sh "$0" >/dev/null 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 10 ]; then
    echo "self-test fail: expected exit 10 on pull failure with fallback, got $rc" >&2
    exit 1
  fi
  grep -q '^INIX_SDK_IMAGE_USED=false$' "$out_file"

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

if ! is_allowed_image "$image"; then
  echo "error: INIX_SDK_IMAGE must match ^ghcr.io/dynacomsolutions/inix-(macos|ios)-ci@sha256:<64 hex>$" >&2
  emit_output "INIX_SDK_IMAGE_USED" "false"
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "error: docker CLI is required to pull private SDK image" >&2
  emit_output "INIX_SDK_IMAGE_USED" "false"
  exit 1
fi

reg_user="${INIX_REGISTRY_USER:-github-actions}"
dest="$(choose_dest)"
docker_cfg="$(mktemp -d)"
chmod 0700 "$docker_cfg"
cid=""

cleanup() {
  if [ -n "$cid" ]; then
    docker rm -f "$cid" >/dev/null 2>&1 || true
  fi
  rm -rf "$docker_cfg"
}
trap cleanup EXIT

export DOCKER_CONFIG="$docker_cfg"
if ! printf '%s' "$token" | docker login ghcr.io -u "$reg_user" --password-stdin >/dev/null; then
  unset INIX_GHCR_READ_TOKEN INIX_REGISTRY_TOKEN token
  emit_output "INIX_SDK_IMAGE_USED" "false"
  if [ "${INIX_GHCR_FALLBACK_ON_AUTH_ERROR:-0}" = "1" ]; then
    echo "::warning::GHCR login failed for ${reg_user}; falling back to public SDK extract." >&2
    exit 10
  fi
  echo "error: GHCR login failed for ${reg_user}" >&2
  exit 1
fi
unset INIX_GHCR_READ_TOKEN INIX_REGISTRY_TOKEN token

if ! docker pull "$image" >/dev/null; then
  emit_output "INIX_SDK_IMAGE_USED" "false"
  if [ "${INIX_GHCR_FALLBACK_ON_AUTH_ERROR:-0}" = "1" ]; then
    echo "::warning::Failed to pull private SDK image ${image} (check packages: read permission, package repository ACL, or INIX_GHCR_READ_TOKEN); falling back to public SDK extract." >&2
    exit 10
  fi
  echo "error: failed to pull private SDK image ${image} (check packages: read permission, package repository ACL, or INIX_GHCR_READ_TOKEN)" >&2
  exit 1
fi
cid="$(docker create "$image")"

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
