#!/bin/sh
# Swap private CI workflows in .github/workflows/ for the public GitHub-hosted
# workflows in .github/public-workflows/ right before flipping repository visibility.
set -eu

usage() {
  cat <<'EOF'
Usage: sh scripts/ci/switch-to-public-ci.sh [--dry-run | --apply] [--repo-root DIR]

Options:
  --dry-run          Validate .github/public-workflows/*.yml and *.yaml and print planned changes.
  --apply            Replace .github/workflows/*.yml and *.yaml with .github/public-workflows/*.yml and *.yaml,
                     and remove the other files that only the private repository has.
  --repo-root DIR    Operate on DIR instead of the repository root containing this script.
  -h, --help         Show this help text.
EOF
}

MODE=""
REPO_ROOT=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run)
      if [ -n "$MODE" ]; then
        echo "error: specify only one of --dry-run or --apply" >&2
        exit 2
      fi
      MODE="dry-run"
      ;;
    --apply)
      if [ -n "$MODE" ]; then
        echo "error: specify only one of --dry-run or --apply" >&2
        exit 2
      fi
      MODE="apply"
      ;;
    --repo-root)
      shift
      if [ "$#" -eq 0 ]; then
        echo "error: --repo-root requires a directory argument" >&2
        exit 2
      fi
      REPO_ROOT="$1"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

if [ -z "$MODE" ]; then
  echo "error: specify --dry-run or --apply" >&2
  usage >&2
  exit 2
fi

if [ -z "$REPO_ROOT" ]; then
  SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
  REPO_ROOT=$(CDPATH='' cd -- "$SCRIPT_DIR/../.." && pwd)
fi

# The other files that only the private repository has (PRIVATE_ONLY in check_oss_hygiene.py). The baseline lists findings of the private history.
PRIVATE_FILES=".github/actionlint.yaml .github/scripts/registry-release-login.sh .gitleaks-baseline.json"
PUBLIC_DIR="$REPO_ROOT/.github/public-workflows"
TARGET_DIR="$REPO_ROOT/.github/workflows"

if [ ! -d "$PUBLIC_DIR" ]; then
  echo "error: public workflows directory not found: $PUBLIC_DIR" >&2
  exit 1
fi

FOUND_PUBLIC=0
for wf in "$PUBLIC_DIR"/*.yml "$PUBLIC_DIR"/*.yaml; do
  if [ ! -f "$wf" ]; then
    continue
  fi
  FOUND_PUBLIC=1

  RUNS_ON_COUNT=$(grep -cE '^[[:space:]]*runs-on:' "$wf" || true)
  OK_RUNS_ON_COUNT=$(grep -E '^[[:space:]]*runs-on:' "$wf" | sed -E 's/^[[:space:]]*runs-on:[[:space:]]*//; s/[[:space:]]+#.*$//; s/[[:space:]]+$//; s/^"(.*)"$/\1/; s/^'\''(.*)'\''$/\1/' | grep -Fcx -e ubuntu-latest -e ubuntu-24.04-arm || true)
  if [ "$RUNS_ON_COUNT" -eq 0 ]; then
    echo "error: $wf must declare a GitHub-hosted Ubuntu runner" >&2
    exit 1
  fi
  if [ "$OK_RUNS_ON_COUNT" -ne "$RUNS_ON_COUNT" ]; then
    echo "error: $wf must use ubuntu-latest or ubuntu-24.04-arm ($OK_RUNS_ON_COUNT of $RUNS_ON_COUNT recognised)" >&2
    exit 1
  fi
  if ! grep -q "^permissions:" "$wf"; then
    echo "error: $wf must declare top-level permissions" >&2
    exit 1
  fi
  for forbidden in "k3s-runners" "registry.s.dynacom.dev" "artifacts.dynacom.dev" "10.43." "gha-cache.dynacom.dev" "pull_request_target" "schedule:" "secrets."; do
    if grep -qF "$forbidden" "$wf"; then
      echo "error: $wf contains forbidden token: $forbidden" >&2
      exit 1
    fi
  done
done

if [ "$FOUND_PUBLIC" -eq 0 ]; then
  echo "error: no .yml or .yaml workflows found in $PUBLIC_DIR" >&2
  exit 1
fi

if [ "$MODE" = "dry-run" ]; then
  echo "Dry run: repository root is $REPO_ROOT"
  echo "Validated public workflows in $PUBLIC_DIR:"
  for wf in "$PUBLIC_DIR"/*.yml "$PUBLIC_DIR"/*.yaml; do
    [ -f "$wf" ] || continue
    echo "  + install .github/workflows/$(basename "$wf") from .github/public-workflows/$(basename "$wf")"
  done
  if [ -d "$TARGET_DIR" ]; then
    echo "Existing workflows in $TARGET_DIR that would be removed:"
    for old in "$TARGET_DIR"/*.yml "$TARGET_DIR"/*.yaml; do
      [ -f "$old" ] || continue
      echo "  - remove .github/workflows/$(basename "$old")"
    done
  fi
  for old in $PRIVATE_FILES; do
    [ ! -f "$REPO_ROOT/$old" ] || echo "  - remove $old"
  done
  echo "Dry run complete. No files were modified."
  exit 0
fi

mkdir -p "$TARGET_DIR"
for old in "$TARGET_DIR"/*.yml "$TARGET_DIR"/*.yaml; do
  [ -f "$old" ] || continue
  rm -f "$old"
done

for wf in "$PUBLIC_DIR"/*.yml "$PUBLIC_DIR"/*.yaml; do
  [ -f "$wf" ] || continue
  cp "$wf" "$TARGET_DIR/$(basename "$wf")"
done

for old in $PRIVATE_FILES; do rm -f "$REPO_ROOT/$old"; done

echo "Applied public workflows from $PUBLIC_DIR to $TARGET_DIR."
