#!/usr/bin/env bash
# Links every skill in this checkout into each harness's skill directory, and
# removes links to skills this checkout no longer has.
# Idempotent: re-run after adding a skill. A real directory already in the
# way is moved to <name>.bak-<date> and reported, never deleted.
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
targets=("$HOME/.agents/skills" "$HOME/.claude/skills" "$HOME/.codex/skills")

for dir in "${targets[@]}"; do
  mkdir -p "$dir"
  for link in "$dir"/*; do
    target="$(readlink -m "$link")"
    if [ -L "$link" ] && [ ! -e "$link/SKILL.md" ] && [[ "$target" == "$root"/* || "$target" == "$HOME/.agents/skills"/* ]]; then
      rm "$link"
      echo "removed $link"
    fi
  done
  for skill in "$root"/skills/*/; do
    [ -f "$skill/SKILL.md" ] || continue
    name="$(basename "$skill")"
    link="$dir/$name"
    src="${skill%/}"
    if [ -L "$link" ] && [ "$(readlink -f "$link")" = "$(readlink -f "$src")" ]; then
      continue
    fi
    if [ -e "$link" ] && [ ! -L "$link" ]; then
      mv "$link" "$link.bak-$(date +%Y%m%d%H%M%S)"
      echo "moved existing $link aside"
    fi
    ln -sfn "$src" "$link"
    echo "linked $link"
  done
done
