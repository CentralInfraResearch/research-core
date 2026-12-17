#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025-2026 Sinkó Gábor Zoltán / CentralInfraCore
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
HOOKS_DIR="$(git rev-parse --path-format=absolute --git-path hooks 2>/dev/null)" || {
  echo "hook provenance: cannot resolve effective Git hooks directory" >&2
  exit 1
}
PROVENANCE="$HOOKS_DIR/.cic-signing-v4-provenance"

check_hook() {
  local name="$1" expected="$2" actual="$HOOKS_DIR/$1"
  if [[ ! -x "$actual" ]]; then
    echo "hook provenance: FAIL — active $name hook missing or not executable: $actual" >&2
    return 1
  fi
  if [[ "$(readlink -f "$actual" 2>/dev/null || true)" != "$(readlink -f "$expected")" ]]; then
    echo "hook provenance: FAIL — active $name hook is not the pinned implementation" >&2
    echo "  active:   $actual -> $(readlink -f "$actual" 2>/dev/null || echo unresolved)" >&2
    echo "  expected: $expected" >&2
    return 1
  fi
  if [[ ! -f "$PROVENANCE" ]]; then
    echo "hook provenance: FAIL — installation digest record is missing: $PROVENANCE" >&2
    return 1
  fi
  local recorded actual_digest
  recorded="$(awk -v name="$name" '$2 == name { value=$1; count++ } END { if (count != 1) exit 1; print value }' "$PROVENANCE")" || {
    echo "hook provenance: FAIL — installation digest for $name is missing or duplicated" >&2
    return 1
  }
  if [[ ! "$recorded" =~ ^[0-9a-f]{64}$ ]]; then
    echo "hook provenance: FAIL — malformed installation digest for $name" >&2
    return 1
  fi
  actual_digest="$(sha256sum "$(readlink -f "$expected")" | awk '{print $1}')"
  if [[ "$actual_digest" != "$recorded" ]]; then
    echo "hook provenance: FAIL — installed $name implementation changed after hook installation" >&2
    return 1
  fi
  echo "hook provenance: PASS — $name -> $expected"
}

check_hook commit-msg "$ROOT/tools/git_hook_commit-msg.sh"
check_hook pre-push "$ROOT/tools/signing-v4/pre-push.sh"
check_hook post-rewrite "$ROOT/tools/git_hook_post-rewrite.sh"
