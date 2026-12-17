#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025-2026 Sinkó Gábor Zoltán / CentralInfraCore
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "init-hooks: not inside a Git repository" >&2
  exit 1
}
GIT_DIR="$(git rev-parse --absolute-git-dir)"
CURRENT_HOOKS="$(git rev-parse --path-format=absolute --git-path hooks)"
HOOKS_DIR="$GIT_DIR/cic-signing-v4-hooks"

for required in \
  "$ROOT/tools/git_hook_commit-msg.sh" \
  "$ROOT/tools/git_hook_post-rewrite.sh" \
  "$ROOT/tools/signing-v4/pre-push.sh" \
  "$ROOT/tools/check-hook-provenance.sh"; do
  if [[ ! -x "$required" ]]; then
    echo "init-hooks: required executable missing: $required" >&2
    exit 1
  fi
done

mkdir -p "$HOOKS_DIR"

# Preserve unrelated installed hooks by reference. Existing hooks in managed
# slots are never silently replaced unless they are the known CIC dispatcher.
for old in "$CURRENT_HOOKS"/*; do
  [[ -e "$old" || -L "$old" ]] || continue
  name="$(basename "$old")"
  case "$name" in
    commit-msg|pre-push|post-rewrite) continue ;;
    *)
      if [[ ! -e "$HOOKS_DIR/$name" && ! -L "$HOOKS_DIR/$name" ]]; then
        ln -s "$old" "$HOOKS_DIR/$name"
      fi
      ;;
  esac
done

install_managed() {
  local name="$1" target="$2" previous="$CURRENT_HOOKS/$1"
  if [[ -e "$HOOKS_DIR/$name" || -L "$HOOKS_DIR/$name" ]]; then
    if [[ "$(readlink -f "$HOOKS_DIR/$name" 2>/dev/null || true)" == "$(readlink -f "$target")" ]]; then
      return
    fi
    echo "init-hooks: refusing to replace unknown hook $HOOKS_DIR/$name" >&2
    exit 1
  fi
  if [[ -e "$previous" || -L "$previous" ]]; then
    local old_target old_root common_dir managed_rel
    old_target="$(readlink -f "$previous" 2>/dev/null || true)"
    common_dir="$(git rev-parse --path-format=absolute --git-common-dir)"
    old_root="${old_target%/tools/*}"
    case "$name" in
      commit-msg) managed_rel="tools/git_hook_commit-msg.sh" ;;
      pre-push) managed_rel="tools/signing-v4/pre-push.sh" ;;
      post-rewrite) managed_rel="tools/git_hook_post-rewrite.sh" ;;
    esac
    if [[ "$old_target" == "$(readlink -f "$target")" ]]; then
      :
    elif [[ "$old_target" == "$old_root/$managed_rel" ]] \
      && [[ -f "$old_root/tools/signing-v4/repository.json" ]] \
      && [[ "$(git -C "$old_root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)" == "$common_dir" ]]; then
      : # Managed hook from another linked worktree of this same Git repository.
    elif [[ "$name" == commit-msg ]] \
      && grep -q 'Shared commit-msg hook' "$previous" \
      && grep -q 'tools/git_hook_commit-msg.sh' "$previous"; then
      : # Known CIC dispatcher; its purpose is replaced by this direct symlink.
    else
      echo "init-hooks: refusing to discard or chain an unknown existing $name hook: $previous" >&2
      echo "  Preserve or integrate it explicitly, then rerun this script." >&2
      exit 1
    fi
  fi
  local temp="$HOOKS_DIR/.${name}.tmp.$$"
  ln -s "$target" "$temp"
  mv -f "$temp" "$HOOKS_DIR/$name"
}

install_managed commit-msg "$ROOT/tools/git_hook_commit-msg.sh"
install_managed pre-push "$ROOT/tools/signing-v4/pre-push.sh"
install_managed post-rewrite "$ROOT/tools/git_hook_post-rewrite.sh"

# A repository can have several linked worktrees. Store hooksPath per worktree
# so one checkout cannot silently install another checkout's hook targets.
git config extensions.worktreeConfig true
git config --worktree core.hooksPath "$HOOKS_DIR"

PROVENANCE_TMP="$HOOKS_DIR/.cic-signing-v4-provenance.tmp.$$"
for name in commit-msg pre-push post-rewrite; do
  case "$name" in
    commit-msg) target="$ROOT/tools/git_hook_commit-msg.sh" ;;
    pre-push) target="$ROOT/tools/signing-v4/pre-push.sh" ;;
    post-rewrite) target="$ROOT/tools/git_hook_post-rewrite.sh" ;;
  esac
  printf '%s  %s\n' "$(sha256sum "$target" | awk '{print $1}')" "$name" >> "$PROVENANCE_TMP"
done
chmod 600 "$PROVENANCE_TMP"
mv -f "$PROVENANCE_TMP" "$HOOKS_DIR/.cic-signing-v4-provenance"

bash "$ROOT/tools/check-hook-provenance.sh"
echo "init-hooks: CIC v4 hooks installed for worktree $GIT_DIR"
