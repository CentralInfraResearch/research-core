#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "CIC v4 pre-push: not in a Git repository" >&2
  exit 1
}
if ! bash "$ROOT/tools/check-hook-provenance.sh"; then
  echo "CIC v4 pre-push: active hook provenance failed; refusing push" >&2
  exit 1
fi
exec python3 -I "$ROOT/tools/signing-v4/pre_push.py" "$@"
